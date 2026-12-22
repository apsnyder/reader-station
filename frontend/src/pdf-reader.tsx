import { useEffect, useRef } from 'react'
import { AnnotationMode, GlobalWorkerOptions, getDocument } from 'pdfjs-dist/legacy/build/pdf.mjs'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import worker from 'pdfjs-dist/legacy/build/pdf.worker.min.mjs?url'
import 'pdfjs-dist/legacy/web/pdf_viewer.css'
import type { PDFViewer } from 'pdfjs-dist/legacy/web/pdf_viewer.mjs'
import type { BookEntry, BookLayout, DocumentViewProps } from './book-reader'
import type { PdfLocation } from './library-position'
import { requestLibrary } from './library-offline'

GlobalWorkerOptions.workerSrc = worker
const pdfAssets = '/assets/pdf/'
const pageText = (page: number, labels: string[] | null) => labels?.[page - 1] ?? String(page)

function Thumbnail({ pdf, number }: { pdf: PDFDocumentProxy, number: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const element = canvas.current
    if (!element) return
    let active = true
    let render: ReturnType<Awaited<ReturnType<PDFDocumentProxy['getPage']>>['render']> | undefined
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return
      observer.disconnect()
      void pdf.getPage(number).then(page => {
        if (!active) return
        const original = page.getViewport({ scale: 1 })
        const viewport = page.getViewport({ scale: Math.min(140 / original.width, 165 / original.height) })
        element.width = Math.ceil(viewport.width)
        element.height = Math.ceil(viewport.height)
        render = page.render({ canvas: element, viewport, annotationMode: AnnotationMode.DISABLE })
        return render.promise
      }).catch(() => undefined)
    }, { rootMargin: '180px' })
    observer.observe(element)
    return () => { active = false; observer.disconnect(); render?.cancel() }
  }, [pdf, number])
  return <canvas ref={canvas} width={90} height={114} aria-hidden="true" />
}

function readLocation(viewer: PDFViewer, container: HTMLElement): PdfLocation {
  const page = viewer.currentPageNumber
  const element = viewer.getPageView(page - 1)?.div as HTMLElement | undefined
  const box = element?.getBoundingClientRect()
  const offset = box ? Math.min(1, Math.max(0, (container.getBoundingClientRect().top - box.top) / box.height)) : 0
  return { kind: 'pdf', page, offset: Math.round(offset * 1000) / 1000 }
}

export default function PdfReader({ item, layout, register, beforeJump, progress, contents, previews, fail }: DocumentViewProps) {
  const container = useRef<HTMLDivElement>(null)
  const pages = useRef<HTMLDivElement>(null)
  const applyLayout = useRef<((value: BookLayout) => void) | undefined>(undefined)
  const latestLayout = useRef(layout)
  const initial = useRef(item.position?.location)
  const report = useRef(progress)
  report.current = progress
  latestLayout.current = layout

  useEffect(() => {
    const root = container.current
    const view = pages.current
    if (!root || !view) return
    const viewport = root
    const surface = view
    const controller = new AbortController()
    let active = true
    let task: ReturnType<typeof getDocument> | undefined
    let viewer: PDFViewer | undefined
    let observer: ResizeObserver | undefined
    let frame = 0
    let ready = false

    async function load() {
      const components = await import('pdfjs-dist/legacy/web/pdf_viewer.mjs')
      const { EventBus, PDFLinkService, PDFViewer, ScrollMode, SpreadMode } = components
      const response = await requestLibrary(`/api/library/${item.id}/file`, controller.signal)
      if (!response.ok) throw new Error('Could not load this PDF.')
      const data = await response.arrayBuffer()
      if (!active) return
      task = getDocument({
        data, cMapUrl: `${pdfAssets}cmaps/`, standardFontDataUrl: `${pdfAssets}standard_fonts/`,
        wasmUrl: `${pdfAssets}wasm/`, iccUrl: `${pdfAssets}iccs/`, enableXfa: false,
      })
      task.onPassword = () => fail('This PDF requires a password. Open the original in a PDF app.')
      const pdf = await task.promise
      if (!active) return
      const [labels, outline] = await Promise.all([pdf.getPageLabels(), pdf.getOutline()])
      if (!active) return
      const bus = new EventBus()
      const links = new PDFLinkService({ eventBus: bus, externalLinkTarget: 2, externalLinkRel: 'noopener noreferrer' })
      const pdfView = new PDFViewer({
        container: viewport, viewer: surface, eventBus: bus, linkService: links,
        annotationMode: AnnotationMode.ENABLE, enableAutoLinking: false, imageResourcesPath: `${pdfAssets}web/images/`,
        supportsPinchToZoom: false,
      })
      viewer = pdfView
      links.setViewer(pdfView)
      links.setDocument(pdf)
      const originalDestination = links.goToDestination.bind(links)
      links.goToDestination = async destination => { beforeJump(); await originalDestination(destination); publish() }
      const publish = () => {
        if (!ready || !active) return
        const location = readLocation(pdfView, viewport)
        const number = location.page
        const spread = pdfView.spreadMode !== SpreadMode.NONE
        const start = spread && number % 2 === 0 ? number - 1 : number
        const last = spread ? Math.min(start + 1, pdf.numPages) : number
        const first = pageText(start, labels)
        const range = last > start ? `${first}–${pageText(last, labels)}` : first
        report.current({ location, label: `${range} · ${number} / ${pdf.numPages}`,
          previous: start > 1, next: last < pdf.numPages })
      }
      const go = (location: PdfLocation) => {
        const page = Math.max(1, Math.min(pdf.numPages, location.page))
        pdfView.scrollPageIntoView({ pageNumber: page })
        cancelAnimationFrame(frame)
        frame = requestAnimationFrame(() => {
          const box = pdfView.getPageView(page - 1)?.div.getBoundingClientRect()
          if (box && location.offset) {
            viewport.scrollTop += box.top - viewport.getBoundingClientRect().top + box.height * location.offset
          }
          publish()
        })
      }
      function configure(settings: BookLayout) {
        const saved = readLocation(pdfView, viewport)
        pdfView.scrollMode = settings.flow === 'pages' ? ScrollMode.PAGE : ScrollMode.VERTICAL
        pdfView.spreadMode = settings.spread ? SpreadMode.ODD : SpreadMode.NONE
        pdfView.currentScaleValue = settings.zoom === 'fit'
          ? (settings.flow === 'pages' ? 'page-fit' : 'page-width') : String(settings.zoom / 100)
        if (ready) go(saved)
      }
      const initialized = new Promise<void>(resolve => bus.on('pagesinit', () => resolve(), { once: true }))
      bus.on('updateviewarea', publish)
      pdfView.setDocument(pdf)
      await initialized
      if (!active) return
      pdfView.setPageLabels(labels)
      configure(latestLayout.current)
      ready = true
      if (initial.current?.kind === 'pdf') go(initial.current)
      else publish()
      applyLayout.current = configure
      observer = new ResizeObserver(() => {
        if (latestLayout.current.zoom === 'fit') configure(latestLayout.current)
      })
      observer.observe(viewport)
      register({
        go: location => { if (location.kind === 'pdf') go(location) },
        turn: direction => {
          if (direction > 0) pdfView.nextPage()
          else pdfView.previousPage()
          publish()
        },
        page: input => {
          const matched = labels?.indexOf(input) ?? -1
          const page = matched >= 0 ? matched + 1 : Number(input)
          if (!Number.isInteger(page) || page < 1 || page > pdf.numPages) return false
          beforeJump()
          go({ kind: 'pdf', page, offset: 0 })
          return true
        },
      })
      function outlineEntries(entries: NonNullable<typeof outline>): BookEntry[] {
        return entries.filter(entry => entry.dest || validWebLink(entry.url) || entry.items.length).map(entry => ({
          label: entry.title, children: outlineEntries(entry.items),
          select: () => {
            if (entry.dest) void links.goToDestination(entry.dest)
            else if (validWebLink(entry.url)) window.open(entry.url, '_blank', 'noopener,noreferrer')
          },
        }))
      }
      contents(outlineEntries(outline ?? []))
      previews(Array.from({ length: pdf.numPages }, (_, index) => {
        const number = index + 1
        return {
          label: pageText(number, labels),
          preview: <Thumbnail pdf={pdf} number={number} />,
          select: () => { beforeJump(); go({ kind: 'pdf', page: number, offset: 0 }) },
        }
      }))
    }
    void load().catch(() => { if (active) fail('Could not open this PDF.') })
    return () => {
      active = false
      controller.abort()
      observer?.disconnect()
      cancelAnimationFrame(frame)
      applyLayout.current = undefined
      viewer?.setDocument(null)
      void task?.destroy()
    }
  }, [item.id, beforeJump, contents, fail, previews, register])

  useEffect(() => { applyLayout.current?.(layout) }, [layout])
  return <div className="book-stage pdf-stage">
    <div ref={container} className="pdf-viewport" tabIndex={0} role="region" aria-label="PDF pages">
      <div className="pdfViewer" ref={pages} />
    </div>
  </div>
}

function validWebLink(value: string | null | undefined): value is string {
  return !!value && /^https?:\/\//i.test(value)
}
