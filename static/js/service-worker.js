"use strict";

// Only the explicitly listed static, anonymous offline shell assets are cached.
const cacheName = "drd-finance-public-v6";
const offline = "/static/offline.html";
const assets = new Set([
  offline,
  "/static/js/theme.js",
  "/static/js/offline.js",
  "/static/fonts/vazirmatn/Vazirmatn-Regular-FD.woff2",
  "/static/fonts/vazirmatn/Vazirmatn-Bold-FD.woff2",
]);

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll([...assets].map((path) => new Request(path, { credentials: "omit", cache: "reload", redirect: "error" })));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith("drd-finance-public-") && key !== cacheName).map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  if (!url.search && assets.has(url.pathname)) {
    event.respondWith(fetch(request, { cache: "no-store" }).catch(async () => {
      const cache = await caches.open(cacheName);
      return (await cache.match(url.pathname)) || Response.error();
    }));
    return;
  }
  // Network-only navigation. Never store responses, never intercept POST or admin/auth.
  if (request.mode !== "navigate" || !(url.pathname === "/" || url.pathname === "/guide/" || url.pathname === "/downloads/" || url.pathname.startsWith("/panel/"))) return;
  // Preserve the browser's real redirect chain (especially guest -> login).
  // The navigation remains network-only; no private HTML is cached.
  event.respondWith(fetch(request, { cache: "no-store", redirect: "manual" }).catch(async () => {
    const cache = await caches.open(cacheName);
    const shell = await cache.match(offline);
    if (!shell) return Response.error();
    return new Response(await shell.text(), { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow, noarchive", "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; form-action 'none'" } });
  }));
});
