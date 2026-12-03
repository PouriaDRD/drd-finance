# Presentation and login recovery

- Use local Vazir FD WOFF2 assets from the developer-supplied font archive; six font weights are supported. See `static/fonts/vazirmatn/OFL.txt`. No remote font requests.
- Use the shared SVG sprite and `components/icon.html`; icons are decorative, with accessible text labels. Native Django admin controls remain intact.
- The landing page uses fictional examples, not user data. Private routes retain no-store/noindex. The service worker intercepts only query-free root navigation and never caches private responses.
- `SECURE_REFERRER_POLICY` is `same-origin`; the application does not weaken CSRF or trust arbitrary origins. CSRF errors show generic recovery guidance; detailed reasons and credentials are not exposed.
- Verify real browser login and both themes, mobile layout and offline behavior before I03 release.
