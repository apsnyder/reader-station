import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import type { ReactNode } from 'react'
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'
import { ArrowDown, ArrowUp, ArrowUpRight, CalendarDays, Check, Ellipsis, Info, Pencil, RefreshCw, Rss } from 'lucide-react'
import { api, requestError } from './client'
import { Reader } from './reader'
import { FilterMenu } from './filter-menu'
import { useFeedReadStatus, useRecordFeedView } from './feed-read-status'
import { ArticleSaveActions } from './save-actions'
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

function FeedInfo({ feed, edit, formatDate }: { feed: Feed, edit: () => void, formatDate: FeedDisplay['formatDate'] }) {
  const client = useQueryClient()
  const [notice, setNotice] = useState('')
  const refresh = useMutation({
    mutationFn: async () => {
      const result = await api.POST('/api/subscriptions/{subscription_id}/refresh', {
        params: { path: { subscription_id: feed.id } },
      })
      if (!result.response.ok) throw requestError(result.error, 'Could not request a feed refresh.')
    },
    onSuccess: () => {
      setNotice('Refresh queued.')
      void client.invalidateQueries({ queryKey: subscriptionsKey })
    },
  })
  return <section className="feed-source-status" aria-label="Subscription status">
    <div>
      <strong>{feed.title}</strong>
      {feed.kind === 'virtual' ? <p>Agent-published feed</p> : <p>{feed.error ? (feed.last_success_at ? 'Last check failed. Reader Station will retry.' : 'Waiting to retry the first check.')
        : feed.last_success_at ? `${feed.kind === 'atom' ? 'Atom' : 'RSS'} · Checked ${formatDate(feed.last_success_at)}`
          : 'Waiting for the first check…'}</p>}
      {feed.error && <p className="error">{feed.error}</p>}
      <OrganizationLabels kind="feeds" item={feed} />
    </div>
    <div className="feed-actions">
      <button className="secondary" type="button" onClick={event => {
        const menu = event.currentTarget.closest('details')
        if (menu) menu.open = false
        edit()
      }}><Pencil size={16} aria-hidden="true" />Edit Feed</button>
      {feed.kind !== 'virtual' && <button className="secondary" type="button" disabled={refresh.isPending} onClick={() => refresh.mutate()}>
        <RefreshCw size={16} />Refresh
      </button>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {refresh.error && <p className="error" role="alert">{refresh.error.message}</p>}
  </section>
}

function FeedEntry({ item, site, open, display, selected, openedOriginal }: {
  item: FeedItem, site?: string | null, open: (id: string, view: ArticleView, placement: string) => void,
  display: FeedDisplay, selected: boolean, openedOriginal: (item: FeedItem) => void,
}) {
  const [optionsOpen, setOptionsOpen] = useState(false)
  const timestamp = item.published_at ?? item.received_at
  const preview = <>
    {display.showImages && <ListImage thumbnail={item.thumbnail_url} site={site}><Rss size={29} /></ListImage>}
    <span className="feed-item-text">
      <span className="feed-item-meta">
        {!item.read && <span className="unread-dot" aria-label="Unread" role="img" />}
        {item.ai_generated && <span className="ai-attribution">AI generated · </span>}
        {item.source_title} · <time dateTime={timestamp}>{display.formatDate(timestamp)}</time>
      </span>
      <strong>{item.title}</strong>
      {display.previewLines > 0 && item.summary && <span className="feed-excerpt"
        style={{ WebkitLineClamp: display.previewLines }}>{item.summary}</span>}
    </span>
  </>

  const rowClass = display.showImages ? 'article-open has-image' : 'article-open'
  const original = item.original_url
  const alternatives = !!original && !item.ai_generated
  const originalLink = {
    href: original ?? undefined,
    target: '_blank',
    rel: 'noopener noreferrer',
    onClick: () => openedOriginal(item),
    onAuxClick: (event: React.MouseEvent) => { if (event.button === 1) openedOriginal(item) },
  }
  return <li className="feed-row has-opening-options">
    {item.opens_original && original
      ? <a className={`${rowClass} article-original`} {...originalLink}>
        {preview}<ArrowUpRight className="feed-external-icon" aria-label="Opens in a new tab" size={17} />
      </a>
      : <button type="button" className={rowClass} aria-current={selected || undefined}
        onClick={() => open(item.id, alternatives && item.opening_mode !== 'original' ? item.opening_mode : 'rss', item.subscription_id)}>{preview}</button>}
    <details className="article-opening-options" name="article-opening" onToggle={event => setOptionsOpen(event.currentTarget.open)} onKeyDown={event => {
      if (event.key === 'Escape' && event.currentTarget.open) {
        event.currentTarget.open = false
        event.currentTarget.querySelector('summary')?.focus()
      }
    }}>
      <summary className="nav-icon-button" title="Article options" aria-label={`Opening options for ${item.title}`}>
        <Ellipsis size={18} aria-hidden="true" />
      </summary>
      <div className="article-opening-menu">
        {optionsOpen && <ArticleSaveActions item={item} />}
        {alternatives && openingOptions.map(({mode, label}) => mode === 'original'
          ? <a key={mode} {...originalLink}>{label}<ArrowUpRight size={14} /></a>
          : <button key={mode} type="button" onClick={event => {
            event.currentTarget.closest('details')!.open = false
            open(item.id, mode, item.subscription_id)
          }}>{label}</button>)}
      </div>
    </details>
  </li>
}

function subscribeToDay(callback: () => void) {
  // Check at the next minute boundary and when returning to a sleeping tab.
  let timer: number
  function schedule() {
    timer = window.setTimeout(() => {
      callback()
      schedule()
    }, 60_000 - Date.now() % 60_000)
  }
  schedule()
  document.addEventListener('visibilitychange', callback)
  return () => {
    window.clearTimeout(timer)
    document.removeEventListener('visibilitychange', callback)
  }
}

function usePublicationDay(today: boolean, timeZone: string) {
  const formatter = useMemo(() => today ? new Intl.DateTimeFormat('en-US', {
    timeZone: timeZone === 'auto' ? undefined : timeZone, year: 'numeric', month: '2-digit', day: '2-digit',
  }) : undefined, [today, timeZone])
  const date = useSyncExternalStore(today ? subscribeToDay : () => () => {}, () => {
    if (!formatter) return
    const parts = Object.fromEntries(formatter.formatToParts().map(part => [part.type, part.value]))
    return `${parts.year}-${parts.month}-${parts.day}`
  })
  if (formatter) return { published_on: date, time_zone: formatter.resolvedOptions().timeZone }
}

function Timeline({ source, folder, tags, day, unread, recent, sort, generation, open, showNew, display, sites, selected }: {
  source?: string, folder?: string, tags: string[], unread: boolean, sort: TimelineSort, generation: number,
  day: ReturnType<typeof usePublicationDay>, recent: boolean,
  open: (id: string, view: ArticleView, placement: string) => void, showNew: () => void, display: FeedDisplay, sites: Map<string, string | null>, selected: string | null,
}) {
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

  const stableSnapshot = useRef<string | undefined>(undefined)
  const filters = {
    subscription_id: source, folder_id: folder, tag_id: tags.length ? tags : undefined, unread, ...day,
  }
  const timeline = useInfiniteQuery({
    queryKey: ['feed-page', { ...filters, recent }, sort, generation],
    initialPageParam: undefined as { cursor: string, snapshot: string } | undefined,
    queryFn: async ({ pageParam }) => {
      const result = await api.GET('/api/feed-items', { params: { query: {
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
    enabled: !recent && !!snapshot,
    queryFn: async () => {
      const result = await api.GET('/api/feed-items/new-count', { params: { query: { ...filters, after: snapshot! } } })
      if (!result.data) throw requestError(result.error, 'Could not check for new articles.')
      return result.data.count
    },
    // Keep reconciling if an intermediary drops the event stream.
    refetchInterval: 15_000,
  })
  const items = timeline.data?.pages.flatMap(page => page.items) ?? []
  useEffect(() => {
    if (timeline.isSuccess && items.length === 0 && incoming.data) showNew()
  }, [timeline.isSuccess, items.length, incoming.data, showNew])

  return <>
    {!!incoming.data && items.length > 0 && <div className="feed-update-slot">
      <button className="secondary new-feed-items" onClick={() => {
        window.scrollTo(0, 0)
        showNew()
      }}>
        <ArrowDown size={16} />{incoming.data === 1 ? 'Show 1 new article' : `Show ${incoming.data} new articles`}
      </button>
    </div>}
    {timeline.isPending && <p role="status">Loading articles…</p>}
    {timeline.isError && <p className="error" role="alert">{timeline.error.message}</p>}
    {mark.error && <p className="error" role="alert">{mark.error.message}</p>}
    {timeline.isSuccess && !items.length && <div className="empty">
      <span className="empty-icon"><Rss size={29} strokeWidth={1.6} /></span>
      <h2>{unread ? 'No unread articles' : folder || tags.length ? 'No matching articles' : day ? 'No articles published today' : recent ? 'No recently viewed articles' : 'No articles yet'}</h2>
    </div>}
    {!!items.length && <ul className="feed-list">
      {items.map(item => <FeedEntry key={item.id} item={item} open={open} display={display} site={sites.get(item.subscription_id)}
        selected={selected === item.id} openedOriginal={article => {
          recordView(article.id)
          if (display.markAsRead === 'open' && !article.read) mark.mutate({ id: article.id, read: true })
        }} />)}
    </ul>}
    {timeline.hasNextPage && <div className="pagination">
      <button className="secondary" type="button" disabled={timeline.isFetchingNextPage}
        onClick={() => void timeline.fetchNextPage()}>{sort === 'newest' ? 'Load older articles' : 'Load newer articles'}</button>
    </div>}
  </>
}

const articleToggles = [
  { param: 'unread', label: 'Unread Only', Icon: Check },
  { param: 'today', label: 'Today', Icon: CalendarDays },
] as const

function FilterSort({ sort, unread, today, tags }: {
  tags: components['schemas']['TagView'][],
  sort: TimelineSort, unread: boolean, today: boolean,
}) {
  const [params, setParams] = useSearchParams()
  const enabled = { unread, today }
  const title = ['Filter and sort', ...articleToggles.filter(t => enabled[t.param]).map(t => t.label)].join(' · ')

  function updateFilter(key: 'unread' | 'today' | 'sort', value?: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next)
  }

  return <FilterMenu tags={tags} title={title} active={unread || today || sort === 'oldest'}>
    {articleToggles.map(({ param, label, Icon }) =>
      <button key={param} type="button" className={`filter-toggle ${enabled[param] ? 'primary' : 'secondary'}`}
        aria-pressed={enabled[param]} onClick={() => updateFilter(param, enabled[param] ? undefined : '1')}>
        {(param === 'today' || enabled[param]) && <Icon size={16} aria-hidden="true" />}{label}
      </button>)}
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

function SubscriptionTree({ folder, tags }: { folder?: string, tags: string[] }) {
  const [params] = useSearchParams()
  const subscriptions = useSubscriptions()
  const organization = useOrganization('feeds')
  const currentFolder = organization.data?.folders.find(row => row.id === folder)
  const [editing, setEditing] = useState<Feed>()
  const articleParams = new URLSearchParams(params)
  articleParams.delete('articles')
  articleParams.delete('list')
  const viewSwitch = <Link className="secondary feed-view-switch" to={{ pathname: '/feeds', search: articleParams.toString() }}>View Articles</Link>

  const overview = !folder && !tags.length
  const feedback = <>
    {subscriptions.isPending && <p role="status">Loading subscriptions…</p>}
    {subscriptions.error && <p className="error" role="alert">{subscriptions.error.message}</p>}
  </>

  return <section className="subscription-tree" aria-label="Subscriptions">
    {!overview && <>
      <header className="list-toolbar">
        <OrganizationHeading kind="feeds" folder={currentFolder} title={currentFolder?.name ?? 'Tagged feeds'} />
        {viewSwitch}
      </header>
      <ActiveOrganizationFilters kind="feeds" />
    </>}
    <FolderTree kind="feeds" items={(subscriptions.data ?? []).filter(feed => tags.every(tag => feed.tag_ids?.includes(tag)))}
      overview={overview} viewSwitch={viewSwitch} feedback={feedback} parent={folder} loading={subscriptions.isPending || subscriptions.isError}
      searchableText={feed => feed.url ?? ''} empty="No subscriptions here." renderItem={feed => {
        const next = new URLSearchParams(params)
        for (const key of ['folder', 'tag', 'list', 'articles']) next.delete(key)
        next.set('source', feed.id)
        return <>
          <div className="folder-tree-item">
            <Link className="folder-tree-link" to={`/feeds?${next}`}>
              <SiteIcon site={feed.url}><Rss size={18} /></SiteIcon>
              <span><strong>{feed.title}</strong><small>{feed.url ?? 'Agent-published feed'}</small></span>
            </Link>
            <OrganizationLabels kind="feeds" item={feed} showFolder={false} />
          </div>
          <button className="icon-button tree-edit" type="button" aria-label={`Edit subscription ${feed.title}`} title="Edit subscription"
            onClick={() => setEditing(feed)}><Pencil size={16} aria-hidden="true" /></button>
        </>
      }} />
    {editing && <EditFeedDialog feed={editing} close={() => setEditing(undefined)} />}
  </section>
}

export function Feeds({ display, readerLayout }: { display: FeedDisplay, readerLayout: 'popup' | 'column' }) {
  const [params] = useSearchParams()
  const folder = params.get('folder') ?? undefined
  const tags = selectedTagIds(params)
  if (params.get('list') !== 'subscriptions' || params.has('source') || params.has('article')) {
    return <ArticleTimeline display={display} readerLayout={readerLayout} />
  }
  return <SubscriptionTree key={`${folder}:${tags}`} folder={folder} tags={tags} />
}

function ArticleTimeline({ display, readerLayout }: { display: FeedDisplay, readerLayout: 'popup' | 'column' }) {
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
  const day = usePublicationDay(params.get('today') === '1', display.timeZone)
  const sort = params.get('sort') === 'oldest' ? 'oldest' : 'newest'
  const wide = useSyncExternalStore(subscribeToReaderWidth, () => window.matchMedia(readerColumnQuery).matches)
  const column = readerLayout === 'column' && wide
  const [notice, setNotice] = useState('')
  const [generation, setGeneration] = useState(0)
  const [editing, setEditing] = useState<string>()
  const client = useQueryClient()
  const subscriptions = useSubscriptions()
  const feed = subscriptions.data?.find(item => item.id === source)
  const organization = useOrganization('feeds')
  const currentFolder = organization.data?.folders.find(row => row.id === folder)
  const subscriptionsParams = new URLSearchParams(params)
  for (const key of ['source', 'article', 'view', 'placement', 'list', 'articles']) subscriptionsParams.delete(key)
  if (feed?.folder_id) subscriptionsParams.set('folder', feed.folder_id)
  subscriptionsParams.set('list', 'subscriptions')
  const title = recent ? 'Recently viewed' : currentFolder?.name ?? feed?.title ?? (tags.length ? 'Tagged articles' : folder || source ? 'Articles' : 'All Feeds')
  const sites = new Map(subscriptions.data?.map(item => [item.id, item.url]))
  const showNew = useRef(() => setGeneration(value => value + 1)).current

  useEffect(() => {
    const events = new EventSource('/api/feed-events')
    function update() {
      void client.invalidateQueries({ queryKey: subscriptionsKey })
      void client.invalidateQueries({ queryKey: ['feed-new-count'] })
      void client.invalidateQueries({ queryKey: ['feed-page'] })
    }
    events.addEventListener('feeds', update)
    return () => events.close()
  }, [client])

  function open(id: string | null, articleView: ArticleView = 'rss', selectedPlacement = placement) {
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
    <section className="feed-timeline" aria-label="Articles">
      <div className="list-toolbar">
        {source && <Link className="secondary toolbar-folder-edit" to={`/feeds?${subscriptionsParams}`}
          aria-label="Back to subscriptions" title="Back to subscriptions"><ArrowUp size={17} aria-hidden="true" /></Link>}
        <OrganizationHeading kind="feeds" folder={currentFolder} title={title} showFolderEdit={false} />
        {!source && !recent && <Link className="secondary feed-view-switch"
          to={`/feeds?${subscriptionsParams}`}>View Subscriptions</Link>}
        <FilterSort sort={sort} unread={unread} today={!!day} tags={organization.data?.tags ?? []} />
        {feed && <details className="feed-source-control" key={feed.id}>
          <summary className="secondary" aria-label="Feed info" title="Feed info">
            <Info size={17} aria-hidden="true" />
          </summary>
          <FeedInfo feed={feed} formatDate={display.formatDate} edit={() => setEditing(feed.id)} />
        </details>}
      </div>
      <ActiveOrganizationFilters kind="feeds" toggles={articleToggles} />
      {notice && <p className="notice" role="status">{notice}</p>}
      {subscriptions.isPending && <p role="status">Loading subscriptions…</p>}
      {subscriptions.error && <p className="error" role="alert">{subscriptions.error.message}</p>}
      {subscriptions.isSuccess && !subscriptions.data.length && <div className="empty">
        <span className="empty-icon"><Rss size={29} strokeWidth={1.6} /></span>
        <h2>No feeds yet</h2>
        <p>Add an RSS or Atom feed, or a website that publishes one.</p>
      </div>}
      {!!subscriptions.data?.length && (source && !feed ? <p role="status">This subscription is unavailable.</p>
        : <Timeline key={`${recent}:${source}:${folder}:${tags}:${day?.published_on}:${day?.time_zone}:${unread}:${sort}:${generation}`}
          source={source} folder={folder} tags={tags} day={day} recent={recent}
          unread={unread} sort={sort} generation={generation} open={open} showNew={showNew} display={display} sites={sites} selected={selected} />)}
    </section>
    {feed && editing === feed.id && <EditFeedDialog feed={feed} close={() => setEditing(undefined)} removed={() => {
      setNotice('Subscription removed.')
      const next = new URLSearchParams(params)
      for (const key of ['source', 'article', 'view', 'placement']) next.delete(key)
      setParams(next)
      showNew()
    }} />}
    {selected && <Reader key={selected} id={selected} placement={placement} view={view} changeView={mode => open(selected, mode)}
      close={() => open(null)} column={column} display={display} />}
  </div>
}
