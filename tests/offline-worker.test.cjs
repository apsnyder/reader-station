// Run the production worker with a small synthetic asset bundle and no network.
const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const test = require('node:test')
const { runInNewContext } = require('node:vm')

const origin = 'https://reader.example'
const script = readFileSync(join(__dirname, '../frontend/offline-worker.js'), 'utf8')
const assets = ['/', '/manifest.webmanifest', '/assets/index-1.js', '/assets/book-reader-1.js',
  '/assets/pdf-reader-1.js', '/assets/pdf/cmaps/test', '/assets/epub-reader-1.js']

function worker({ failed = false, downloaded = false } = {}) {
  const handlers = {}
  const cached = new Set()
  const shell = {
    keys: async () => [...cached].map(path => ({ url: origin + path })),
    match: async path => cached.has(path) ? path : undefined,
    addAll: async requests => {
      if (failed) throw new Error('Install failed')
      for (const request of requests) cached.add(typeof request === 'string' ? request : request.path)
    },
  }
  const library = {
    keys: async () => [{ url: origin + '/api/library/1/file' }],
    match: async path => path === '/api/library/1' ? Response.json({ kind: 'epub' }) : undefined,
  }
  const removed = []
  let activated = false
  runInNewContext(script, {
    __READER_VERSION__: 'test', __READER_SHELL__: 'reader-shell-new', __READER_ASSETS__: assets,
    URL, Request: class { constructor(path) { this.path = path } },
    self: {
      location: { origin },
      addEventListener: (name, handler) => { handlers[name] = handler },
      skipWaiting: async () => { activated = true },
      clients: { matchAll: async () => [{}], claim: async () => {} },
    },
    caches: {
      open: async key => key === 'reader-private-library-v1' ? library : shell,
      has: async key => downloaded && key === 'reader-private-library-v1',
      keys: async () => ['reader-private-library-v1', 'reader-shell-old', 'reader-shell-active', 'reader-shell-new'],
      delete: async key => removed.push(key),
    },
  })
  function dispatch(type, event = {}) {
    let result
    const capture = promise => { result = promise }
    handlers[type]({ respondWith: capture, waitUntil: capture, ...event })
    return result
  }
  const navigate = (path, method = 'GET') => dispatch('fetch', {
    request: { method, url: new URL(path, origin).href, mode: 'navigate' },
  })
  return { cached, removed, dispatch, navigate, activated: () => activated }
}

test('only same-origin application navigations get the cached shell', async () => {
  const app = worker()
  await app.dispatch('install')
  for (const path of ['/', '/feeds?folder=test', '/feeds/explore', '/bookmarks', '/settings/keys',
    '/settings/user', '/account/access', '/account/admin', '/account/browser-extension',
    '/read-later', '/read-later/10000000-0000-4000-8000-000000000000']) {
    assert.equal(await app.navigate(path), '/', path)
  }
  for (const path of ['/api/viewer', '/api/library/1/file', '/auth/login', '/auth/callback', '/mcp',
    '/unknown', '/read-later/invalid', 'https://publisher.example/feeds']) {
    assert.equal(app.navigate(path), undefined, path)
  }
  assert.equal(app.navigate('/feeds', 'POST'), undefined)
})

test('document readers load on demand and downloaded formats survive upgrades', async () => {
  const app = worker()
  await app.dispatch('install')
  assert.deepEqual([...app.cached], assets.slice(0, 3))
  let ready
  await app.dispatch('message', { data: { type: 'prepare-reader', format: 'pdf' },
    ports: [{ postMessage: value => { ready = value } }] })
  assert.equal(ready, true)
  assert.deepEqual([...app.cached], assets.slice(0, -1))

  const upgrade = worker({ downloaded: true })
  await upgrade.dispatch('install')
  assert(upgrade.cached.has('/assets/epub-reader-1.js'))
  assert(upgrade.cached.has('/assets/book-reader-1.js'))
  assert(!upgrade.cached.has('/assets/pdf-reader-1.js'))
  assert(!upgrade.activated())
  await upgrade.dispatch('message', { data: { type: 'activate' } })
  assert(upgrade.activated())
  await upgrade.dispatch('activate')
  assert.deepEqual(upgrade.removed, ['reader-shell-old'])
})

test('failure leaves the active build and private downloads alone', async () => {
  const app = worker({ failed: true })
  await assert.rejects(app.dispatch('install'), /Install failed/)
  assert.deepEqual(app.removed, ['reader-shell-new'])
  assert(!app.activated())
})
