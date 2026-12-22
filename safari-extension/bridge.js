(() => {
  if (location.origin !== globalThis.READER_STATION_ORIGIN || window !== window.top) return
  const api = globalThis.browser ?? globalThis.chrome

  window.addEventListener('message', async event => {
    if (location.pathname.replace(/\/$/, '') !== '/feeds') return
    const message = event.data
    if (event.source !== window || event.origin !== location.origin ||
        message?.channel !== 'reader-station:request' || typeof message.id !== 'string' ||
        !['ping', 'capture'].includes(message.action)) return
    let result
    try {
      result = await api.runtime.sendMessage({ action: message.action, url: message.url })
    } catch {
      result = { status: 'unavailable' }
    }
    window.postMessage({ channel: 'reader-station:response', id: message.id, result }, location.origin)
  })
})()
