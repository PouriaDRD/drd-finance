"use strict";

const cacheName = "drd-finance-public-v1";
const offline = "/static/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(cacheName).then((cache) => cache.add(offline)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(
    keys.filter((key) => key.startsWith("drd-finance-public-") && key !== cacheName)
      .map((key) => caches.delete(key))
  )));
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.mode !== "navigate") return;
  if (new URL(request.url).origin !== self.location.origin) return;
  // Network-only navigation: never persist private HTML or responses.
  event.respondWith(fetch(request).catch(async () => {
    return (await caches.match(offline)) || Response.error();
  }));
});
