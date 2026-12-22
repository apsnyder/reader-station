import type { components } from './api-schema'
import type { InterchangeSection as Section } from './organization'

type ImportRecords = components['schemas']['ImportRecords']
type ImportIssue = components['schemas']['ImportIssue']
export type ParsedImport = { records: ImportRecords, skipped: number, issues: ImportIssue[] }

const MiB = 1024 * 1024
const MAX_DOCUMENT = 8 * MiB
const MAX_ARCHIVE = 128 * MiB
const MAX_DEPTH = 64

function makeImport(): ParsedImport {
  return { records: { folders: [], entries: [] }, skipped: 0, issues: [] }
}

function skip(result: ParsedImport, label: string, message: string) {
  result.skipped += 1
  if (result.issues.length < 100) result.issues.push({ kind: 'invalid', label: label.slice(0, 300), message })
}

function addFolder(result: ParsedImport, name: string, parent: number | null) {
  if (result.records.folders.length >= 2000) throw new Error('A file can contain at most 2,000 folders.')
  return result.records.folders.push({ name: name.slice(0, 1024), parent }) - 1
}

function addEntry(result: ParsedImport, url: string, title: string, folder: number | null) {
  if (url.length > 4096) {
    skip(result, title || 'Link', 'The URL is too long.')
    return
  }
  if (result.records.entries.length >= 10_000) throw new Error('A file can contain at most 10,000 items.')
  result.records.entries.push({ url, title: title.slice(0, 1024), folder })
}

function text(bytes: Uint8Array, allowLegacyHTML: boolean) {
  const [a, b] = bytes
  const encoding = a === 0xff && b === 0xfe ? 'utf-16le' : a === 0xfe && b === 0xff ? 'utf-16be' : 'utf-8'
  try {
    return new TextDecoder(encoding, { fatal: true }).decode(bytes)
  } catch {
    if (allowLegacyHTML && encoding === 'utf-8') return new TextDecoder('windows-1252').decode(bytes)
    throw new Error('Save the OPML file as UTF-8 or UTF-16 and try again.')
  }
}

async function safariBookmarks(file: File) {
  if (file.size > MAX_ARCHIVE) throw new Error('Safari ZIP archives must be 128 MiB or smaller.')
  const { BlobReader, ZipReader } = await import('@zip.js/zip.js')
  const zip = new ZipReader(new BlobReader(file), { useWebWorkers: false })
  try {
    const candidates = []
    let count = 0
    for await (const entry of zip.getEntriesGenerator()) {
      if (++count > 1024) throw new Error('This ZIP contains too many files.')
      const parts = entry.filename.split('/')
      if (!entry.directory && parts.length <= 2 && parts.every(part => part && !part.startsWith('.') && !part.includes('\\'))
        && parts.at(-1)?.toLowerCase() === 'bookmarks.html') {
        candidates.push(entry)
      }
    }
    if (candidates.length !== 1) {
      throw new Error('The ZIP must contain one Bookmarks.html file. You can also select the bookmark HTML file directly.')
    }
    const [entry] = candidates
    if (entry.encrypted || entry.uncompressedSize > MAX_DOCUMENT || entry.compressedSize > MAX_DOCUMENT) {
      throw new Error('The bookmark file in the ZIP must be unencrypted and 8 MiB or smaller.')
    }
    const chunks: Uint8Array<ArrayBuffer>[] = []
    let total = 0
    await entry.getData(new WritableStream<Uint8Array>({
      write(chunk) {
        total += chunk.byteLength
        if (total > MAX_DOCUMENT) throw new Error('The bookmark file expands beyond 8 MiB.')
        chunks.push(new Uint8Array(chunk))
      },
    }), { checkSignature: true, useWebWorkers: false })
    return new Uint8Array(await new Blob(chunks).arrayBuffer())
  } finally {
    await zip.close()
  }
}

async function parseBookmarkHTML(source: string) {
  const { parse, defaultTreeAdapter: tree } = await import('parse5')
  type Node = import('parse5').DefaultTreeAdapterTypes.Node
  type Element = import('parse5').DefaultTreeAdapterTypes.Element
  const doc = parse(source)
  const result = makeImport()

  function* matching(root: Node, names: ReadonlySet<string>): Generator<Element> {
    const pending = [root]
    while (pending.length) {
      const node = pending.pop()!
      if (tree.isElementNode(node)) {
        if (names.has(node.tagName)) {
          yield node
          continue
        }
        if (['script', 'style', 'template', 'iframe', 'svg', 'object'].includes(node.tagName)) continue
      }
      if ('childNodes' in node) {
        for (let index = node.childNodes.length - 1; index >= 0; index--) pending.push(node.childNodes[index])
      }
    }
  }

  function label(root: Element) {
    const pieces = []
    const pending: Node[] = [root]
    while (pending.length) {
      const node = pending.pop()!
      if (tree.isTextNode(node)) pieces.push(node.value)
      if ('childNodes' in node) {
        for (let index = node.childNodes.length - 1; index >= 0; index--) pending.push(node.childNodes[index])
      }
    }
    return pieces.join('').trim()
  }

  const terms = new Set(['h3', 'a', 'dl'])
  function list(root: Element, parent: number | null, depth: number) {
    if (depth > MAX_DEPTH + 1) throw new Error(`Imports support up to ${MAX_DEPTH} nested folder levels.`)
    // Netscape exports vary: a folder list may be inside its DT or in a following DD.
    let nextFolder: number | null = null
    for (const child of root.childNodes) for (const node of matching(child, terms)) {
      if (node.tagName === 'h3') {
        if (depth > MAX_DEPTH) throw new Error(`Imports support up to ${MAX_DEPTH} nested folder levels.`)
        nextFolder = addFolder(result, label(node), parent)
      } else if (node.tagName === 'dl') {
        list(node, nextFolder ?? parent, nextFolder === null ? depth : depth + 1)
        nextFolder = null
      } else {
        addEntry(result, node.attrs.find(attr => attr.name === 'href')?.value ?? '', label(node), parent)
        nextFolder = null
      }
    }
  }

  const roots = [...matching(doc, new Set(['dl']))]
  for (const root of roots) list(root, null, 1)
  const netscape = doc.childNodes.some(node => tree.isDocumentTypeNode(node) && node.name.toLowerCase() === 'netscape-bookmark-file-1')
  if (!roots.length || (!netscape && !result.records.entries.length && !result.records.folders.length)) {
    throw new Error('Choose a browser bookmark HTML export.')
  }
  return result
}

function parseOPML(source: string) {
  if (/<\s*!\s*DOCTYPE/i.test(source)) throw new Error('OPML files must not contain a document type declaration.')
  const doc = new DOMParser().parseFromString(source, 'application/xml')
  const root = doc.documentElement
  const body = [...root.children].find(child => child.localName === 'body')
  if (root.localName !== 'opml' || !body || doc.doctype || doc.getElementsByTagNameNS('*', 'parsererror').length) {
    throw new Error('Choose a well-formed OPML subscription export.')
  }
  const result = makeImport()
  function walk(node: Element, parent: number | null, depth: number) {
    if (depth > MAX_DEPTH + 1) throw new Error(`Imports support up to ${MAX_DEPTH} nested folder levels.`)
    for (const child of node.children) {
      if (child.localName !== 'outline') continue
      const title = child.getAttribute('text') || child.getAttribute('title') || ''
      const url = [...child.attributes].find(attr => attr.localName.toLowerCase() === 'xmlurl')
      const type = child.getAttribute('type')?.toLowerCase() ?? ''
      if (url || type === 'rss' || type === 'atom') {
        addEntry(result, url?.value ?? '', title, parent)
        walk(child, parent, depth + 1)
      } else if (type === 'include' || type === 'link' || child.hasAttribute('url')) {
        skip(result, title || 'External outline', 'External OPML includes and links are not imported.')
      } else {
        if (depth > MAX_DEPTH) throw new Error(`Imports support up to ${MAX_DEPTH} nested folder levels.`)
        walk(child, addFolder(result, title, parent), depth + 1)
      }
    }
  }
  walk(body, null, 1)
  return result
}

export async function readImport(file: File, section: Section) {
  if (section === 'bookmarks' && /\.zip$/i.test(file.name)) {
    return parseBookmarkHTML(text(await safariBookmarks(file), true))
  }
  if (file.size > MAX_DOCUMENT) throw new Error('Import files must be 8 MiB or smaller.')
  const source = text(new Uint8Array(await file.arrayBuffer()), section === 'bookmarks')
  return section === 'bookmarks' ? parseBookmarkHTML(source) : parseOPML(source)
}
