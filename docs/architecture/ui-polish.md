# UI interaction and access contract

- Public landing and public guide never render the private sidebar, even for signed-in accounts. The panel guide shares the public guide content and requires authentication.
- Direct requests to the configured admin prefix redirect guests and non-staff users to Home. Staff sign in at the normal account login first; Django model permissions and CSRF are unchanged. The admin link uses the identical active/staff policy.
- The canonical transfer UI is `/panel/finance/import/`. The old export-center route redirects to its export section, preserving validated year/month. Download routes and signed preview confirmation remain unchanged.
- Native selects use compact theme-aware CSS and a custom picker where supported; other browsers retain the accessible native popup. Dialogs dismiss on backdrop clicks except while a write is pending.
- Guide pages, release notes and UI tests use synthetic examples only. Browser acceptance is required separately.
