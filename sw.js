const cacheName = 'naqla-' + self.registration.scope + '-3';
const assets = ['./index.html', './icon.png', './icon512.png', './manifest.webmanifest'];
self.addEventListener('install', event => event.waitUntil(
  caches.open(cacheName).then(cache => cache.addAll(assets))
));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const url = event.request.url;
  if (event.request.method !== 'GET' || !url.startsWith(self.registration.scope)) return;
  const key = url === self.registration.scope ? './index.html' : url;
  event.respondWith(caches.open(cacheName).then(cache => cache.match(key)).then(hit => hit || fetch(event.request)));
});
