export type SafariCapture = { mode: 'bookmarks' | 'feeds', url: string, title?: string }

const storageKey = 'reader-station:safari-capture'

function readCapture(value: string): SafariCapture | null {
  const fields = new URLSearchParams(value)
  const mode = fields.get('capture')
  const url = fields.get('url')
  if ((mode !== 'bookmarks' && mode !== 'feeds') || !url || url.length > 2048) return null
  try {
    const page = new URL(url)
    if (!['http:', 'https:'].includes(page.protocol) || page.username || page.password) return null
  } catch {
    return null
  }
  return { mode, url, title: fields.get('title')?.slice(0, 300) }
}

export function pendingSafariCapture(hash: string): SafariCapture | null {
  const capture = readCapture(hash.slice(1))
  if (capture) return capture
  try {
    return readCapture(sessionStorage.getItem(storageKey) ?? '')
  } catch {
    return null
  }
}

export function storeSafariCapture(capture: SafariCapture | null) {
  try {
    if (capture) {
      const params = new URLSearchParams({ capture: capture.mode, url: capture.url })
      if (capture.title) params.set('title', capture.title)
      sessionStorage.setItem(storageKey, params.toString())
    } else {
      sessionStorage.removeItem(storageKey)
    }
  } catch {
    // The fragment still supplies the draft when browser storage is unavailable.
  }
}
