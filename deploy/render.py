"""Pure, validated rendering of Finance-owned Nginx and systemd configuration."""

from __future__ import annotations

import re
from pathlib import Path

MARKER = "# Managed by DRD Finance; do not edit manually."
SHA_RE = re.compile(r"[0-9a-f]{40}\Z")
DOMAIN_RE = re.compile(r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z")
ROOT = Path("/home/pouria/drd-finance")
WEBROOT = "/var/lib/letsencrypt/drd-finance"
SERVICE = "drd-finance.service"
WORKER = "drd-finance-operations.service"
BACKUP = "drd-finance-backup.service"
TIMERS = ("drd-finance-operations.timer", "drd-finance-backup.timer")


def validate(domain: str, port: int, commit: str) -> None:
    if (
        not DOMAIN_RE.fullmatch(domain)
        or type(port) is not int
        or not 1024 <= port <= 65535
        or port == 8000
        or not SHA_RE.fullmatch(commit)
    ):
        raise ValueError("Invalid managed domain, port or release.")


def nginx(domain: str, port: int, commit: str, *, maintenance=False, tls=True) -> str:
    validate(domain, port, commit)
    http = f"""{MARKER}
limit_req_zone $binary_remote_addr zone=drd_finance_requests:10m rate=10r/s;
server {{
    listen 80;
    server_name {domain};
    access_log off;
    location ^~ /.well-known/acme-challenge/ {{ root {WEBROOT}; try_files $uri =404; }}
    location / {{ {"return 301 https://" + domain + "$request_uri;" if tls else "return 503;"} }}
}}
"""
    if not tls:
        return http
    content = (
        "location / { return 503; }"
        if maintenance
        else f"""location ^~ /static/ {{
        alias /var/www/drd-finance/{commit}/staticfiles/;
        disable_symlinks on;
        autoindex off;
        add_header X-Content-Type-Options nosniff always;
    }}
    location / {{
        limit_req zone=drd_finance_requests burst=30 nodelay;
        limit_req_status 429;
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host {domain};
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Forwarded "";
        proxy_connect_timeout 5s;
        proxy_read_timeout 60s;
        proxy_send_timeout 30s;
    }}"""
    )
    return (
        http
        + f"""server {{
    listen 443 ssl;
    server_name {domain};
    ssl_certificate /etc/letsencrypt/live/{domain}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/{domain}/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    access_log off;
    error_log /var/log/nginx/drd-finance-error.log crit;
    client_max_body_size 3m;
    client_body_timeout 15s;
    send_timeout 60s;
    location ~ ^/(?:media|backups|logs|secrets|var|\\.git|\\.env|\\.operations)(?:/|$) {{ return 404; }}
    {content}
}}
"""
    )


def _base(domain, port, commit):
    validate(domain, port, commit)
    release = ROOT / "releases" / commit
    return f"""[Service]
User=pouria
WorkingDirectory={release}
Environment=DRD_DATA_ROOT={ROOT}
Environment=DRD_STATIC_ROOT={release}/staticfiles
Environment=DJANGO_SETTINGS_MODULE=config.settings.production
Environment=DRD_PUBLIC_ORIGIN=https://{domain}
Environment=DRD_ALLOWED_HOSTS={domain}
Environment=DRD_TRUST_PROXY=1
Environment=DRD_DEBUG_TOOLBAR=0
Environment=DRD_ALLOW_REGISTRATION=0
Environment=PYTHONDONTWRITEBYTECODE=1
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths={ROOT}
ReadOnlyPaths={ROOT}/source {ROOT}/releases {ROOT}/.env
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
"""


def units(domain: str, port: int, commit: str) -> dict[str, str]:
    base = _base(domain, port, commit)
    release = ROOT / "releases" / commit
    python = release / ".venv/bin/python"
    result = {
        SERVICE: f"""{MARKER}
[Unit]
Description=DRD Finance web application
After=network.target
{base}
Type=simple
ExecStart={python} -m gunicorn config.wsgi:application --bind 127.0.0.1:{port} --workers 1 --threads 2 --timeout 45 --graceful-timeout 30 --max-requests 1000 --max-requests-jitter 100 --error-logfile -
Restart=on-failure
RestartSec=3
TimeoutStopSec=45
MemoryMax=512M
TasksMax=64
[Install]
WantedBy=multi-user.target
""",
        WORKER: f"""{MARKER}
[Unit]
Description=DRD Finance allowlisted operations worker
{base}
Type=oneshot
ExecStart={python} manage.py finance_ops worker
TimeoutStartSec=180
MemoryMax=512M
""",
        BACKUP: f"""{MARKER}
[Unit]
Description=DRD Finance encrypted scheduled backup
{base}
Type=oneshot
ExecStart={python} manage.py finance_ops backup
ExecStart={python} manage.py finance_ops retain --keep 14 --confirm RETAIN
ExecStart={python} manage.py prune_rate_limits
TimeoutStartSec=300
MemoryMax=512M
""",
        TIMERS[0]: f"""{MARKER}
[Unit]
Description=DRD Finance operations queue timer
[Timer]
OnBootSec=30s
OnUnitInactiveSec=20s
Unit={WORKER}
[Install]
WantedBy=timers.target
""",
        TIMERS[1]: f"""{MARKER}
[Unit]
Description=DRD Finance daily backup timer
[Timer]
OnCalendar=daily
Persistent=true
RandomizedDelaySec=15m
Unit={BACKUP}
[Install]
WantedBy=timers.target
""",
    }
    return result


def logrotate() -> str:
    return f"""{MARKER}
{ROOT}/logs/info.log {ROOT}/logs/warning.log {ROOT}/logs/error.log {ROOT}/logs/security.log {ROOT}/logs/audit.log {{
    daily
    size 10M
    rotate 14
    missingok
    notifempty
    compress
    delaycompress
    su pouria pouria
    create 0600 pouria pouria
}}
"""
