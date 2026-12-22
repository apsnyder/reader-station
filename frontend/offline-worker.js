const shell = __READER_SHELL__
const assets = __READER_ASSETS__

self.addEventListener('install', event => {
  event.waitUntil(caches.open(shell).then(cache => cache.addAll(assets)).then(() => self.skipWaiting()))
})

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith('reader-shell-') && key !== shell)
    .map(key => caches.delete(key)))).then(() => self.clients.claim()))
})

self.addEventListener('fetch', event => {
  const { request } = event
  const url = new URL(request.url)
  if (url.origin !== self.location.origin || request.method !== 'GET') return
  if (request.mode === 'navigate' && (url.pathname === '/' || /^\/read-later(?:\/[^/]+)?$/.test(url.pathname))) {
    event.respondWith(fetch(request).catch(() => caches.open(shell).then(cache => cache.match('/'))))
  } else if (assets.includes(url.pathname) && url.pathname !== '/') {
    event.respondWith(caches.open(shell).then(async cache => (await cache.match(request)) ?? fetch(request)))
  }
})
