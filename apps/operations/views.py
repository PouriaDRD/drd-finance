"""Superuser-only administration, no privileged subprocesses in HTTP handlers."""

from __future__ import annotations

import json
from uuid import uuid4

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe, require_POST

from .backups import BackupStore, MAX_TOKEN, sha
from .engine import Engine, Operation
from .health import diagnostics, readiness
from .integration import allowed_events, audit_requested, data_root, expected_migrations
from .logs import LEVELS, SOURCES, query
from .presentation import backup_rows
from .storage import OperationError, fence, regular


def operator(request):
    if not (request.user.is_authenticated and request.user.is_active and request.user.is_superuser):
        raise PermissionDenied


def context(request, **values):
    return {**admin.site.each_context(request), **values}


@require_safe
def live(request):
    return JsonResponse({"status": "ok"})


@require_safe
def ready(request):
    ok = readiness(data_root(), expected_migrations=expected_migrations())
    return JsonResponse({"status": "ok" if ok else "unavailable"}, status=200 if ok else 503)


@require_safe
def center(request):
    operator(request)
    root = data_root()
    error = False
    try:
        jobs = Engine(root).list()
        backups = BackupStore(root).list()
        metrics = diagnostics(
            root, expected_migrations=expected_migrations(), backup_catalog=backups
        )
        backup_options = [row["backup_id"] for row in backups]
        backups = backup_rows(backups[:100], jobs)
    except (OSError, RuntimeError, ValueError, KeyError):
        jobs, backups, backup_options, metrics, error = [], [], [], {}, True
    return render(
        request,
        "admin/operations/index.html",
        context(
            request,
            title="Operations center",
            jobs=jobs,
            backups=backups,
            backup_options=backup_options,
            metrics=metrics,
            error=error,
            request_id=str(uuid4()),
            verify_id=str(uuid4()),
            restore_id=str(uuid4()),
        ),
    )


@sensitive_post_parameters("password")
@require_POST
def submit(request):
    operator(request)
    try:
        operation = Operation(request.POST.get("operation"))
        backup_id = request.POST.get("backup_id") or None
        if operation == Operation.RESTORE:
            password = request.POST.get("password", "")
            if (
                not backup_id
                or request.POST.get("confirm") != backup_id
                or not 1 <= len(password) <= 1024
                or not request.user.check_password(password)
            ):
                raise OperationError("Restore confirmation failed.")
        Engine(data_root()).submit(
            operation,
            actor=str(request.user.pk),
            backup_id=backup_id,
            request_id=request.POST.get("request_id"),
        )
        audit_requested()
        messages.success(
            request, "Request recorded. Restore requests require offline CLI approval."
        )
    except (ValueError, RuntimeError, OSError, KeyError):
        messages.error(
            request, "Operation was not accepted. Review permissions, queue and confirmation."
        )
    return redirect("operations:center")


@require_POST
def cancel(request, job_id):
    operator(request)
    try:
        Engine(data_root()).cancel(str(job_id), actor=str(request.user.pk))
        audit_requested()
        messages.success(request, "Request cancelled.")
    except (ValueError, RuntimeError, OSError, KeyError):
        messages.error(request, "Request cannot be cancelled.")
    return redirect("operations:center")


@require_safe
def download(request, backup_id):
    operator(request)
    try:
        with fence(data_root()):
            blob = regular(BackupStore(data_root()).path(str(backup_id)), MAX_TOKEN + 128)
            digest = sha(blob)
            verified = any(
                job["state"] == "succeeded"
                and job.get("result", {}).get("backup_id") == str(backup_id)
                and job["result"].get("encrypted_sha256") == digest
                for job in Engine(data_root())._rows()
            )
            if not verified:
                raise OperationError("Verify the backup before download.")
    except (OSError, RuntimeError, ValueError):
        return HttpResponse("Backup unavailable.", status=404, content_type="text/plain")
    audit_requested()
    response = HttpResponse(blob, content_type="application/octet-stream")
    response["Content-Disposition"] = f'attachment; filename="{backup_id}.drdbak"'
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_http_methods(["GET", "HEAD"])
def logs(request):
    operator(request)
    source = request.GET.get("source", "info")
    filters = {
        name: request.GET.get(name, "")
        for name in ("level", "search", "request_id", "since", "until")
    }
    try:
        page = int(request.GET.get("page", "1"))
        downloading = request.GET.get("download") == "1"
        result = query(
            data_root(),
            source,
            allowed_events=allowed_events(),
            **filters,
            page=1 if downloading else page,
            page_size=500 if downloading else 50,
        )
        if downloading:
            audit_requested()
            response = HttpResponse(
                json.dumps(result["rows"], ensure_ascii=True, indent=2),
                content_type="application/json",
            )
            response["Content-Disposition"] = 'attachment; filename="operations-log.json"'
            response["Cache-Control"] = "no-store, private"
            return response
        from django.http import QueryDict

        params = QueryDict(mutable=True)
        params.update({"source": source, **filters})
        prefix = reverse("operations:logs") + "?" + params.urlencode()
        return render(
            request,
            "admin/operations/logs.html",
            context(
                request,
                title="Log center",
                source=source,
                sources=SOURCES,
                levels=sorted(LEVELS),
                filters=filters,
                result=result,
                previous_url=prefix + f"&page={page - 1}",
                next_url=prefix + f"&page={page + 1}",
                download_url=prefix + "&download=1",
            ),
        )
    except (ValueError, RuntimeError, OSError, KeyError):
        return render(
            request,
            "admin/operations/logs.html",
            context(
                request,
                title="Log center",
                source=source,
                sources=SOURCES,
                levels=sorted(LEVELS),
                filters=filters,
                result={},
                error=True,
            ),
            status=400,
        )
