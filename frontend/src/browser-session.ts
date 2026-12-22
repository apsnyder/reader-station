import type { components } from './api-schema'

type ReaderNode = components['schemas']['ReaderNode']
type ReaderContent = string | ReaderNode
export type BrowserBlock = { kind: 'paragraph' | 'heading' | 'quote' | 'list' | 'code', text: string }
type BrowserStatus = 'ready' | 'permission' | 'signin' | 'unavailable' | 'busy' | 'missing'
export type BrowserArticle = { status: BrowserStatus, blocks?: BrowserBlock[], content?: ReaderContent[] }
const readerTags = new Set<string>('p h1 h2 h3 h4 h5 h6 ul ol li blockquote pre code strong em u del sub sup a br'.split(' '))

function parseReaderContent(value: unknown) {
  let remaining = 100_000
  let budget = 5000
  function parse(nodes: unknown, depth: number): ReaderContent[] {
    if (depth >= 24 || !Array.isArray(nodes)) return []
    const content: ReaderContent[] = []
    for (const node of nodes) {
      if (remaining <= 0 || budget <= 0) break
      budget--
      if (typeof node === 'string') {
        const text = node.slice(0, remaining)
        remaining -= text.length
        if (text) content.push(text)
      } else if (node && typeof node.tag === 'string' && readerTags.has(node.tag)) {
        content.push({
          tag: node.tag,
          children: parse(node.children, depth + 1),
          href: node.tag === 'a' && typeof node.href === 'string' && node.href.length <= 2048 ? node.href : undefined,
        })
      }
    }
    return content
  }
  return Array.isArray(value) ? parse(value, 0) : undefined
}

function send(action: 'ping' | 'capture', timeout: number, signal: AbortSignal, url?: string): Promise<BrowserArticle> {
  return new Promise((resolve, reject) => {
    const id = crypto.randomUUID()
    const origin = window.location.origin
    function cleanup() {
      clearTimeout(timer)
      window.removeEventListener('message', receive)
      signal.removeEventListener('abort', cancel)
    }
    function cancel() {
      cleanup()
      reject(signal.reason)
    }
    function receive(event: MessageEvent) {
      if (event.source !== window || event.origin !== origin || event.data?.channel !== 'reader-station:response' ||
          event.data.id !== id) return
      cleanup()
      const result = event.data.result
      if (!result || !['ready', 'permission', 'signin', 'unavailable', 'busy'].includes(result.status)) {
        resolve({status: 'unavailable'})
        return
      }
      resolve({status: result.status, content: parseReaderContent(result.content), blocks: Array.isArray(result.blocks) ? result.blocks.slice(0, 500).filter(
        (block: BrowserBlock) => block && typeof block.text === 'string' &&
          ['paragraph', 'heading', 'quote', 'list', 'code'].includes(block.kind),
      ).map((block: BrowserBlock) => ({kind: block.kind, text: block.text.slice(0, 100_000)})) : undefined})
    }
    const timer = window.setTimeout(() => {
      cleanup()
      resolve({status: action === 'ping' ? 'missing' : 'unavailable'})
    }, timeout)
    if (signal.aborted) return cancel()
    window.addEventListener('message', receive)
    signal.addEventListener('abort', cancel, { once: true })
    window.postMessage({channel: 'reader-station:request', id, action, url}, origin)
  })
}

export async function readInBrowser(url: string, signal: AbortSignal): Promise<BrowserArticle> {
  const ping = await send('ping', 1_500, signal)
  if (ping.status !== 'ready') return ping
  return send('capture', 16_000, signal, url)
}
