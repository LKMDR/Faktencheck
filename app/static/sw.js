// Minimaler Service Worker: macht die Seite installierbar (Voraussetzung für "Teilen -> Faktencheck").
const CACHE = "faktencheck-v1";
self.addEventListener("install", (e) => e.waitUntil(caches.open(CACHE).then((c) => c.addAll(["/", "/manifest.json"]))));
self.addEventListener("fetch", (e) => {
  if (e.request.method !== "GET") return; // Uploads immer direkt an den Server
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
