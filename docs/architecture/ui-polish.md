# UI interaction and access contract

- Public landing and public guide never render the private sidebar, even for signed-in accounts. The panel guide shares the public guide content and requires authentication.
- Direct requests to the configured admin prefix redirect guests and non-staff users to Home. Staff sign in at the normal account login first; Django model permissions and CSRF are unchanged. The admin link uses the identical active/staff policy.
- The canonical transfer UI is `/panel/finance/import/`. The old export-center route redirects to its export section, preserving validated year/month. Download routes and signed preview confirmation remain unchanged.
- Native selects use compact theme-aware CSS and a custom picker where supported; other browsers retain the accessible native popup. Dialogs dismiss on backdrop clicks except while a write is pending.
- Guide pages, release notes and UI tests use synthetic examples only. Browser acceptance is required separately.

## Authentication and navigation

The public header contains the theme toggle and left-aligned brand. Login remains available from the landing page. Guide links remain in the landing, footer and panel sidebar. Authentication uses existing Django forms, CSRF and safe redirects; logout remains POST-only. Password visibility is browser-local. Scrollbars use CSS theme tokens with native platform fallback for unsupported select pickers.
