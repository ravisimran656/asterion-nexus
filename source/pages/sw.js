'use strict';
// GitHub Pages demonstration: keeps the site, including the Python runtime, usable offline.
const CACHE = 'nexus-pages-v2';
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) =>
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter((n) => n.startsWith('nexus-pages-') && n !== CACHE)
            .map((n) => caches.delete(n)),
        ),
      )
      .then(() => self.clients.claim()),
  ));
self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET' || new URL(request.url).origin !== location.origin) return;
  const isRuntime = new URL(request.url).pathname.includes('/runtime/');
  event.respondWith(
    // The large Python runtime comes from the cache; other files are refreshed first.
    (isRuntime ? caches.match(request) : Promise.resolve())
      .then((saved) => saved || fetch(request))
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          event.waitUntil(caches.open(CACHE).then((cache) => cache.put(request, copy)));
        }
        return response;
      })
      .catch(() => caches.match(request, { ignoreSearch: true })),
  );
});
