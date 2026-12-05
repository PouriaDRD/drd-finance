# Central configuration and security

The single typed `config/settings/app_config.py` contract is inspired by the configuration separation in DRD Shop. Process variables take precedence over dotenv. `DRD_DATA_ROOT` is an externally supplied deployment setting. Local runtime remains under `var/`.

- `DRD_ALLOW_REGISTRATION` defaults to enabled; explicitly set `0` to disable. The persistent dotenv and operator process overrides remain authoritative.
- `DRD_ADMIN_PATH=admin` controls the admin URL prefix. It is not authentication.
- `DRD_ADMIN_EMAIL` and `DRD_ADMIN_PASSWORD` are optional local or deployment secrets. There is no default password. Explicitly run `manage.py configure_admin --apply` after migrating; clear the password afterwards. The command refuses to elevate an existing ordinary user.
- `DRD_DEBUG_TOOLBAR=1` enables diagnostics only in development, on a loopback request by a signed-in superuser. Production never loads this app or URL.
- CORS is deny-by-default; set exact trusted origins only when needed. CORS is not a CSRF exemption.
- SQLite rate buckets atomically count requests per IP, login/registration scope and authenticated write scope. Production proxy forwarding must be explicitly trusted and overwrite X-Real-IP. Fixed windows allow boundary bursts; reverse proxy limits and concurrency/load QA are required at I03. Prune expired buckets using `manage.py prune_rate_limits`.
- Error pages 400/401/403/404/429/500/503 use generic messages. Browser session login redirects remain intentional; actual 401 HTML responses get the 401 page. Development Django debug pages remain available only in development.
- Public index allowlist contains the landing, guide and downloads pages for anonymous production requests. Private pages and errors receive noindex and no-store. Never publish account metadata. The service worker caches only the static offline page; no financial data is cached.
- Security is not guaranteed by configuration alone. Production proxy, TLS, backups, dependency review, browser and stress QA are mandatory release gates.

## Dependencies

`django-cors-headers` and development-only `django-debug-toolbar` follow the reviewed DRD Shop stack. `defusedxml` hardens spreadsheet XML parsing. JWT/DRF, Celery, Redis, Resend, and commerce-specific libraries are not required for this monolith milestone and are deliberately not imported wholesale.

See [v1.0.1 I01 hardening](v101-i01-hardening.md) for IP trust, bounded retries and recovery evidence.
