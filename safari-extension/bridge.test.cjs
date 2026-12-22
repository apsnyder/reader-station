const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { test } = require('node:test')

test('Reader bridge works after navigating from Bookmarks to Feeds in the same tab', async () => {
  const origin = 'https://reader.example.org'
  const location = {origin, pathname: '/bookmarks'}
  const replies = []
  const requests = []
  let listener
  const window = {
    addEventListener: (_, handle) => { listener = handle },
    postMessage: response => replies.push(response),
  }
  window.top = window
  vm.runInNewContext(fs.readFileSync(__dirname + '/bridge.js', 'utf8'), {
    window, location, READER_STATION_ORIGIN: origin,
    browser: {runtime: {sendMessage: async request => {
      requests.push(request)
      return {status: 'ready'}
    }}},
  })
  const event = {source: window, origin, data: {channel: 'reader-station:request', action: 'ping', id: 'probe'}}
  await listener(event)
  assert.equal(requests.length, 0)
  location.pathname = '/feeds'
  await listener({...event, origin: 'https://other.example.org'})
  assert.equal(requests.length, 0)
  await listener(event)
  assert.equal(requests.length, 1)
  assert.equal(replies[0].result.status, 'ready')
})
