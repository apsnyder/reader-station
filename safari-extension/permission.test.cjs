const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const { test } = require('node:test')

const source = fs.readFileSync(__dirname + '/permission.js', 'utf8')
const readerOrigin = 'http://127.0.0.1:18088'

async function popup(tab) {
  const controls = new Map(['#grant', '#add-feed', '#add-bookmark', '#site', '#result'].map(id => [
    id, {
      disabled: true, removeAttribute() {}, focus() {}, hasAttribute(name) { return Boolean(this[name]) },
      addEventListener(_, click) { this.click = click },
    },
  ]))
  const opened = []
  vm.runInNewContext(source, {
    READER_STATION_ORIGIN: readerOrigin, URL, URLSearchParams,
    document: {querySelector: id => controls.get(id)},
    browser: {
      tabs: {query: async () => [tab], create: async options => opened.push(options)},
    },
  })
  await new Promise(resolve => setImmediate(resolve))
  return {controls, opened}
}

test('toolbar sends the current URL and bookmark title in the Reader fragment', async () => {
  const url = 'https://example.org/item?x=one%20two#section'
  const {controls, opened} = await popup({url, title: 'An article & its title', windowId: 9})
  const feeds = new URL(controls.get('#add-feed').href)
  assert.equal(feeds.origin, readerOrigin)
  assert.equal(feeds.pathname, '/feeds')
  assert.equal(feeds.search, '')
  assert.equal(new URLSearchParams(feeds.hash.slice(1)).get('url'), url)

  const bookmark = new URL(controls.get('#add-bookmark').href)
  assert.equal(bookmark.pathname, '/bookmarks')
  assert.equal(bookmark.search, '')
  const fields = new URLSearchParams(bookmark.hash.slice(1))
  assert.equal(fields.get('url'), url)
  assert.equal(fields.get('title'), 'An article & its title')
  for (const id of ['#add-feed', '#add-bookmark']) {
    await controls.get(id).click({preventDefault() {}})
  }
  assert.equal(opened[0].url, feeds.href)
  assert.equal(opened[1].url, bookmark.href)
  assert.equal(opened[0].windowId, 9)
})

test('toolbar keeps capture disabled for internal pages and Reader Station itself', async () => {
  for (const url of ['file:///tmp/page.html', readerOrigin + '/feeds']) {
    const {controls} = await popup({url})
    assert.equal(controls.get('#add-feed').href, undefined)
    assert.equal(controls.get('#add-bookmark').href, undefined)
  }
})
