"""Central SEO policy: only explicitly public routes may be indexed."""

from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.templatetags.static import static
from django.urls import reverse
from django.utils.cache import add_never_cache_headers, patch_cache_control
from django.utils.html import escape
from django.views.decorators.http import require_safe

PUBLIC_ROUTES = frozenset({"home", "guide", "downloads"})


def metadata(request):
    """Never derive metadata from query strings, account details or private paths."""
    match = getattr(request, "resolver_match", None)
    public = bool(
        match
        and match.view_name in PUBLIC_ROUTES
        and not getattr(getattr(request, "user", None), "is_authenticated", False)
        and not settings.DEBUG
    )
    origin = settings.APP_CONFIG.public_origin
    route = match.view_name if match else "home"
    titles = {
        "guide": "راهنمای مدیریت مالی شخصی | DRD Finance",
        "downloads": "دانلود و نصب وب‌اپ DRD Finance",
    }
    descriptions = {
        "guide": "راهنمای ساخت دسته‌بندی، ثبت تراکنش، گزارش مالی و ورود و خروج فایل در DRD Finance.",
        "downloads": "راهنمای نصب DRD Finance روی موبایل و کامپیوتر از طریق مرورگر.",
    }
    return {
        "seo": {
            "public": public,
            "canonical": origin
            + reverse(match.view_name if match and match.view_name in PUBLIC_ROUTES else "home"),
            "image": origin + static("brand/og.png"),
            "registration": settings.APP_CONFIG.registration,
            "title": titles.get(route, "DRD Finance | مدیریت مالی شخصی و ثبت درآمد و هزینه"),
            "description": descriptions.get(
                route,
                "با DRD Finance درآمد و هزینه‌ها را ثبت کنید، گزارش مالی بگیرید و اطلاعاتتان را با Excel و CSV مدیریت کنید.",
            ),
        }
    }


class IndexPolicyMiddleware:
    """Fail closed for all non-public HTML and private dynamic responses."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = getattr(request, "resolver_match", None)
        public = bool(
            match
            and match.view_name in PUBLIC_ROUTES
            and response.status_code == 200
            and not getattr(getattr(request, "user", None), "is_authenticated", False)
            and not settings.DEBUG
        )
        if public:
            # Revalidate public HTML so deployment cannot combine an old shell
            # with a newer version of the stylesheet.
            patch_cache_control(response, no_cache=True)
        else:
            response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
            if not match or match.view_name not in {
                "robots",
                "sitemap",
                "manifest",
                "service_worker",
            }:
                add_never_cache_headers(response)
        return response


@require_safe
def robots(request):
    """Block private surfaces without advertising a custom admin path."""
    text = (
        "User-agent: *\nDisallow: /\n"
        if settings.DEBUG
        else "User-agent: *\nAllow: /$\nAllow: /guide/$\nAllow: /downloads/$\nAllow: /static/\nDisallow: /\n"
    )
    if not settings.DEBUG:
        text += "Sitemap: " + settings.APP_CONFIG.public_origin + reverse("sitemap") + "\n"
    return HttpResponse(text, content_type="text/plain; charset=utf-8")


@require_safe
def sitemap(request):
    """Publish only canonical public pages."""
    urls = "".join(
        f"<url><loc>{escape(settings.APP_CONFIG.public_origin + reverse(route))}</loc></url>"
        for route in ("home", "guide", "downloads")
    )
    return HttpResponse(
        f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>',
        content_type="application/xml",
    )


@require_safe
def browser_icon(request, *, asset):
    """Handle standard root icon probes without exposing media or private paths."""
    if asset not in {"brand/favicon.ico", "brand/icon-180.png"}:
        raise ValueError("Unexpected browser icon asset.")
    return HttpResponseRedirect(static(asset))


@require_safe
def manifest(request):
    """Return install metadata for the public application shell."""
    response = JsonResponse(
        {
            "id": "/",
            "name": "DRD Finance",
            "short_name": "DRD Finance",
            "lang": "fa",
            "dir": "rtl",
            "start_url": reverse("dashboard"),
            "scope": "/",
            "display": "standalone",
            "background_color": "#111418",
            "theme_color": "#142238",
            "icons": [
                {"src": static("brand/icon-192.png"), "sizes": "192x192", "type": "image/png"},
                {"src": static("brand/icon-512.png"), "sizes": "512x512", "type": "image/png"},
                {
                    "src": static("brand/maskable-512.png"),
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "maskable",
                },
            ],
        },
        content_type="application/manifest+json",
    )
    response["Cache-Control"] = "no-cache"
    return response


@require_safe
def service_worker(request):
    """Serve the worker at root scope without caching private content."""
    from pathlib import Path

    source = (Path(settings.BASE_DIR) / "static/js/service-worker.js").read_text(encoding="utf-8")
    response = HttpResponse(source, content_type="application/javascript")
    response["Cache-Control"] = "no-cache"
    response["Service-Worker-Allowed"] = "/"
    return response
