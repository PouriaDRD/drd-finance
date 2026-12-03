# Legacy UI parity

The reference is the original DRD Finance frontend: right-side collapsible menu, compact controls, account block, active route, logout and version footer. Django templates and native dialogs replace React components. Public landing and local Vazir FD remain unchanged. Version is read from pyproject.toml.

The transaction form shows the direction of the selected owner-scoped category; server services derive the sign and ignore submitted type. Import requires a successful preview bound to user, file SHA-256, extension and a 15-minute signed token. No file is retained on the server between requests. The same file is selected again for final submission. Preview shows up to 20 rows; the entire file is validated. Export scopes are month, year and all transactions. The existing 1000-row import limit remains; large full exports may require splitting for reimport.

Admin and debug routes render English using per-request language scoping. The toolbar remains local-superuser-only, with outer English and inner Persian page rendering. Native admin permissions, CSRF, SEO and PWA private-cache policy are unchanged.

Browser verification must include mobile navigation, theme, modal keyboard/focus, errors, drag/drop, import proof, downloads and admin/debug language. This correction does not implement I03 operations or production deployment.
