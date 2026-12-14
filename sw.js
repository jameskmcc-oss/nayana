const cachePrefix = `nayana:${self.registration.scope}:`;
const cacheVersion = `${cachePrefix}v11`;
const shell = new URL('./index.html', self.registration.scope).href;
const files = new Set([
  './index.html', './styles.css', './app.js', './volunteer-portal.js', './caller-portal.js', './manifest.webmanifest',
  './icon-192.png', './icon-512.png', './icon-maskable-512.png', './volunteer.png',
].map((path) => new URL(path, self.registration.scope).href));

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheVersion);
    await cache.addAll([...files].map((url) => new Request(url, { cache: 'reload' })));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(cachePrefix) && key !== cacheVersion) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  const page = `${url.origin}${url.pathname}`;
  const isAppPage = request.mode === 'navigate' && (page === shell || page === self.registration.scope);
  if (isAppPage || files.has(request.url)) {
    event.respondWith((async () => {
      const response = await fetch(request, { cache: 'no-cache' }).catch(() => null);
      if (response?.ok) return response;
      const cache = await caches.open(cacheVersion);
      return await cache.match(isAppPage ? shell : request) || response || Response.error();
    })());
  }
});
