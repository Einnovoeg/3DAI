/* 3DAI app shell. Your files and engine responses are never cached. */
const CACHE = '3dai-shell-1.0.0';
const SHELL = [
  './',
  './index.html',
  './styles.css',
  './app.js',
  './viewer.js',
  './manifest.webmanifest',
  './icon.png',
  './icons/icon-192.png',
  './icons/icon-512.png',
  './icons/icon-maskable-512.png',
  './icons/apple-touch-icon.png',
  './vendor/three.module.js',
  './vendor/addons/controls/OrbitControls.js',
  './vendor/addons/environments/RoomEnvironment.js',
  './vendor/addons/loaders/GLTFLoader.js',
  './vendor/addons/loaders/OBJLoader.js',
  './vendor/addons/loaders/STLLoader.js',
  './vendor/addons/utils/BufferGeometryUtils.js',
  './vendor/addons/webxr/VRButton.js',
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      await Promise.allSettled(SHELL.map((url) => cache.add(url)));
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(
        names.filter((name) => name !== CACHE).map((name) => caches.delete(name)),
      );
      await self.clients.claim();
    })(),
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) return;

  if (request.mode === 'navigate') {
    event.respondWith(
      (async () => {
        try {
          const fresh = await fetch(request);
          if (fresh.ok) {
            const cache = await caches.open(CACHE);
            await cache.put('./index.html', fresh.clone()).catch(() => {});
          }
          return fresh;
        } catch (error) {
          return (
            (await caches.match('./index.html')) ||
            (await caches.match('./')) ||
            Response.error()
          );
        }
      })(),
    );
    return;
  }

  event.respondWith(
    (async () => {
      const cached = await caches.match(request);
      if (cached) return cached;
      try {
        const fresh = await fetch(request);
        if (fresh.ok) {
          const cache = await caches.open(CACHE);
          await cache.put(request, fresh.clone()).catch(() => {});
        }
        return fresh;
      } catch (error) {
        return (await caches.match('./index.html')) || Response.error();
      }
    })(),
  );
});
