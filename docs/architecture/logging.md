# Operational logging

The DRD Shop request-correlation architecture is adapted for personal finance.

## Channels

| File | Contents |
| --- | --- |
| `info.log` | Exact INFO operational events |
| `warning.log` | Exact WARNING operational events |
| `error.log` | ERROR and CRITICAL operational events |
| `security.log` | Authentication and Django security events |
| `audit.log` | Successful category and transaction service events after commit |

Security and audit events go to their dedicated channel and the console, not the general severity files. Files are created on first use. Local development uses `var/logs/`, with 10 MiB rotation and five retained files per channel (single process). Tests explicitly use console-only logging. Production uses `DRD_DATA_ROOT/logs/` and Linux `WatchedFileHandler`; I03 must install external logrotate, secure file permissions, and bounded retention. Do not deploy I01 as production.

## Privacy and correlation

The server generates a fresh UUID for each request and returns `X-Request-ID`. Middleware resets the ContextVar after every request. HTTP events include method, named route, status, and elapsed milliseconds. They omit raw paths, query strings, bodies, headers, IP addresses, and user identifiers. Arbitrary third-party message text and exception messages are intentionally suppressed; exception classes and final source locations remain for diagnostics. Do not enable unsanitized HTTP access logs in Gunicorn or Nginx; I03 must enforce this independently.

The audit channel is an operational event trail, not an immutable ledger. It records action names and request correlation, not amounts, descriptions or identities. Django's existing permissions and login history remain unchanged. Failed transactions do not schedule success events. Operational logs are not a substitute for financial database reconciliation.

For debugging, use synthetic data in a local environment; never copy private data into logs or issue reports.
