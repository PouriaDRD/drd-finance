"use strict";

// Only the public landing page may receive an offline fallback. Authentication,
// admin, financial pages and every mutation use the browser's normal network path.
const cacheName = "drd-finance-public-v2";
const offline = "/static/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(cacheName).then((cache) => cache.add(offline)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith("drd-finance-public-") && key !== cacheName)
      .map((key) => caches.delete(key)));
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || request.mode !== "navigate") return;
  if (url.origin !== self.location.origin || url.pathname !== "/" || url.search) return;
  event.respondWith(fetch(request, { cache: "no-store" }).catch(async () => {
    const cache = await caches.open(cacheName);
    return (await cache.match(offline)) || Response.error();
  }));
});
