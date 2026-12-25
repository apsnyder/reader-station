const version = __READER_VERSION__
const shell = __READER_SHELL__
const assets = __READER_ASSETS__
const appRoute = /^\/(?:bookmarks|feeds(?:\/explore)?|read-later(?:\/[\da-f-]{36})?|settings(?:\/(?:keys|user))?|account\/(?:access|admin|browser-extension))?$/i

// Keep large format-specific assets out of the initial installation.
const formats = {
  pdf: assets.filter(path => /^\/assets\/(?:book-reader-|pdf[.\/_-]|cursor-editor)/.test(path)),
  epub: assets.filter(path => /^\/assets\/(?:book-reader-|epub-reader-)/.test(path)),
}
const core = assets.filter(path => !formats.pdf.includes(path) && !formats.epub.includes(path)
  && !/\.(?:ttf|woff|md)$|^\/assets\/(?:import-files|zip\.js|dist)-/.test(path))

async function prepareReader(format) {
  const cache = await caches.open(shell)
  const existing = new Set((await cache.keys()).map(request => new URL(request.url).pathname))
  const missing = formats[format].filter(path => !existing.has(path))
  if (missing.length) await cache.addAll(missing)
}

async function install() {
  const cache = await caches.open(shell)
  await cache.addAll(core.map(path => new Request(path, { cache: 'reload' })))
  // Upgrades must keep previously downloaded books usable, including pre-0.15 downloads.
  if (await caches.has('reader-private-library-v1')) {
    const library = await caches.open('reader-private-library-v1')
    const formatsInUse = new Set()
    for (const request of await library.keys()) {
      const path = new URL(request.url).pathname
      if (!path.endsWith('/file')) continue
      const detail = await library.match(path.slice(0, -5))
      const kind = detail && (await detail.json()).kind
      if (kind === 'pdf' || kind === 'epub') formatsInUse.add(kind)
    }
    for (const format of formatsInUse) await prepareReader(format)
  }
}

self.addEventListener('install', event => {
  event.waitUntil(install().catch(async error => {
    await caches.delete(shell)
    throw error
  }))
})

self.addEventListener('message', event => {
  const { type, format } = event.data ?? {}
  if (type === 'version') event.ports[0]?.postMessage(version)
  if (type === 'activate') event.waitUntil(self.skipWaiting())
  if (type === 'prepare-reader' && (format === 'epub' || format === 'pdf')) {
    event.waitUntil(prepareReader(format).then(
      () => event.ports[0].postMessage(true),
      () => event.ports[0].postMessage(false),
    ))
  }
})

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    // Leave the last build's lazy chunks available to tabs still reading it.
    const older = (await caches.keys()).filter(key => key.startsWith('reader-shell-') && key !== shell)
    const clients = await self.clients.matchAll({ includeUncontrolled: true })
    if (clients.length) older.pop()
    await Promise.all(older.map(key => caches.delete(key)))
    await self.clients.claim()
  })())
})

self.addEventListener('fetch', event => {
  const { request } = event
  const url = new URL(request.url)
  if (url.origin !== self.location.origin || request.method !== 'GET') return
  if (request.mode === 'navigate' && appRoute.test(url.pathname)) {
    // Serve HTML and chunks from the same build until the user accepts an upgrade.
    event.respondWith(caches.open(shell).then(async cache => (await cache.match('/')) ?? fetch(request)))
  } else if (url.pathname.startsWith('/assets/') || url.pathname === '/manifest.webmanifest') {
    event.respondWith(caches.open(shell).then(async cache => {
      const hit = await cache.match(request)
      if (hit) return hit
      if (!assets.includes(url.pathname)) {
        const previous = await caches.match(request)
        if (previous) return previous
      }
      return fetch(request)
    }))
  }
})
