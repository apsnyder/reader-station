const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { test } = require('node:test')

test('simultaneous requests for one article share one Safari tab and receive the isolated script result', async () => {
  const readerOrigin = 'http://127.0.0.1:18088'
  const url = 'https://publisher.example.org/article'
  let onMessage
  let finishCapture
  const finishedCapture = new Promise(resolve => { finishCapture = resolve })
  const calls = []
  vm.runInNewContext(fs.readFileSync(__dirname + '/background.js', 'utf8'), {
    READER_STATION_ORIGIN: readerOrigin, URL, setTimeout, clearTimeout,
    browser: {
      runtime: {onMessage: {addListener(listener) { onMessage = listener }}},
      permissions: {contains: async () => true},
      tabs: {
        create: async options => { calls.push(['create', options.url, options.active]); return {id: 7} },
        get: async () => ({status: 'loading', url}),
        remove: async id => { calls.push(['remove', id]) },
      },
      scripting: {
        async executeScript(options) {
          if (options.files) {
            calls.push(['inject', ...options.files])
            return []
          }
          assert.equal(typeof options.func, 'function')
          calls.push(['capture', options.target.tabId])
          return finishedCapture
        },
      },
    },
  })
  const sender = {tab: {windowId: 2}, url: readerOrigin + '/feeds'}
  const request = value => new Promise(resolve => {
    assert.equal(onMessage({action: 'capture', url: value}, sender, resolve), true)
  })

  const first = request(url)
  const second = request(url)
  const other = await request(url + '/other')
  assert.equal(other.status, 'busy')
  const article = {origin: new URL(url).origin, status: 'ready', blocks: [{kind: 'paragraph', text: 'Example.'}]}
  finishCapture([{result: article}])
  assert.equal(await first, article)
  assert.equal(await second, article)
  assert.deepEqual(calls, [
    ['create', url, false],
    ['inject', 'Readability.js', 'extract.js'],
    ['capture', 7],
    ['remove', 7],
  ])
})
