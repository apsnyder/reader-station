if (typeof importScripts === 'function') importScripts('origin.js')
const extension = globalThis.browser ?? globalThis.chrome
const readerOrigin = globalThis.READER_STATION_ORIGIN
const activeWindows = new Map()

extension.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (!sender.tab || (sender.frameId ?? 0) !== 0 || !(sender.url ?? sender.tab.url)) return
  const page = new URL(sender.url ?? sender.tab.url)
  // Safari can report the original document URL for a script after SPA navigation.
  // The bridge checks the current route; the background independently checks its origin and frame.
  if (page.origin !== readerOrigin) return
  if (request.action === 'ping') {
    sendResponse({status: 'ready'})
  } else if (request.action === 'capture') {
    capture(request.url, sender.tab.windowId).then(sendResponse, () => sendResponse({status: 'unavailable'}))
    return true
  }
})

async function capture(value, windowId) {
  let url
  try {
    url = new URL(value)
  } catch {
    return {status: 'unavailable'}
  }
  if (url.protocol !== 'https:' || url.port || url.username || url.password ||
      !/\.[a-z][a-z0-9-]*\.?$/i.test(url.hostname) ||
      /\.(localhost|local|internal|test|invalid|onion|lan|home|corp)\.?$/i.test(url.hostname) ||
      url.origin === readerOrigin) return {status: 'unavailable'}

  const permission = {origins: [url.origin + '/*']}
  if (!await extension.permissions.contains(permission)) return {status: 'permission'}
  const active = activeWindows.get(windowId)
  if (active) return active.url === url.href ? active.result : {status: 'busy'}
  const result = captureInTab(url, windowId).finally(() => activeWindows.delete(windowId))
  activeWindows.set(windowId, {url: url.href, result})
  return result
}

function beforeDeadline(operation, deadline) {
  let timer
  const timedOut = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error('Publisher tab timed out.')), Math.max(0, deadline - Date.now()))
  })
  return Promise.race([operation, timedOut]).finally(() => clearTimeout(timer))
}

async function captureInTab(url, windowId) {
  const deadline = Date.now() + 14_000
  let tab
  let expired = false
  try {
    // Safari can resolve tab creation after its navigation has already started.
    const creating = extension.tabs.create({windowId, url: url.href, active: false})
    void creating.then(created => {
      if (expired && created?.id != null) void extension.tabs.remove(created.id).catch(() => {})
    }, () => {})
    tab = await beforeDeadline(creating, deadline)
    let loadedUrl
    while (Date.now() < deadline) {
      const current = await beforeDeadline(extension.tabs.get(tab.id), deadline)
      if (current.url?.startsWith('https://')) {
        if (new URL(current.url).origin !== url.origin) {
          if (current.status === 'complete') return {status: 'signin'}
        } else {
          try {
            if (current.url !== loadedUrl) {
              await beforeDeadline(extension.scripting.executeScript({
                target: {tabId: tab.id}, files: ['Readability.js', 'extract.js'],
              }), deadline)
              loadedUrl = current.url
            }
            const results = await beforeDeadline(extension.scripting.executeScript({
              target: {tabId: tab.id},
              func: () => globalThis.readerStationCapture?.(),
            }), deadline)
            const payload = results?.[0]?.result
            if (!payload) loadedUrl = undefined
            if (payload && payload.origin !== url.origin) return {status: 'signin'}
            if (payload?.status === 'ready' || payload?.status === 'signin') return payload
          } catch {
            // A redirect or an unfinished document can temporarily remove the content script.
            loadedUrl = undefined
          }
        }
      }
      await new Promise(resolve => setTimeout(resolve, 400))
    }
    return {status: 'unavailable'}
  } finally {
    expired = true
    if (tab?.id != null) void extension.tabs.remove(tab.id).catch(() => {})
  }
}
