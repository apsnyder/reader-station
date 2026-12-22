import { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Link, useLocation, useParams, useSearchParams } from 'react-router'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Archive, ArchiveRestore, ArrowLeft, ArrowUpRight, BookOpen, CheckCheck, CircleCheck, CircleDashed, CircleDot, CloudDownload, CloudOff, Download, Globe, Info, RefreshCw, X } from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { hasOffline, keepOffline, offlineItems, rememberLibraryAssignments, rememberLibraryView, rememberRefreshedArticle, removeOffline, requestLibrary, syncOfflinePosition } from './library-offline'
import { ItemTable } from './item-table'
import { useActionFeedback } from './action-context'
import { LibraryBookmark } from './save-actions'
import { useLibraryState } from './library-state'
import { useLibraryPosition } from './library-position'
import { capturePosition, paragraphs, positionText, restorePosition } from './reading-progress'
import { ReaderMarkup } from './reader-markup'
import { parseReaderMarkdown } from './reader-markdown'
import { ReaderFormatting } from './reader-formatting'
import { defaultReaderPreferences, useReaderPreferences } from './reader-preferences'
import { ActiveOrganizationFilters, selectedTagIds, useOrganization } from './organization'
import { ItemInfo } from './item-info'
import { loadTreeItems } from './folder-tree'
import './library.css'

const BookReader = lazy(() => import('./book-reader'))
const libraryKey = ['library']
type Detail = components['schemas']['LibraryDetailView']
type Summary = components['schemas']['LibrarySummary']
type Preferences = components['schemas']['ReaderPreferences']

export function AddReadLater({ close }: { close: () => void }) {
  const feedback = useActionFeedback()
  const dialog = useRef<HTMLDialogElement>(null)
  const client = useQueryClient()
  const [url, setUrl] = useState('')
  const [file, setFile] = useState<File>()
  const add = useMutation({
    mutationFn: async (input: { url: string } | File) => {
      if (input instanceof File) {
        if (input.size > 64 * 1024 * 1024) throw new Error('Documents can be up to 64 MiB.')
        const result = await fetch('/api/library/upload', {
          method: 'POST', headers: { 'X-Reader-Filename': encodeURIComponent(input.name) }, body: input,
        })
        if (!result.ok) throw requestError(await result.json().catch(() => undefined), 'Could not upload the document.')
        feedback.addedToLibrary(await result.json(), result)
      } else {
        const result = await api.POST('/api/library/url', { body: input })
        if (!result.data) throw requestError(result.error, 'Could not save the URL.')
        feedback.addedToLibrary(result.data, result.response)
      }
    },
    onSuccess: () => {
      for (const key of ['library', 'article-saves', 'bookmarks']) void client.invalidateQueries({ queryKey: [key] })
      close()
    },
  })
  useEffect(() => {
    const element = dialog.current
    const previous = document.activeElement
    element?.showModal()
    return () => { element?.close(); if (previous instanceof HTMLElement) previous.focus() }
  }, [])
  function submit(event: FormEvent) {
    event.preventDefault()
    add.mutate({ url })
  }
  return <dialog ref={dialog} aria-labelledby="add-library-title" className="library-add-dialog"
    onCancel={event => { event.preventDefault(); if (!add.isPending) close() }}>
    <header className="dialog-title">
      <h2 id="add-library-title">Add to Read Later</h2>
      <button type="button" className="icon-button close-control" aria-label="Close" disabled={add.isPending} onClick={close}><X size={20} /></button>
    </header>
    <form onSubmit={submit}>
      <label>Website or document URL<input type="url" required value={url} onChange={event => setUrl(event.target.value)} /></label>
      <button className="primary" disabled={add.isPending} type="submit">Save URL</button>
    </form>
    <form onSubmit={event => { event.preventDefault(); if (file) add.mutate(file) }}>
      <label>Upload a PDF or EPUB<input type="file" required accept=".pdf,.epub,application/pdf,application/epub+zip"
        onChange={event => setFile(event.target.files?.[0])} /></label>
      <button className="secondary" disabled={add.isPending || !file} type="submit">Upload</button>
    </form>
    {add.isPending && <p role="status">Saving…</p>}
    {add.error && <p className="error" role="alert">{add.error.message}</p>}
  </dialog>
}

function useRecordLibraryView() {
  const client = useQueryClient()
  return useMutation({
    scope: { id: 'library-views' },
    onMutate: (id: string) => { void rememberLibraryView(id).catch(() => undefined) },
    mutationFn: async (item_id: string) => {
      const result = await api.PUT('/api/library/{item_id}/viewed', {
        params: { path: { item_id } }, keepalive: true,
      })
      if (!result.response.ok) throw requestError(result.error, 'Could not update recently viewed items.')
    },
    onSuccess: () => { void client.invalidateQueries({ queryKey: libraryKey }) },
  })
}

const collectionFilters = [
  { param: 'collection', value: 'websites', label: 'Web Pages', Icon: Globe },
  { param: 'collection', value: 'books', label: 'Books', Icon: BookOpen },
]

const previousAction = { unopened: 'reset', in_progress: 'start', removed: 'remove', completed: 'complete' } as const
function LibraryStateActions({ item, reader = false, showInfo }: { item: Summary, reader?: boolean, showInfo: () => void }) {
  const client = useQueryClient()
  const { update, confirm } = useLibraryState(item.id)
  const change = useMutation({
    scope: { id: 'library-views' },
    mutationFn: update,
    onSuccess: (_, action) => {
      const reverse = action === 'archive' ? 'restore' : action === 'restore' ? 'archive' : previousAction[item.reading_state]
      confirm(action, reverse)
      void client.invalidateQueries({ queryKey: libraryKey })
    },
  })
  const active = item.reading_state === 'in_progress'
  const completed = item.reading_state === 'completed'
  const progressLabel = active ? 'Remove from In Progress' : 'Add to In Progress'
  const archiveLabel = item.archived ? 'Restore from Archive' : 'Archive'
  const Progress = completed ? CircleCheck : active ? CircleDot : CircleDashed
  const ArchiveIcon = item.archived ? ArchiveRestore : Archive
  const actions = <>
    {!item.archived && <button type="button" className="icon-button library-progress" disabled={change.isPending}
      aria-label={progressLabel + ': ' + item.title} aria-pressed={active}
      title={completed ? 'Completed · Add to In Progress' : progressLabel} onClick={() => change.mutate(active ? 'remove' : 'start')}>
      <Progress size={17} aria-hidden="true" />
    </button>}
    {item.original_url && <LibraryBookmark item={item} />}
    <button type="button" className="icon-button library-archive" title={archiveLabel} aria-label={archiveLabel + ': ' + item.title}
      disabled={change.isPending} onClick={() => change.mutate(item.archived ? 'restore' : 'archive')}>
      <ArchiveIcon size={17} aria-hidden="true" />
    </button>
    <button className="icon-button item-info-button" type="button"
      aria-label={reader ? 'Saved item info' : `Saved item info ${item.title}`}
      title="Saved item info" onClick={showInfo}><Info size={17} aria-hidden="true" /></button>
    {change.error && <span role="alert" className="error">{change.error.message}</span>}
  </>
  if (!reader) return actions
  return <>
    <div className="library-state-actions" role="group" aria-label="Saved item actions">{actions}</div>
    {!item.archived && !completed && <button type="button" className="icon-button" title="Mark complete"
      aria-label="Mark complete" disabled={change.isPending} onClick={() => change.mutate('complete')}>
      <CheckCheck size={18} aria-hidden="true" />
    </button>}
  </>
}

export function ReadLater({ timeZone }: { timeZone: string }) {
  const [params] = useSearchParams()
  const folder = params.get('folder') ?? undefined
  const tags = selectedTagIds(params)
  const scope = folder ? null : params.get('list')
  const recent = scope === 'recent'
  const archived = scope === 'archive'
  const inProgress = scope === 'in-progress'
  const type = params.get('collection')
  const collection = type === 'books' || type === 'websites' ? type : undefined
  const { mutate: recordView } = useRecordLibraryView()
  const [editing, setEditing] = useState<Summary>()
  const organization = useOrganization('read-later')
  const currentFolder = organization.data?.folders.find(row => row.id === folder)
  const list = useQuery({
    queryKey: [...libraryKey, recent ? 'recent' : 'tree', folder, tags, collection, archived, inProgress],
    queryFn: async ({ signal }) => {
      let offline = false
      const items = await loadTreeItems(async (offset, limit) => {
        const result = await api.GET('/api/library', {
          params: { query: { offset, limit, recent, archived, in_progress: inProgress, collection, folder_id: folder, tag_id: tags.length ? tags : undefined, include_descendants: false } }, signal,
        }).catch(error => {
          if (signal.aborted) throw error
          offline = true
          return undefined
        })
        if (!result) return []
        if (!result.data) throw requestError(result.error, 'Could not load Read Later.')
        return result.data
      })
      if (offline) {
        const downloads = await offlineItems(recent)
        const matches = downloads.filter(item => (recent || !!item.archived === archived) &&
          (!item.archived || (!tags.length && !folder && !inProgress)) &&
          (!inProgress || item.reading_state === 'in_progress') && (!folder || item.folder_id === folder) &&
          (!collection || (collection === 'books' ? item.kind !== 'article' : item.kind === 'article')) &&
          tags.every(tag => item.tag_ids?.includes(tag)))
        if (folder) matches.sort((a, b) => (a.folder_position ?? -1) - (b.folder_position ?? -1)
          || Date.parse(b.created_at) - Date.parse(a.created_at) || b.id.localeCompare(a.id))
        return { items: matches, offline }
      }
      void rememberLibraryAssignments(items)
      return { items, offline }
    },
    refetchInterval: query => !query.state.data?.offline && query.state.data?.items.some(item => item.status === 'pending') ? 1800 : false,
    networkMode: 'always',
  })
  const overview = !folder && !recent && !archived && !inProgress
  const title = recent ? 'Recently viewed' : archived ? 'Archive' : inProgress ? 'In Progress'
    : currentFolder?.name ?? 'Read Later'
  const empty = recent ? 'No recently viewed items.' : archived ? 'No archived items.'
    : inProgress ? 'No items in progress.' : 'No saved items here.'
  const offline = list.data?.offline

  return <section className="read-later-list">
    <ItemTable key={folder ?? scope ?? 'all'} kind="read-later" title={title} timeZone={timeZone}
      organization={organization.data} folder={currentFolder} hideFolder={!!folder} overview={overview}
      items={list.data?.items ?? []} recent={recent} openOriginal={recordView} offline={offline}
      loaded={list.isSuccess} empty={offline ? 'No offline downloads here.' : empty}
      feedback={<>
        <ActiveOrganizationFilters kind="read-later" toggles={collectionFilters} />
        {list.isPending && <p role="status">Loading saved items…</p>}
        {list.error && <p className="error" role="alert">{list.error.message}</p>}
        {organization.error && <p className="error" role="alert">{organization.error.message}</p>}
        {offline && <p className="notice" role="status">Showing downloads on this device.</p>}
      </>}
      actions={item => !offline && <LibraryStateActions item={item} showInfo={() => setEditing(item)} />} />
    {editing && <ItemInfo kind="read-later" id={editing.id} close={() => setEditing(undefined)}
      saved={() => setEditing(undefined)} remove={async () => {
        const result = await api.DELETE('/api/library/{item_id}', { params: { path: { item_id: editing.id } } })
        if (!result.response.ok) throw requestError(result.error, 'Could not remove the saved item.')
        await removeOffline(editing.id)
      }} />}
  </section>
}

function SavedArticle({ item }: { item: Detail }) {
  const [error, setError] = useState('')
  const position = useLibraryPosition(item, setError)
  const locator = useRef(item.position?.location)
  const nearbyText = useRef('')
  const refreshedContent = useRef(item.content)
  const client = useQueryClient()
  const detailKey = [...libraryKey, item.id]
  const refresh = useMutation({
    mutationFn: async () => {
      const result = await api.POST('/api/library/{item_id}/refresh', { params: { path: { item_id: item.id } } })
      if (!result.response.ok) throw requestError(result.error, 'Could not refresh Reader content.')
    },
    onSuccess: () => {
      client.setQueryData<Detail>(detailKey, current => current && { ...current, refresh_status: 'pending' })
      void client.invalidateQueries({ queryKey: detailKey })
    },
  })
  const refreshing = refresh.isPending || item.refresh_status === 'pending'
  const markdown = useMemo(() => item.body_format === 'markdown' ? parseReaderMarkdown(item.body ?? '') : undefined,
    [item.body, item.body_format])
  const blocks = useMemo(() => markdown ? [] : paragraphs(item.body ?? ''), [item.body, markdown])
  const preferences = useReaderPreferences()
  const defaults = preferences.data ?? defaultReaderPreferences
  const [fontSize, setFontSize] = useState<number>()
  const [theme, setTheme] = useState<Preferences['theme']>()
  const appearance: Preferences = {
    theme: theme !== undefined ? theme : defaults.theme,
    font_size: fontSize ?? defaults.font_size,
  }
  const viewport = useRef<HTMLDivElement>(null)
  function rememberView(view: HTMLElement) {
    const location = { kind: 'article', ...capturePosition(view) } as const
    locator.current = location
    nearbyText.current = positionText(view, location)
    position(location)
  }
  useLayoutEffect(() => {
    const view = viewport.current
    const location = locator.current
    if (view && location?.kind === 'article') {
      restorePosition(view, {
        ...location, anchor: location.anchor ?? null, character_offset: location.character_offset ?? 0,
      }, nearbyText.current)
      if (refreshedContent.current !== item.content) rememberView(view)
    }
    refreshedContent.current = item.content
  }, [blocks, markdown, item.content, appearance.font_size])
  return <section className="saved-item saved-article-view" data-reader-theme={appearance.theme ?? undefined}>
    <SavedItemBar item={item} refresh={item.can_refresh && <button type="button" className="secondary"
      disabled={refreshing || item.status === 'pending'} onClick={() => {
        if (viewport.current && item.body) rememberView(viewport.current)
        refresh.mutate()
      }}>
      <RefreshCw size={16} aria-hidden="true" />{refreshing ? 'Refreshing…' : 'Refresh Reader Content'}
    </button>} formatting={item.body && <ReaderFormatting appearance={appearance}
      fontSize={appearance.font_size ?? 18} disabled={false} setTheme={setTheme} setSize={size => {
        if (viewport.current) locator.current = { kind: 'article', ...capturePosition(viewport.current) }
        setFontSize(size)
      }} />} />
    {(error || refresh.error || (!refreshing && item.refresh_status === 'failed')) && <p role="status" className="notice">
      {error || refresh.error?.message || 'Could not refresh Reader content. Try again or open the original site.'}
    </p>}
    <span className="visually-hidden" role="status">
      {refreshing ? 'Refreshing Reader content…' : refresh.isSuccess && item.refresh_status === 'succeeded'
        ? 'Reader content refreshed.' : ''}
    </span>
    <div className="saved-article reader-scroll"
      ref={viewport} tabIndex={0} aria-label="Article text" onScroll={() => {
        const view = viewport.current
        if (view && view.scrollHeight > view.clientHeight) rememberView(view)
      }}>
      <article>
        {item.source_title && <p className="feed-item-meta">{item.source_title}</p>}
        <h1>{item.original_url
          ? <a href={item.original_url} target="_blank" rel="noopener noreferrer">{item.title}</a> : item.title}</h1>
        {item.author && <p className="feed-item-meta">{item.author}</p>}
        {item.status === 'pending' && <p className="notice" role="status">Fetching a Reader copy…</p>}
        {item.status === 'unavailable' && <p>Reader text is unavailable. Open the original site to read this article.</p>}
        {(blocks.length > 0 || markdown?.content.length) ? <div className="article-body" style={{ fontSize: appearance.font_size }}>
          {item.content?.length ? <ReaderMarkup content={item.content} title={item.title} headingBase={2} />
            : markdown ? <ReaderMarkup content={markdown.content} headingBase={2} />
              : blocks.map(block => <p key={block.anchor} data-reader-anchor={block.anchor}>{block.text}</p>)}
        </div> : null}
      </article>
    </div>
  </section>
}

export function SavedItem() {
  const { id = '' } = useParams()
  const query = useQuery({
    queryKey: [...libraryKey, id],
    queryFn: async ({ signal }) => {
      const response = await requestLibrary(`/api/library/${id}`, signal)
      if (!response.ok) throw new Error('Could not open the saved item.')
      const item: Detail = await response.json()
      const detail = await syncOfflinePosition(item)
      if (detail.refresh_status === 'succeeded') await rememberRefreshedArticle(detail).catch(() => undefined)
      return detail
    },
    networkMode: 'always',
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    refetchInterval: result => result.state.data?.status === 'pending' || result.state.data?.refresh_status === 'pending' ? 1800 : false,
  })
  const item = query.data
  const { mutate: recordView } = useRecordLibraryView()
  const viewed = useRef<string | undefined>(undefined)
  useEffect(() => {
    if (item && viewed.current !== item.id) {
      viewed.current = item.id
      recordView(item.id)
    }
  }, [item, recordView])
  if (item?.kind === 'article') return <SavedArticle key={item.id} item={item} />
  return <section className="saved-item">
    <SavedItemBar item={item} />
    {query.isPending && <p role="status">Opening saved item…</p>}
    {query.error && <p className="error" role="alert">{query.error.message}</p>}
    {item && <Suspense fallback={<p role="status">Loading document reader…</p>}><BookReader item={item} /></Suspense>}
  </section>
}

function SavedItemBar({ item, formatting, refresh }: { item?: Detail, formatting?: ReactNode, refresh?: ReactNode }) {
  const { state } = useLocation()
  const search = typeof state?.listSearch === 'string' && state.listSearch.startsWith('?') ? state.listSearch : ''
  const id = item?.id
  const [infoId, setInfoId] = useState<string>()
  const closeInfo = () => setInfoId(undefined)
  const [offline, setOffline] = useState(false)
  useEffect(() => { if (id) void hasOffline(id).then(setOffline) }, [id])
  const download = useMutation({
    mutationFn: async (detail: Detail) => {
      if (offline) await removeOffline(detail.id)
      else await keepOffline(detail)
      return !offline
    },
    onSuccess: setOffline,
  })
  return <>
    <header className="saved-item-bar">
      <div className="saved-item-heading">
        <Link className="icon-button" to={{ pathname: '/read-later', search }} aria-label="Back to Read Later" title="Back to Read Later">
          <ArrowLeft size={19} aria-hidden="true" />
        </Link>
        {item && (item.kind === 'article'
          ? <strong title={item.title}>{item.title}</strong>
          : <h1 title={item.title}>{item.title}</h1>)}
        {formatting}
      </div>
      {item && <div className="saved-item-actions">
        <LibraryStateActions item={item} reader showInfo={() => setInfoId(item.id)} />
        {refresh}
        {item.original_url && <a className="secondary" href={item.original_url} rel="noopener noreferrer" target="_blank">
          <ArrowUpRight size={16} aria-hidden="true" />Original site
        </a>}
        {item.kind !== 'article' && <a className="secondary" href={`/api/library/${item.id}/file`} download>
          <Download size={16} aria-hidden="true" />Download original
        </a>}
        {(item.kind !== 'article' || item.body) && <button type="button" className={offline ? 'secondary danger' : 'secondary'}
          disabled={download.isPending} onClick={() => download.mutate(item)}>
          {offline ? <CloudOff size={16} aria-hidden="true" /> : <CloudDownload size={16} aria-hidden="true" />}
          {offline
            ? (download.isPending ? 'Removing…' : 'Remove offline copy')
            : (download.isPending ? 'Downloading…' : 'Keep offline')}
        </button>}
      </div>}
    </header>
    {infoId && infoId === id && <ItemInfo kind="read-later" id={infoId} close={closeInfo} saved={closeInfo} />}
    {download.error && <p className="error" role="alert">{download.error.message}</p>}
  </>
}
