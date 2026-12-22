import { lazy, Suspense, useCallback, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft, ArrowRight, Bookmark, BookmarkMinus, BookOpen, ChevronLeft, ChevronRight, File,
  GalleryHorizontal, Grid2X2, ListTree, PanelLeft, Rows3, ZoomIn, ZoomOut,
} from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { requestLibrary, updateOfflineBookmarks } from './library-offline'
import { useLibraryPosition } from './library-position'
import type { EpubLocation, PdfLocation } from './library-position'

const PdfReader = lazy(() => import('./pdf-reader'))
const EpubReader = lazy(() => import('./epub-reader'))
type BookLocation = PdfLocation | EpubLocation
type Detail = components['schemas']['LibraryDetail']
type SavedBookmark = components['schemas']['SavedPageBookmark']

export type BookLayout = { spread: boolean, flow: 'pages' | 'scroll', zoom: number | 'fit' }
export type BookEntry = { label: string, select: () => void, preview?: ReactNode, children?: BookEntry[] }
export type BookStatus = { location: BookLocation, label: string, previous: boolean, next: boolean }
export type Navigator = {
  go: (location: BookLocation) => void, turn: (direction: -1 | 1) => void,
  page?: (value: string) => boolean,
}
export type DocumentViewProps = {
  item: Detail, layout: BookLayout, register: (navigator: Navigator) => void,
  beforeJump: () => void, progress: (status: BookStatus) => void,
  contents: (entries: BookEntry[]) => void, previews: (entries: BookEntry[]) => void,
  fail: (message: string) => void,
}

const samePage = (a: BookLocation, b: SavedBookmark['location']) =>
  a.kind === 'pdf' ? b.kind === 'pdf' && a.page === b.page : b.kind === 'epub' && a.cfi === b.cfi

function Entries({ entries, previews }: { entries: BookEntry[], previews: boolean }) {
  return <ol className={previews ? 'book-previews' : 'book-contents'}>
    {entries.map((entry, index) => <li key={index}>
      <button type="button" onClick={entry.select}>{previews && entry.preview}<span>{entry.label}</span></button>
      {entry.children?.length ? <Entries entries={entry.children} previews={false} /> : null}
    </li>)}
  </ol>
}

export default function BookReader({ item }: { item: Detail }) {
  const client = useQueryClient()
  const bookmarkKey = ['library-page-bookmarks', item.id]
  const [layout, setLayout] = useState<BookLayout>({ spread: false, flow: 'pages', zoom: 'fit' })
  const [section, setSection] = useState<'contents' | 'previews' | 'bookmarks' | null>(null)
  const [contents, setContents] = useState<BookEntry[]>([])
  const [previews, setPreviews] = useState<BookEntry[]>([])
  const [status, setStatus] = useState<BookStatus>()
  const [error, setError] = useState('')
  const [positionError, setPositionError] = useState('')
  const [pageInput, setPageInput] = useState('')
  const [historySize, setHistorySize] = useState({ back: 0, forward: 0 })
  const position = useLibraryPosition(item, setPositionError)
  const current = useRef<BookLocation | undefined>(undefined)
  const navigation = useRef<Navigator | undefined>(undefined)
  const history = useRef<{ back: BookLocation[], forward: BookLocation[] }>({ back: [], forward: [] })
  const register = useCallback((value: Navigator) => { navigation.current = value }, [])
  const progress = useCallback((value: BookStatus) => {
    current.current = value.location
    setStatus(value)
    position(value.location, value.previous && !value.next)
  }, [position])
  const beforeJump = useCallback(() => {
    if (!current.current) return
    const stack = history.current
    stack.back.push(current.current)
    if (stack.back.length > 100) stack.back.shift()
    stack.forward = []
    setHistorySize({ back: stack.back.length, forward: 0 })
  }, [])
  const navigateHistory = (direction: 'back' | 'forward') => {
    const stack = history.current
    const target = stack[direction].pop()
    if (!target || !current.current) return
    stack[direction === 'back' ? 'forward' : 'back'].push(current.current)
    setHistorySize({ back: stack.back.length, forward: stack.forward.length })
    navigation.current?.go(target)
  }
  const bookmarks = useQuery({
    queryKey: bookmarkKey,
    queryFn: async () => {
      const response = await requestLibrary(`/api/library/${item.id}/bookmarks`)
      if (!response.ok) throw new Error('Could not load page bookmarks.')
      return response.json() as Promise<SavedBookmark[]>
    },
    networkMode: 'always',
  })
  const currentBookmark = status && bookmarks.data?.find(entry => samePage(status.location, entry.location))
  const mark = useMutation({
    mutationFn: async (change: { location: BookLocation, label: string, key?: string }) => {
      const params = { path: { item_id: item.id } }
      if (change.key) {
        const result = await api.DELETE('/api/library/{item_id}/bookmarks/{key}', {
          params: { path: { ...params.path, key: change.key } },
        })
        if (!result.response.ok) throw requestError(result.error, 'Could not remove the page bookmark.')
        return (bookmarks.data ?? []).filter(entry => entry.key !== change.key)
      }
      const result = await api.POST('/api/library/{item_id}/bookmarks', {
        params, body: { location: change.location, label: change.label.slice(0, 160) },
      })
      if (!result.data) throw requestError(result.error, 'Could not add the page bookmark.')
      const bookmark = result.data
      return [...(bookmarks.data ?? []).filter(entry => entry.key !== bookmark.key), bookmark]
    },
    onSuccess: entries => {
      client.setQueryData(bookmarkKey, entries)
      void updateOfflineBookmarks(item.id, entries)
    },
  })
  const panels = [
    { id: 'contents', label: 'Contents', Icon: ListTree },
    { id: 'previews', label: 'Thumbnails', Icon: Grid2X2 },
    { id: 'bookmarks', label: 'Page bookmarks', Icon: Bookmark },
  ] as const
  const Viewer = item.kind === 'pdf' ? PdfReader : EpubReader
  const epubScroll = item.kind === 'epub' && layout.flow === 'scroll'
  function changeFlow(flow: BookLayout['flow']) {
    setLayout(current => ({ ...current, flow, spread: current.spread && (item.kind === 'pdf' || flow === 'pages') }))
  }
  function changeZoom(delta: number) {
    const next = Math.min(250, Math.max(50, (layout.zoom === 'fit' ? 100 : layout.zoom) + delta))
    setLayout({ ...layout, zoom: next })
  }
  return <div className="book-reader" onKeyDown={event => {
    if (event.target !== event.currentTarget && (event.target as HTMLElement).closest('button, input, select, a')) return
    if (event.key === 'PageDown' || event.key === 'PageUp') {
      event.preventDefault()
      navigation.current?.turn(event.key === 'PageDown' ? 1 : -1)
    }
  }}>
    <div className="book-toolbar" aria-label="Book controls">
      <div className="book-navigation-controls">
        <div className="book-controls">
          <button className="icon-button" type="button" aria-label="Toggle navigation panel" title="Navigation panel"
            aria-expanded={!!section} onClick={() => setSection(section ? null : 'contents')}><PanelLeft size={18} /></button>
          <button className="icon-button" type="button" aria-label="Back in book" title="Back in book"
            disabled={!historySize.back} onClick={() => navigateHistory('back')}><ArrowLeft size={18} /></button>
          <button className="icon-button" type="button" aria-label="Forward in book" title="Forward in book"
            disabled={!historySize.forward} onClick={() => navigateHistory('forward')}><ArrowRight size={18} /></button>
          <button className="icon-button" type="button" aria-label="Previous page" title="Previous page"
            disabled={!status?.previous} onClick={() => navigation.current?.turn(-1)}><ChevronLeft size={20} /></button>
          <button className="icon-button" type="button" aria-label="Next page" title="Next page"
            disabled={!status?.next} onClick={() => navigation.current?.turn(1)}><ChevronRight size={20} /></button>
        </div>
        <div className="book-location">
          {item.kind === 'pdf' && <form onSubmit={event => {
            event.preventDefault()
            if (navigation.current?.page?.(pageInput.trim())) setPageInput('')
          }}>
            <input aria-label="Go to page" placeholder="Page" type="text" value={pageInput}
              onChange={event => setPageInput(event.target.value)} />
          </form>}
          <span role="status">{status?.label ?? (error ? '' : 'Opening…')}</span>
        </div>
      </div>
      <div className="book-display-controls">
        <div className="book-controls book-layout-controls">
          <div className="book-segmented" role="group" aria-label="Page view">
            <button className="icon-button" type="button" aria-label="Single page" title="Single page"
              aria-pressed={!layout.spread} onClick={() => setLayout({ ...layout, spread: false })}><File size={17} aria-hidden="true" /></button>
            <button className="icon-button" type="button" aria-label="Two pages"
              title={epubScroll ? 'Two pages requires paginated EPUB view' : 'Two pages'}
              aria-pressed={layout.spread} disabled={epubScroll} onClick={() => setLayout({ ...layout, spread: true })}>
              <BookOpen size={18} aria-hidden="true" />
            </button>
          </div>
          <div className="book-segmented" role="group" aria-label="Pagination mode">
            <button className="icon-button" type="button" aria-label="Paginated" title="Paginated"
              aria-pressed={layout.flow === 'pages'} onClick={() => changeFlow('pages')}><GalleryHorizontal size={17} aria-hidden="true" /></button>
            <button className="icon-button" type="button" aria-label="Continuous scrolling" title="Continuous scrolling"
              aria-pressed={layout.flow === 'scroll'} onClick={() => changeFlow('scroll')}><Rows3 size={17} aria-hidden="true" /></button>
          </div>
        </div>
        <div className="book-controls">
          <button className="icon-button" type="button" aria-label="Zoom out" title="Zoom out" onClick={() => changeZoom(-10)}><ZoomOut size={17} /></button>
          <button className="secondary book-fit" type="button" aria-label="Reset zoom to fit" title="Reset zoom to fit"
            aria-pressed={layout.zoom === 'fit'}
            onClick={() => setLayout({ ...layout, zoom: 'fit' })}>{layout.zoom === 'fit' ? 'Fit' : `${layout.zoom}%`}</button>
          <button className="icon-button" type="button" aria-label="Zoom in" title="Zoom in" onClick={() => changeZoom(10)}><ZoomIn size={17} /></button>
          <button className={currentBookmark ? 'icon-button danger' : 'icon-button'} type="button" aria-label={currentBookmark ? 'Remove page bookmark' : 'Bookmark this page'}
            title={currentBookmark ? 'Remove page bookmark' : 'Bookmark this page'} aria-pressed={!!currentBookmark}
            disabled={!status || mark.isPending} onClick={() => {
              if (status) mark.mutate({ location: status.location, label: status.label, key: currentBookmark?.key })
            }}><Bookmark size={18} fill={currentBookmark ? 'currentColor' : 'none'} /></button>
        </div>
      </div>
    </div>
    {(error || positionError || mark.error) && <p className="notice" role="status">{error || positionError || mark.error?.message}</p>}
    <div className="book-workspace">
      {section && <aside className="book-navigation" aria-label="Book navigation">
        <div className="book-navigation-tabs">
          <div className="book-segmented" role="group" aria-label="Navigation panel view">
            {panels.map(({ id, label, Icon }) => <button className="icon-button" type="button" key={id}
              aria-label={label} title={label} aria-pressed={id === section} onClick={() => setSection(id)}>
              <Icon size={18} aria-hidden="true" />
            </button>)}
          </div>
        </div>
        {section === 'contents' && (contents.length ? <Entries entries={contents} previews={false} /> : <p>No table of contents.</p>)}
        {section === 'previews' && <Entries entries={previews} previews />}
        {section === 'bookmarks' && <>
          {bookmarks.error && <p className="error" role="alert">{bookmarks.error.message}</p>}
          {!bookmarks.error && !bookmarks.data?.length && <p>No page bookmarks yet.</p>}
          <ul className="book-bookmarks">
            {bookmarks.data?.map(entry => <li key={entry.key}>
              <button type="button" onClick={() => {
                if (entry.location.kind !== 'article') { beforeJump(); navigation.current?.go(entry.location) }
              }}>{entry.label}</button>
              <button className="icon-button danger" type="button" aria-label={`Remove bookmark ${entry.label}`} disabled={mark.isPending}
                onClick={() => { if (entry.location.kind !== 'article') mark.mutate({ ...entry, location: entry.location }) }}>
                <BookmarkMinus size={16} aria-hidden="true" />
              </button>
            </li>)}
          </ul>
        </>}
      </aside>}
      <Suspense fallback={<p role="status">Loading document viewer…</p>}>
        <Viewer item={item} layout={layout} register={register} beforeJump={beforeJump} progress={progress}
          contents={setContents} previews={setPreviews} fail={setError} />
      </Suspense>
    </div>
  </div>
}
