import { useEffect, useRef, useState } from 'react'
import ePub, { EpubCFI } from 'epubjs'
import type { Book, Contents, Location, NavItem, Rendition } from 'epubjs'
import type { BookEntry, BookLayout, DocumentViewProps } from './book-reader'
import { requestLibrary } from './library-offline'

const namespace = 'http://www.w3.org/1999/xhtml'
const bookOrigin = 'https://epub.invalid'
const bookPolicy = "default-src 'none'; img-src blob: data:; style-src 'unsafe-inline' blob: data:; font-src blob: data:; media-src blob: data:; object-src 'none'; form-action 'none'; base-uri 'none'"

function makeSafe(doc: Document) {
  for (const element of doc.querySelectorAll('script, iframe, frame, object, embed, form, meta[http-equiv]')) element.remove()
  for (const [index, link] of Array.from(doc.querySelectorAll('a[href]')).entries()) {
    const href = link.getAttribute('href')
    if (!href) continue
    link.setAttribute('data-reader-link', href)
    link.setAttribute('href', `about:srcdoc#reader-link-${index}`)
    link.removeAttribute('target')
  }
  let head = doc.querySelector('head')
  if (!head && doc.documentElement.localName === 'html') {
    head = doc.createElementNS(namespace, 'head')
    doc.documentElement.prepend(head)
  }
  if (head) {
    const csp = doc.createElementNS(namespace, 'meta')
    csp.setAttribute('http-equiv', 'Content-Security-Policy')
    csp.setAttribute('content', bookPolicy)
    head.prepend(csp)
  }
}

async function withTimeout<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  let timer = 0
  let abort: () => void = () => undefined
  try {
    return await Promise.race([promise, new Promise<never>((_, reject) => {
      abort = () => reject(new Error('EPUB loading stopped.'))
      signal.addEventListener('abort', abort, { once: true })
      timer = window.setTimeout(abort, 12000)
    })])
  } finally {
    window.clearTimeout(timer)
    signal.removeEventListener('abort', abort)
  }
}

function epubTarget(paths: Map<string, string>, href: string, base: string): string | undefined {
  try {
    const url = new URL(href, new URL(base, bookOrigin))
    if (url.origin !== bookOrigin) return undefined
    const section = paths.get(decodeURI(url.pathname))
    return section ? `${section}${url.hash}` : undefined
  } catch {
    return undefined
  }
}

function EpubThumbnail({ book, index }: { book: Book, index: number }) {
  const frame = useRef<HTMLIFrameElement>(null)
  const [source, setSource] = useState('')
  useEffect(() => {
    if (!frame.current) return
    let active = true
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return
      observer.disconnect()
      const section = book.spine.get(index)
      void Promise.resolve(section.render(book.load.bind(book))).then(markup => {
        if (active) setSource(markup)
      }).catch(() => undefined)
    }, { rootMargin: '150px' })
    observer.observe(frame.current)
    return () => { active = false; observer.disconnect() }
  }, [book, index])
  return <span className="epub-thumbnail" aria-hidden="true">
    <iframe ref={frame} sandbox="" title="EPUB page preview" tabIndex={-1} srcDoc={source} />
  </span>
}

export default function EpubReader({ item, layout, register, beforeJump, progress, contents, previews, fail }: DocumentViewProps) {
  const stage = useRef<HTMLDivElement>(null)
  const host = useRef<HTMLDivElement>(null)
  const initial = useRef(item.position?.location)
  const latestLayout = useRef(layout)
  const configure = useRef<((value: BookLayout) => void) | undefined>(undefined)
  const report = useRef(progress)
  latestLayout.current = layout
  report.current = progress

  useEffect(() => {
    const target = host.current
    const viewport = stage.current
    if (!target || !viewport) return
    const surface = target
    const screen = viewport
    const controller = new AbortController()
    let active = true
    let book: Book | undefined
    let rendition: Rendition | undefined
    let observer: ResizeObserver | undefined
    let lastCfi = initial.current?.kind === 'epub' ? initial.current.cfi : undefined
    let currentLayout = latestLayout.current
    let configuring = false
    let queued = false
    let renderedWidth = 0
    let renderedHeight = 0
    let linkWatch = 0

    async function load() {
      const response = await requestLibrary(`/api/library/${item.id}/file`, controller.signal)
      if (!response.ok) throw new Error('Could not load this EPUB.')
      const bytes = await response.arrayBuffer()
      if (!active) return
      const publication = ePub({ replacements: 'blobUrl' })
      book = publication
      publication.spine.hooks.content.register(makeSafe)
      publication.on('openFailed', () => { if (active) fail('Could not open this EPUB.') })
      await withTimeout(publication.open(bytes, 'binary'), controller.signal)
      publication.spine.hooks.serialize.register((_markup: string, section: { output: string }) => {
        if (!section.output.includes('http-equiv="Content-Security-Policy"')) {
          section.output = `<meta http-equiv="Content-Security-Policy" content="${bookPolicy}">${section.output}`
        }
      })
      await withTimeout(publication.ready, controller.signal)
      if (!active) return
      const metadata = await publication.loaded.metadata
      const fixed = metadata.layout === 'pre-paginated'
      const navPath = publication.packaging.navPath || publication.packaging.ncxPath
      const navigationBase = navPath ? new URL(publication.resolve(navPath), bookOrigin).pathname : '/'
      const toc = publication.navigation.toc
      const spine = publication.packaging.spine
      const paths = new Map<string, string>()
      spine.forEach((_, index) => {
        const section = publication.spine.get(index)
        if (section) paths.set(decodeURI(new URL(section.url, bookOrigin).pathname), section.href)
      })
      const cfi = new EpubCFI()
      const pageLinks = new WeakMap<Document, { follow: (href: string) => void, seen: string }>()
      // WebKit may perform native fragment navigation inside a script-disabled frame
      // without delivering the click or hashchange to listeners installed by its parent.
      linkWatch = window.setInterval(() => {
        if (!active || document.hidden) return
        for (const frame of surface.querySelectorAll('iframe')) {
          const doc = frame.contentDocument
          const links = doc && pageLinks.get(doc)
          if (!doc || !links) continue
          const hash = new URL(doc.URL).hash
          if (hash === links.seen) continue
          links.seen = hash
          if (!/^#reader-link-\d+$/.test(hash)) continue
          const href = doc.querySelector(`a[href="about:srcdoc${hash}"]`)?.getAttribute('data-reader-link')
          if (href) {
            links.follow(href)
            doc.defaultView?.location.replace('about:srcdoc#reader-link-ready')
          }
        }
      }, 100)

      function display(href?: string) {
        if (!rendition || !active) return Promise.resolve()
        return rendition.display(href).catch(() => {
          if (active) fail('Could not open that location in this EPUB.')
        })
      }

      const sectionTitles = new Map<number, string>()
      function tocEntries(nodes: NavItem[]): BookEntry[] {
        return nodes.flatMap(node => {
          const destination = epubTarget(paths, node.href, navigationBase)
          const children = tocEntries(node.subitems ?? [])
          if (!destination) return children
          const section = publication.spine.get(destination.split('#')[0])
          if (section && !sectionTitles.has(section.index)) sectionTitles.set(section.index, node.label.trim())
          return [{ label: node.label.trim(), children, select: () => { beforeJump(); void display(destination) } }]
        })
      }
      contents(tocEntries(toc))
      const authoredPages = new Map<number, { label: string, fragment: string }[]>()
      if (navPath) {
        try {
          const nav = await publication.load(navPath) as Document
          const pageList = Array.from(nav.querySelectorAll('nav')).find(element =>
            element.getAttribute('epub:type')?.split(/\s+/).includes('page-list'))
          const markers = pageList
            ? Array.from(pageList.querySelectorAll('a[href]')).map(element => ({
              href: element.getAttribute('href'), text: element.textContent,
            }))
            : Array.from(nav.querySelectorAll('pageTarget')).map(element => ({
              href: element.querySelector('content')?.getAttribute('src'), text: element.querySelector('text')?.textContent,
            }))
          for (const marker of markers) {
            const target = marker.href && epubTarget(paths, marker.href, navigationBase)
            const label = marker.text?.trim()
            if (!target || !label) continue
            const [path, fragment = ''] = target.split('#')
            const section = publication.spine.get(path)
            if (!section) continue
            const pages = authoredPages.get(section.index) ?? []
            pages.push({ label, fragment })
            authoredPages.set(section.index, pages)
          }
        } catch {
          // EPUBs without a readable authored page list still have viewport-relative pagination.
        }
      }
      if (!active) return
      function relocate(location: Location) {
        if (!active || configuring || !location.start?.cfi) return
        const { start, end } = location
        lastCfi = start.cfi
        const section = publication.spine.get(start.index)
        const chapter = sectionTitles.get(start.index) || `Section ${start.index + 1}`
        let authored: string | undefined
        for (const marker of authoredPages.get(start.index) ?? []) {
          try {
            const element = marker.fragment && !marker.fragment.startsWith('epubcfi(')
              ? section.document?.getElementById(decodeURIComponent(marker.fragment)) : section.document?.body
            const target = marker.fragment.startsWith('epubcfi(') ? marker.fragment : element && section.cfiFromElement(element)
            if (target && cfi.compare(target, start.cfi) <= 0) authored = marker.label
          } catch {
            // Ignore malformed page anchors.
          }
        }
        const currentPage = start.displayed?.page ?? 1
        const lastPage = start.index === end?.index ? end?.displayed?.page ?? currentPage : currentPage
        const range = lastPage > currentPage ? `${currentPage}–${lastPage}` : String(currentPage)
        const label = authored
          ? `Page ${authored} · ${chapter}`
          : fixed ? `${start.index + 1}${end && end.index > start.index ? `–${end.index + 1}` : ''} / ${spine.length}`
            : `${chapter} · ${range} / ${start.displayed?.total ?? 1}`
        report.current({ location: { kind: 'epub', cfi: start.cfi, section: start.index + 1 },
          label, previous: !location.atStart, next: !location.atEnd })
      }

      async function render(settings: BookLayout) {
        if (!active) return
        if (configuring) { queued = true; return }
        configuring = true
        const saved = lastCfi
        try {
          let next = rendition
          const stretch = fixed && settings.zoom !== 'fit' ? settings.zoom / 100 : 1
          const width = Math.max(1, Math.round(screen.clientWidth * stretch))
          const height = Math.max(1, Math.round(screen.clientHeight * stretch))
          surface.style.width = `${width}px`
          surface.style.height = `${height}px`
          if (!next || settings.flow !== currentLayout.flow) {
            next?.destroy()
            surface.replaceChildren()
            next = publication.renderTo(surface, {
              manager: settings.flow === 'scroll' ? 'continuous' : 'default', width, height,
              flow: settings.flow === 'scroll' ? 'scrolled-continuous' : 'paginated',
              spread: settings.spread ? 'always' : 'none', minSpreadWidth: 1, allowScriptedContent: false,
            })
            rendition = next
            next.on('relocated', relocate)
            next.hooks.content.register((content: Contents) => {
              const frame = content.document.defaultView?.frameElement
              frame?.setAttribute('title', 'EPUB page')
              const home = publication.spine.get(content.sectionIndex)
              const base = new URL(home.url, bookOrigin).pathname
              function follow(href: string) {
                if (/^https?:\/\//i.test(href)) {
                  window.open(href, '_blank', 'noopener,noreferrer')
                  return
                }
                const destination = epubTarget(paths, href, base)
                if (destination) { beforeJump(); void display(destination) }
              }
              for (const link of content.document.querySelectorAll<HTMLElement>('a[data-reader-link]')) {
                link.addEventListener('click', event => {
                  event.preventDefault()
                  event.stopImmediatePropagation()
                  const href = link.getAttribute('data-reader-link')
                  if (href) follow(href)
                }, { capture: true })
              }
              pageLinks.set(content.document, { follow, seen: '' })
            })
            await next.started
          } else {
            if (settings.spread !== currentLayout.spread) next.spread(settings.spread ? 'always' : 'none', 1)
            if (width !== renderedWidth || height !== renderedHeight) next.resize(width, height)
          }
          currentLayout = settings
          renderedWidth = width
          renderedHeight = height
          if (!fixed) next.themes.fontSize(`${settings.zoom === 'fit' ? 100 : settings.zoom}%`)
          await next.display(saved).catch(async () => {
            if (saved && active) await next.display()
          })
        } finally {
          configuring = false
          if (active) void rendition?.reportLocation()
          if (queued && active) { queued = false; void render(latestLayout.current) }
        }
      }
      configure.current = settings => { void render(settings).catch(() => { if (active) fail('Could not change the EPUB layout.') }) }
      register({
        go: location => { if (location.kind === 'epub') void display(location.cfi) },
        turn: direction => {
          const move = direction > 0 ? rendition?.next() : rendition?.prev()
          void move?.catch(() => { if (active) fail('Could not turn the page.') })
        },
      })
      previews(spine.flatMap((_, index) => {
        const section = publication.spine.get(index)
        if (!section?.linear) return []
        return [{
          label: fixed ? `Page ${index + 1}` : sectionTitles.get(index) || `Section ${index + 1}`,
          preview: <EpubThumbnail book={publication} index={index} />,
          select: () => { beforeJump(); void display(section.href) },
        }]
      }))
      await render(latestLayout.current)
      if (!active) return
      observer = new ResizeObserver(() => {
        const current = latestLayout.current
        const scale = fixed && current.zoom !== 'fit' ? current.zoom / 100 : 1
        if (Math.round(screen.clientWidth * scale) !== renderedWidth || Math.round(screen.clientHeight * scale) !== renderedHeight) {
          configure.current?.(current)
        }
      })
      observer.observe(screen)
    }
    void load().catch(() => { if (active) fail('Could not open this EPUB.') })
    return () => {
      active = false
      controller.abort()
      observer?.disconnect()
      window.clearInterval(linkWatch)
      configure.current = undefined
      rendition?.destroy()
      book?.destroy()
    }
  }, [item.id, beforeJump, contents, fail, previews, register])

  useEffect(() => { configure.current?.(layout) }, [layout])
  return <div className="book-stage epub-stage" ref={stage} tabIndex={0} role="region" aria-label="EPUB pages">
    <div className="epub-host" ref={host} />
  </div>
}
