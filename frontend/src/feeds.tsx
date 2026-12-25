import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import type { ReactNode } from 'react'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, Navigate, useSearchParams } from 'react-router'
import { ArrowUp, ArrowUpRight, CalendarDays, Check, CheckCheck, Circle, Ellipsis, Info, ListTree, Newspaper, Rss } from 'lucide-react'
import { api, requestError } from './client'
import { useListDates } from './list-dates'
import { ColumnDivider } from './column-divider'
import { observeControls } from './toolbar'
import { ToolbarSearch } from './toolbar-search'
import { WorkspaceMenuButton } from './sidebar'
import { Reader } from './reader'
import { SubscriptionLink, subscriptionPath } from './subscription-link'
import { FilterMenu } from './filter-menu'
import { useFeedReadStatus, useMarkAllRead, useRecordFeedView, type MarkAllQuery } from './feed-read-status'
import { ArticleReadLater, ArticleSaveActions } from './save-actions'
import type { components } from './api-schema'
import { ListImage, SiteIcon } from './list-image'
import { FolderTree } from './folder-tree'
import type { FeedDisplay } from './settings'
import { ActiveOrganizationFilters, OrganizationHeading, OrganizationLabels, openingOptions, selectedTagIds, useOrganization } from './organization'
import { catalogChoices, EditFeedDialog, FeedChoices, subscriptionsKey, useAddSubscription, useCatalog, useDebouncedInput, useSubscriptions } from './feed-catalog'

type TimelineSort = 'newest' | 'oldest'
type FeedItem = components['schemas']['FeedItemView']
type Feed = components['schemas']['SubscriptionView']
type OpeningMode = Feed['opening_mode']
type ArticleView = Exclude<OpeningMode, 'original'>

function FeedDialog({ id, title, close, children }: {
  id: string, title: string, close: () => void, children: ReactNode,
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    element?.querySelector<HTMLInputElement>('input[type="text"]')?.focus()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} aria-labelledby={id}
    onCancel={event => {
      event.preventDefault()
      event.stopPropagation()
      close()
    }}>
    <header className="dialog-title">
      <h2 id={id}>{title}</h2>
    </header>
    {children}
  </dialog>
}

function discoveryUrl(value: string) {
  const input = value.trim()
  if (!input || /\s/.test(input)) return
  try {
    const url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(input) ? input : `https://${input}`)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
        (!url.hostname.includes('.') && !url.hostname.startsWith('['))) return
    url.hash = ''
    return url.href
  } catch {
    return undefined
  }
}

export function AddFeed({ close, select, removed, initialUrl = '' }: {
  close: () => void, select?: (feed: Feed, existing: boolean) => void,
  removed?: (id: string) => void, initialUrl?: string,
}) {
  const [input, setInput] = useState(initialUrl)
  const term = input.trim()
  const lookup = useDebouncedInput(term)
  const url = discoveryUrl(lookup)
  const current = !!lookup && lookup === term
  const catalog = useCatalog(lookup.slice(0, 200), 8, 0, current)
  const add = useAddSubscription(select)

  const discovery = useQuery<components['schemas']['DiscoveryView']>({
    queryKey: ['feed-discovery', url],
    enabled: !!url && current,
    retry: false,
    staleTime: 30_000,
    refetchInterval: query => query.state.data?.pending ? 900 : false,
    queryFn: async ({ signal }) => {
      if (!url) throw new Error('Enter a public website or feed URL.')
      const result = await api.POST('/api/subscriptions/discover', { body: { url }, signal })
      if (!result.data) throw requestError(result.error, 'Could not check this URL for feeds.')
      return result.data
    },
  })

  const result = current && url ? discovery.data : undefined
  const error = current && url ? discovery.error?.message ?? result?.error : undefined
  const pending = !!url && current && !error && (discovery.isPending || result?.pending)
  const suggestions = new Map(catalogChoices(current ? catalog.data?.feeds ?? [] : []).map(feed => [feed.url, feed]))
  for (const feed of result?.feeds ?? []) {
    const entry = suggestions.get(feed.url)
    suggestions.set(feed.url, { ...feed, ...entry, subscription_id: feed.subscription_id ?? entry?.subscription_id })
  }
  const found = [...suggestions.values()]
  const noFeeds = current && !pending && (url ? discovery.isError || !!result : catalog.isSuccess) && !found.length

  return <FeedDialog id="add-feed-title" title="Add feed" close={() => { if (!add.isPending) close() }}>
    <label>Feed or website URL, or keywords
      <input autoFocus type="text" value={input} maxLength={2048} placeholder="example.com or technology"
        autoCapitalize="none" autoCorrect="off" spellCheck={false} disabled={add.isPending}
        onChange={event => setInput(event.target.value)} />
    </label>
    {pending && <p className="feed-discovery-status" role="status">Looking for RSS and Atom feeds…</p>}
    {error && !found.length && <p className="error" role="alert">{error}</p>}
    {catalog.error && !found.length && <p className="error" role="alert">{catalog.error.message}</p>}
    {noFeeds && !error && <p className="feed-discovery-status" role="status">
      {url ? 'No RSS or Atom feeds were found at this URL.' : 'No feeds match these keywords.'}
    </p>}
    {!!found.length && <FeedChoices feeds={found} add={add} label="Discovered feeds" removed={removed} />}
    {add.error && <p className="error" role="alert">{add.error.message}</p>}
    <span className="visually-hidden" role="status">{add.isSuccess ? `${add.data.feed.title} is in your subscriptions.` : ''}</span>
    <footer className="add-feed-footer">
      <Link className="secondary explore-button" to="/feeds/explore" onClick={close}>Explore feeds</Link>
      {noFeeds && url && !(add.isSuccess && add.variables === url) &&
        <button type="button" className="secondary add-feed-fallback" disabled={add.isPending} onClick={() => add.mutate(url)}>Add URL anyway</button>}
      <button type="button" className="primary" onClick={close} disabled={add.isPending}>Done</button>
    </footer>
  </FeedDialog>
}

function FeedEntry({ item, site, open, display, selected, openedOriginal, libraryId, renderDate }: {
  item: FeedItem, site?: Feed, open: (id: string, view: ArticleView, placement: string) => void,
  display: FeedDisplay, selected: boolean, openedOriginal: (item: FeedItem) => void,
  libraryId?: string, renderDate: (timestamp: string) => ReactNode,
}) {
  const [optionsOpen, setOptionsOpen] = useState(false)
  const mark = useFeedReadStatus()
  const readLabel = item.read ? 'Mark as unread' : 'Mark as read'
  const timestamp = item.published_at ?? item.received_at
  const original = item.original_url
  const alternatives = !!original && !item.ai_generated
  const preview = <>
    <strong>{item.title}{item.opens_original && original &&
      <ArrowUpRight className="feed-external-icon" aria-label="Opens in a new tab" size={17} />}</strong>
    {display.previewLines > 0 && item.summary && <span className="feed-excerpt"
      style={{ WebkitLineClamp: display.previewLines }}>{item.summary}</span>}
  </>
  const originalLink = {
    href: original ?? undefined,
    target: '_blank',
    rel: 'noopener noreferrer',
    onClick: () => openedOriginal(item),
    onAuxClick: (event: React.MouseEvent) => { if (event.button === 1) openedOriginal(item) },
  }
  return <li className="feed-row" data-article-id={item.id} data-read={item.read}>
    {display.showImages && <ListImage thumbnail={item.thumbnail_url} />}
    <div className="feed-item-text">
      <div className="feed-item-meta">
        {!item.read && <span className="unread-dot" aria-label="Unread" role="img" />}
        <SubscriptionLink item={item} site={site} />
        {item.ai_generated && <span className="ai-attribution"> · AI generated</span>}
      </div>
      {item.opens_original && original
        ? <a className="article-open" {...originalLink}>{preview}</a>
        : <button type="button" className="article-open" aria-current={selected || undefined}
          onClick={() => open(item.id, alternatives && item.opening_mode !== 'original' ? item.opening_mode : 'rss', item.subscription_id)}>{preview}</button>}
      <div className="feed-item-footer">
        {renderDate(timestamp)}
        <div className="feed-row-actions" role="group" aria-label={`Actions for ${item.title}`}>
          <button className="icon-button" type="button" title={readLabel} aria-label={readLabel}
            disabled={mark.isPending} onClick={() => mark.mutate({ id: item.id, read: !item.read, manual: true })}>
            {item.read ? <Check size={18} aria-hidden="true" /> : <Circle size={16} aria-hidden="true" />}
          </button>
          <ArticleReadLater item={item} libraryId={libraryId} />
          <details className="article-opening-options" name="article-opening" onToggle={event => {
            const menu = event.currentTarget
            setOptionsOpen(menu.open)
            if (menu.open) menu.classList.toggle('open-above', menu.getBoundingClientRect().bottom + 215 > window.innerHeight)
          }} onKeyDown={event => {
            if (event.key === 'Escape' && event.currentTarget.open) {
              event.currentTarget.open = false
              event.currentTarget.querySelector('summary')?.focus()
            }
          }}>
            <summary className="nav-icon-button" title="Article options" aria-label={`Opening options for ${item.title}`}>
              <Ellipsis size={19} aria-hidden="true" />
            </summary>
            <div className="article-opening-menu">
              {optionsOpen && original && <ArticleSaveActions item={item} />}
              {alternatives ? openingOptions.map(({mode, label}) => mode === 'original'
                ? <a key={mode} {...originalLink}>{label}<ArrowUpRight size={14} /></a>
                : <button key={mode} type="button" onClick={event => {
                  event.currentTarget.closest('details')!.open = false
                  open(item.id, mode, item.subscription_id)
                }}>{label}</button>) : <button type="button" onClick={event => {
                  event.currentTarget.closest('details')!.open = false
                  open(item.id, 'rss', item.subscription_id)
                }}>Open in Reader</button>}
            </div>
          </details>
        </div>
      </div>
    </div>
  </li>
}

type TimelineOptions = {
  source?: string, folder?: string, tags: string[], unread: boolean, sort: TimelineSort, generation: number,
  search: string, day?: ReturnType<typeof useListDates>['filter'], recent: boolean,
}

function useFeedTimeline({ source, folder, tags, day, unread, recent, sort, generation, search }: TimelineOptions, enabled: boolean) {
  const view = { q: search || undefined, subscription_id: source, folder_id: folder, tag_id: tags.length ? tags : undefined, ...day }
  const filters = { ...view, unread }
  const queryKey = ['feed-page', { ...filters, recent }, sort, generation]
  // Keep the cutoff on read-status refetches, and start fresh when switching views.
  const scope = JSON.stringify(queryKey)
  const stableSnapshot = useMemo<{ current?: string }>(() => ({}), [scope])
  const timeline = useInfiniteQuery({
    enabled, queryKey,
    initialPageParam: undefined as { cursor: string, snapshot: string } | undefined,
    queryFn: async ({ pageParam, signal }) => {
      const result = await api.GET('/api/feed-items', { signal, params: { query: {
        ...filters, recent, sort, snapshot: pageParam?.snapshot ?? stableSnapshot.current, cursor: pageParam?.cursor,
      } } })
      if (!result.data) throw requestError(result.error, 'Articles could not be loaded.')
      if (!recent) stableSnapshot.current = result.data.snapshot
      return result.data
    },
    getNextPageParam: page => page.next_cursor ? { cursor: page.next_cursor, snapshot: page.snapshot } : undefined,
    refetchOnWindowFocus: recent,
  })
  const snapshot = timeline.data?.pages[0]?.snapshot
  const incoming = useQuery({
    queryKey: ['feed-new-count', filters, snapshot],
    enabled: enabled && !recent && !!snapshot,
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/feed-items/new-count', { signal, params: { query: { ...filters, after: snapshot! } } })
      if (!result.data) throw requestError(result.error, 'Could not check for new articles.')
      return result.data.count
    },
    // Keep reconciling if an intermediary drops the event stream.
    refetchInterval: 15_000,
  })
  const count = timeline.data?.pages[0]?.unread_count
  const markQuery = enabled && snapshot && count ? { ...view, recent, snapshot, confirmed_count: count } : undefined
  return { timeline, incoming, scope, markQuery }
}

function Timeline({ page, options, open, showNew, display, sites, selected, renderDate }: {
  renderDate: (timestamp: string) => ReactNode,
  page: ReturnType<typeof useFeedTimeline>, options: TimelineOptions,
  open: (id: string, view: ArticleView, placement: string) => void, showNew: () => void, display: FeedDisplay, sites: Map<string, Feed>, selected: string | null,
}) {
  const { timeline, incoming } = page
  const { folder, tags, unread, day, recent, search } = options
  const end = useRef<HTMLDivElement>(null)
  const { hasNextPage, isFetching, isFetchNextPageError, fetchNextPage } = timeline
  useEffect(() => {
    if (!end.current || !hasNextPage || isFetching || isFetchNextPageError) return
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) void fetchNextPage({ cancelRefetch: false })
    }, { rootMargin: '0px 0px 480px' })
    observer.observe(end.current)
    return () => observer.disconnect()
  }, [hasNextPage, isFetching, isFetchNextPageError, fetchNextPage])
  const mark = useFeedReadStatus()
  const { mutate: recordView } = useRecordFeedView()
  useEffect(() => {
    function closeOpeningMenu(event: PointerEvent) {
      const menu = document.querySelector<HTMLDetailsElement>('.article-opening-options[open]')
      if (menu && event.target instanceof Node && !menu.contains(event.target)) menu.open = false
    }
    document.addEventListener('pointerdown', closeOpeningMenu)
    return () => document.removeEventListener('pointerdown', closeOpeningMenu)
  }, [])

  const pages = timeline.data?.pages ?? []
  const hasItems = pages.some(page => page.items.length > 0)
  useEffect(() => {
    if (timeline.isSuccess && !hasItems && incoming.data) showNew()
  }, [timeline.isSuccess, hasItems, incoming.data, showNew])

  return <>
    {timeline.isPending && <p role="status">Loading articles…</p>}
    {timeline.isError && !isFetchNextPageError && <p className="error" role="alert">{timeline.error.message}</p>}
    {mark.error && <p className="error" role="alert">{mark.error.message}</p>}
    {timeline.isSuccess && !hasItems && <div className="empty">
      <span className="empty-icon"><Rss size={29} strokeWidth={1.6} /></span>
      <h2>{search ? 'No matching articles' : unread ? 'No unread articles' : folder || tags.length ? 'No matching articles' : day ? 'No articles published today' : recent ? 'No recently viewed articles' : 'No articles yet'}</h2>
    </div>}
    {hasItems && <ul className="feed-list">
      {pages.flatMap(page => page.items.map(item => <FeedEntry key={item.id} item={item} open={open}
        libraryId={page.library_ids[item.id]} renderDate={renderDate} display={display}
        site={sites.get(item.subscription_id)} selected={selected === item.id} openedOriginal={article => {
          recordView(article.id)
          if (display.markAsRead === 'open' && !article.read) mark.mutate({ id: article.id, read: true })
        }} />))}
    </ul>}
    {hasNextPage && <div ref={end} className="timeline-end" role="status">
      {timeline.isFetchingNextPage ? 'Loading more articles…' : isFetchNextPageError && <>
        Could not load more articles.
        <button className="secondary" type="button" onClick={() => void fetchNextPage()}>Retry</button>
      </>}
    </div>}
  </>
}

function UnreadToggle({ count, unread }: { count?: number, unread: boolean }) {
  const [params, setParams] = useSearchParams()
  return <button type="button" className={`unread-toggle ${unread ? 'primary' : 'secondary'}`}
    aria-pressed={unread} title={unread ? 'Show read and unread articles' : 'Show unread articles only'}
    onClick={() => {
      const next = new URLSearchParams(params)
      if (unread) next.delete('unread')
      else next.set('unread', '1')
      setParams(next)
    }}>{count ?? '…'} unread</button>
}

const readActions = [
  { label: 'Mark All as Read', age: undefined },
  { label: 'Mark All as Read older than today', age: 'today' },
  { label: 'Mark All as Read older than a week', age: 'week' },
  { label: 'Mark All as Read older than 30 days', age: '30-days' },
] as const

function MarkAllRead({ query, timeZone }: { query?: MarkAllQuery, timeZone: string }) {
  const mark = useMarkAllRead()
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const expanded = open && !!query && !mark.isPending

  useEffect(() => {
    if (!expanded) return
    function dismiss(event: PointerEvent) {
      if (event.target instanceof Node && !menu.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', dismiss)
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [expanded])

  function close() {
    setOpen(false)
    trigger.current?.focus()
  }

  function focusItem(index: number) {
    const items = menu.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')
    items?.[(index + items.length) % items.length].focus()
  }

  return <div className="mark-read-menu" ref={menu} onBlur={event => {
    if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false)
  }} onKeyDown={event => {
    if (event.key === 'Escape' && expanded) {
      event.preventDefault()
      close()
    }
  }}>
    <button type="button" className="secondary mark-all-read" disabled={!query || mark.isPending} ref={trigger}
      aria-label="Mark All as Read" title="Mark All as Read" aria-haspopup="menu" aria-expanded={expanded}
      onClick={() => setOpen(!open)} onKeyDown={event => {
        if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key)) {
          event.preventDefault()
          setOpen(true)
          requestAnimationFrame(() => focusItem(event.key === 'ArrowUp' ? -1 : 0))
        }
      }}>
      <CheckCheck size={18} aria-hidden="true" />
    </button>
    {expanded && <div className="mark-read-options" role="menu" aria-label="Mark articles as read">
      {readActions.map(({ label, age }, index) => <button key={label} type="button" role="menuitem"
        tabIndex={index === 0 ? 0 : -1} onKeyDown={event => {
          const next = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: -1 }[event.key]
          if (next !== undefined) {
            event.preventDefault()
            focusItem(next)
          }
        }}
        onClick={() => {
          close()
          const zone = timeZone === 'auto' ? Intl.DateTimeFormat().resolvedOptions().timeZone : timeZone
          mark.mutate({ ...query, older_than: age, time_zone: zone })
        }}>{label}</button>)}
    </div>}
  </div>
}

const articleToggles = [{ param: 'today', label: 'Today', Icon: CalendarDays }] as const

function FilterSort({ sort, today, tags }: {
  tags: components['schemas']['TagView'][],
  sort: TimelineSort, today: boolean,
}) {
  const [params, setParams] = useSearchParams()

  function updateFilter(key: 'today' | 'sort', value?: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next)
  }

  return <FilterMenu tags={tags} title={today ? 'Filter and sort · Today' : 'Filter and sort'} active={today || sort === 'oldest'}>
    <button type="button" className={`filter-toggle ${today ? 'primary' : 'secondary'}`}
      aria-pressed={today} onClick={() => updateFilter('today', today ? undefined : '1')}>
      <CalendarDays size={16} aria-hidden="true" />Today
    </button>
    <label>Sort by
      <select value={sort} onChange={event => updateFilter('sort', event.target.value === 'oldest' ? 'oldest' : undefined)}>
        <option value="newest">Newest first</option>
        <option value="oldest">Oldest first</option>
      </select>
    </label>
  </FilterMenu>
}

const readerColumnQuery = '(min-width: 1050px)'
function subscribeToReaderWidth(callback: () => void) {
  const media = window.matchMedia(readerColumnQuery)
  media.addEventListener('change', callback)
  return () => media.removeEventListener('change', callback)
}

function SubscriptionTree() {
  const [params] = useSearchParams()
  const tags = selectedTagIds(params)
  const subscriptions = useSubscriptions()
  const [editing, setEditing] = useState<Feed>()
  const articleParams = new URLSearchParams(params)
  articleParams.delete('articles')
  articleParams.delete('list')
  const viewSwitch = <Link className="secondary feed-view-switch" aria-label="View Articles" title="View Articles"
    to={{ pathname: '/feeds', search: articleParams.toString() }}>
    <Newspaper size={17} aria-hidden="true" /><span>View Articles</span>
  </Link>

  const feedback = <>
    {subscriptions.isPending && <p role="status">Loading subscriptions…</p>}
    {subscriptions.error && <p className="error" role="alert">{subscriptions.error.message}</p>}
  </>

  return <section className="subscription-tree" aria-label="Subscriptions">
    <FolderTree kind="feeds" items={(subscriptions.data ?? []).filter(feed => tags.every(tag => feed.tag_ids?.includes(tag)))}
      overview={!tags.length} viewSwitch={viewSwitch} feedback={feedback} loading={subscriptions.isPending || subscriptions.isError}
      searchableText={feed => feed.url ?? ''} empty="No subscriptions here." renderItem={feed => <>
        <div className="folder-tree-item">
          <Link className="folder-tree-link" to={subscriptionPath(feed.id, params)}>
            <SiteIcon site={feed.url} faviconUrl={feed.favicon_url} />
            <span><strong>{feed.title}</strong><small>{feed.url ?? 'Agent-published feed'}</small></span>
          </Link>
          <OrganizationLabels kind="feeds" item={feed} showFolder={false} />
        </div>
        <button className="icon-button tree-edit" type="button" aria-label={`Feed info for ${feed.title}`} title="Feed info" aria-haspopup="dialog"
          onClick={() => setEditing(feed)}><Info size={16} aria-hidden="true" /></button>
      </>} />
    {editing && <EditFeedDialog feed={editing} close={() => setEditing(undefined)} />}
  </section>
}

type FeedsProps = { display: FeedDisplay }

export function Feeds({ display }: FeedsProps) {
  const [params] = useSearchParams()
  if (params.get('list') === 'subscriptions') {
    if (!['folder', 'source', 'article'].some(key => params.has(key))) return <SubscriptionTree />
    const next = new URLSearchParams(params)
    next.delete('list')
    return <Navigate replace to={{ pathname: '/feeds', search: next.toString() }} />
  }
  const scope = params.get('source') ?? params.get('folder') ?? params.get('list')
  return <ArticleTimeline key={scope} display={display} />
}

function ArticleTimeline({ display }: FeedsProps) {
  const [params, setParams] = useSearchParams()
  const source = params.get('source') ?? undefined
  const folder = params.get('folder') ?? undefined
  const tags = selectedTagIds(params)
  const selected = params.get('article')
  const placement = params.get('placement') ?? source
  const requestedView = params.get('view')
  const view = requestedView === 'reader' || requestedView === 'browser' ? requestedView : 'rss'
  const unread = params.get('unread') === '1'
  const recent = params.get('list') === 'recent'
  const dates = useListDates()
  const day = params.get('today') === '1' ? dates.filter : undefined
  const sort = params.get('sort') === 'oldest' ? 'oldest' : 'newest'
  const wide = useSyncExternalStore(subscribeToReaderWidth, () => window.matchMedia(readerColumnQuery).matches)
  const column = display.readerLayout === 'column' && wide
  const [notice, setNotice] = useState('')
  const [generation, setGeneration] = useState(0)
  const [editing, setEditing] = useState<string>()
  const client = useQueryClient()
  const subscriptions = useSubscriptions()
  const feed = subscriptions.data?.find(item => item.id === source)
  const [input, setInput] = useState('')
  const search = input.trim()
  const debounced = useDebouncedInput(search)
  const ready = !search || search === debounced
  const options: TimelineOptions = { source, folder, tags, day, unread, recent, sort, generation, search }
  const page = useFeedTimeline(options, ready && !!subscriptions.data?.length && (!source || !!feed))
  const unreadCount = subscriptions.data?.length === 0 ? 0 : page.timeline.data?.pages[0]?.unread_count
  const organization = useOrganization('feeds')
  const currentFolder = organization.data?.folders.find(row => row.id === folder)
  const subscriptionsParams = new URLSearchParams(params)
  for (const key of ['source', 'article', 'view', 'placement', 'list', 'articles']) subscriptionsParams.delete(key)
  if (feed?.folder_id) subscriptionsParams.set('folder', feed.folder_id)
  else subscriptionsParams.set('list', 'subscriptions')
  const upLabel = feed?.folder_id ? 'Up to feed folder' : 'Back to subscriptions'
  const title = recent ? 'Recently viewed' : currentFolder?.name ?? feed?.title ?? (tags.length ? 'Tagged articles' : folder || source ? 'Articles' : 'All Feeds')
  const sites = new Map(subscriptions.data?.map(item => [item.id, item]))
  const showNew = useRef(() => setGeneration(value => value + 1)).current

  useEffect(() => {
    const events = new EventSource('/api/feed-events')
    function update() {
      void client.invalidateQueries({ queryKey: subscriptionsKey })
      void client.invalidateQueries({ queryKey: ['feed-info'] })
      void client.invalidateQueries({ queryKey: ['feed-new-count'] })
      void client.invalidateQueries({ queryKey: ['feed-page'] })
    }
    events.addEventListener('feeds', update)
    return () => events.close()
  }, [client])

  // Rewrapping earlier headlines should not move the chosen row off screen.
  const anchor = useRef<{ row: HTMLElement, top: number } | null>(null)
  useLayoutEffect(() => {
    const saved = anchor.current
    anchor.current = null
    if (saved?.row.isConnected) window.scrollBy(0, saved.row.getBoundingClientRect().top - saved.top)
  }, [selected])

  function open(id: string | null, articleView: ArticleView = 'rss', selectedPlacement = placement) {
    const anchorId = id ?? selected
    if (column && anchorId && (!id || !selected)) {
      const row = document.querySelector<HTMLElement>(`.feed-row[data-article-id="${CSS.escape(anchorId)}"]`)
      if (row) anchor.current = { row, top: row.getBoundingClientRect().top }
    }
    const next = new URLSearchParams(params)
    if (id) next.set('article', id)
    else next.delete('article')
    if (id && selectedPlacement && selectedPlacement !== source) next.set('placement', selectedPlacement)
    else next.delete('placement')
    if (id && articleView !== 'rss') next.set('view', articleView)
    else next.delete('view')
    setParams(next, { replace: !id || id === selected })
  }

  return <div className={selected && column ? 'feed-workspace with-reader' : 'feed-workspace'}>
    <section className="feed-timeline" id="feed-timeline" aria-label="Articles">
      <div className="feed-controls" ref={observeControls}>
        <div className="list-toolbar">
          <WorkspaceMenuButton />
          {source && <Link className="icon-button toolbar-up" to={`/feeds?${subscriptionsParams}`}
            aria-label={upLabel} title={upLabel}><ArrowUp size={17} aria-hidden="true" /></Link>}
          <OrganizationHeading kind="feeds" folder={currentFolder} title={title} showFolderEdit={false}>
            {feed && <button type="button" className="icon-button feed-source-control" aria-label="Feed info"
              title="Feed info" aria-haspopup="dialog" onClick={() => setEditing(feed.id)}>
              <Info size={17} aria-hidden="true" />
            </button>}
          </OrganizationHeading>
          <ToolbarSearch label="Search articles" value={input} onChange={setInput} maxLength={200} />
          <UnreadToggle unread={unread} count={unreadCount ?? undefined} />
          <MarkAllRead key={page.scope} query={page.markQuery} timeZone={display.timeZone} />
          {!source && !recent && !folder && <Link className="secondary feed-view-switch"
            to={`/feeds?${subscriptionsParams}`} aria-label="View Subscriptions" title="View Subscriptions">
            <ListTree size={17} aria-hidden="true" /><span>View Subscriptions</span>
          </Link>}
          <FilterSort sort={sort} today={!!day} tags={organization.data?.tags ?? []} />
        </div>
        <ActiveOrganizationFilters kind="feeds" toggles={articleToggles} />
        {selected && column && display.widthError && <p role="alert" className="error">{display.widthError.message}</p>}
        {!!page.incoming.data && !!page.timeline.data?.pages[0].items.length && <div className="feed-update-slot">
          <button className="secondary new-feed-items" onClick={() => {
            window.scrollTo(0, 0)
            showNew()
          }}>
            <ArrowUp size={16} aria-hidden="true" />{page.incoming.data === 1 ? 'Show 1 new article' : `Show ${page.incoming.data} new articles`}
          </button>
        </div>}
      </div>
      {notice && <p className="notice" role="status">{notice}</p>}
      {subscriptions.isPending && <p role="status">Loading subscriptions…</p>}
      {subscriptions.error && <p className="error" role="alert">{subscriptions.error.message}</p>}
      {subscriptions.isSuccess && !subscriptions.data.length && <div className="empty">
        <span className="empty-icon"><Rss size={29} strokeWidth={1.6} /></span>
        <h2>No feeds yet</h2>
        <p>Add an RSS or Atom feed, or a website that publishes one.</p>
      </div>}
      {!!subscriptions.data?.length && (source && !feed ? <p role="status">This subscription is unavailable.</p>
        : <Timeline key={page.scope} page={page} options={options} open={open} showNew={showNew}
          display={display} sites={sites} selected={selected} renderDate={dates.render} />)}
    </section>
    {feed && editing === feed.id && <EditFeedDialog feed={feed} close={() => setEditing(undefined)} removed={() => {
      setNotice('Subscription removed.')
      const next = new URLSearchParams(params)
      for (const key of ['source', 'article', 'view', 'placement']) next.delete(key)
      setParams(next)
      showNew()
    }} />}
    {selected && column && <ColumnDivider kind="reader" value={display.feedListPercent ?? 39}
      save={feed_list_percent => display.change({ feed_list_percent })} />}
    {selected && <Reader key={selected} id={selected} placement={placement} view={view} changeView={mode => open(selected, mode)}
      close={() => open(null)} column={column} display={display} sites={sites} />}
  </div>
}
