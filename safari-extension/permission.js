const extension = globalThis.browser ?? globalThis.chrome
const grant = document.querySelector('#grant')
const feed = document.querySelector('#add-feed')
const bookmark = document.querySelector('#add-bookmark')
const description = document.querySelector('#site')
const result = document.querySelector('#result')
const readerOrigin = globalThis.READER_STATION_ORIGIN
let publisherOrigin
let publisherWindowId

async function setup() {
  if (!readerOrigin) {
    description.textContent = 'Download the extension from Reader Station to configure its address.'
    return
  }
  const [tab] = await extension.tabs.query({active: true, currentWindow: true})
  if (!tab?.url) return
  const url = new URL(tab.url)
  if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.href.length > 2048) return
  if (url.origin === readerOrigin) {
    description.textContent = 'Open the original website in Safari to use these actions.'
    return
  }
  publisherOrigin = url.origin
  publisherWindowId = tab.windowId
  description.textContent = url.hostname
  setCaptureLink(feed, 'feeds', url)
  setCaptureLink(bookmark, 'bookmarks', url, (tab.title ?? '').slice(0, 300))
  grant.disabled = url.protocol !== 'https:'
  feed.focus()
}

function setCaptureLink(link, mode, url, title) {
  const destination = new URL(mode === 'bookmarks' ? '/bookmarks' : '/feeds', readerOrigin)
  const capture = new URLSearchParams({capture: mode, url: url.href})
  if (title) capture.set('title', title)
  destination.hash = capture.toString()
  link.href = destination.href
  link.removeAttribute('aria-disabled')
}

for (const link of [feed, bookmark]) {
  link.addEventListener('click', async event => {
    if (!link.hasAttribute('href') || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    try {
      await extension.tabs.create({url: link.href, windowId: publisherWindowId, active: true})
    } catch {
      result.textContent = 'Reader Station could not be opened. Try again.'
    }
  })
}

grant.addEventListener('click', async () => {
  try {
    const allowed = await extension.permissions.request({origins: [publisherOrigin + '/*']})
    result.textContent = allowed ? 'Access granted. Return to Reader Station and retry.' : 'Access was not granted.'
  } catch {
    result.textContent = 'Allow this site in Safari’s extension settings, then retry in Reader Station.'
  }
})
void setup().catch(() => { result.textContent = 'The current page could not be read.' })
