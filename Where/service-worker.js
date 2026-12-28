/* BobSave PWA service worker.
 * Deliberately never caches authenticated HTML pages or API responses.
 * This prevents one account's private data from being replayed from cache.
 */
const CACHE_NAME = 'bobsave-shell-v2';
const OFFLINE_URL = '/offline';

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await cache.addAll([OFFLINE_URL, '/pwa-icon.svg']);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key =>
      (key.startsWith('bobsave-') && key !== CACHE_NAME) || key === 'safeguard-v1'
    ).map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Never cache authenticated or dynamic API responses.
  if (url.pathname.startsWith('/api/') ||
      url.pathname.startsWith('/admin') ||
      url.pathname.startsWith('/for-business') ||
      url.pathname === '/user' ||
      url.pathname === '/devices' ||
      url.pathname === '/where' ||
      url.pathname === '/profile' ||
      url.pathname === '/billing' ||
      url.pathname === '/signin' ||
      url.pathname === '/signup') {
    return;
  }

  if (request.mode === 'navigate') {
    event.respondWith((async () => {
      try {
        return await fetch(request, { cache: 'no-store' });
      } catch (_) {
        const offline = await caches.match(OFFLINE_URL);
        return offline || new Response('You are offline. Reconnect and try again.', {
          status: 503,
          headers: { 'Content-Type': 'text/plain; charset=utf-8' }
        });
      }
    })());
    return;
  }

  // Cache only versioned/static assets; never cache arbitrary HTML.
  const isStaticAsset = /\.(?:css|js|png|jpg|jpeg|webp|svg|woff2?)$/i.test(url.pathname);
  if (!isStaticAsset) return;

  event.respondWith((async () => {
    const cached = await caches.match(request);
    if (cached) return cached;
    const response = await fetch(request);
    if (response.ok && response.type === 'basic') {
      const cache = await caches.open(CACHE_NAME);
      cache.put(request, response.clone()).catch(() => {});
    }
    return response;
  })());
});
