const CACHE_NAME = 'bobsave-pwa-beta-v15';
const PRECACHE_URLS = ['/', '/manifest.json', '/logo.png', '/logo-small.png'];

// Only public app-shell resources are precached. Authenticated pages and API
// responses are deliberately network-only to prevent private data being stored
// in a shared browser cache.
self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_URLS))
      .catch((error) => console.warn('BobSave beta precache incomplete:', error))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys
        .filter((key) => (key.startsWith('bobsave-pwa-') && key !== CACHE_NAME) || key === 'safeguard-v1')
        .map((key) => caches.delete(key))
    ))
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never cache API data, authenticated workspaces, or account pages.
  if (
    url.pathname.startsWith('/api/') ||
    /^\/(user|devices|where|profile|billing|business)(\/|$)/.test(url.pathname) ||
    url.pathname.startsWith('/admin')
  ) {
    return;
  }

  // Keep page navigations network-first. Only the public home page has an
  // offline fallback; private pages are never served from a stale cache.
  if (request.mode === 'navigate') {
    if (url.pathname !== '/') return;
    event.respondWith(
      fetch(request).then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put('/', copy));
        }
        return response;
      }).catch(async () => {
        const cached = await caches.match('/');
        return cached || new Response('BobSave is offline. Reconnect and try again.', {
          status: 503,
          headers: { 'Content-Type': 'text/plain; charset=utf-8' }
        });
      })
    );
    return;
  }

  // Cache only static same-origin resources. Everything else remains network-only.
  if (['script', 'style', 'image', 'font'].includes(request.destination) ||
      url.pathname === '/manifest.json') {
    event.respondWith(
      caches.match(request).then((cached) => {
        if (cached) return cached;
        return fetch(request).then((response) => {
          if (response.ok) {
            const copy = response.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(request, copy));
          }
          return response;
        });
      })
    );
  }
});
