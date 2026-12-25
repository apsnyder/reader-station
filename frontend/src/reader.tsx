import { ArticleSaveActions } from './save-actions'
import { Fragment, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Check, Circle, Share2 } from 'lucide-react'
import { api, requestError } from './client'
import { DialogClose, showDialog } from './dialog-close'
import { articleImageUrl } from './list-image'
import { SubscriptionLink } from './subscription-link'
import { ReaderMarkup } from './reader-markup'
import { parseReaderMarkdown } from './reader-markdown'
import { ReaderFormatting } from './reader-formatting'
import { defaultReaderPreferences, useReaderPreferences, useSaveReaderPreferences } from './reader-preferences'
import { useFeedReadStatus, useRecordFeedView } from './feed-read-status'
import type { FeedDisplay } from './settings'
import { anchorBlocks, capturePosition, paragraphs, useReadingProgress } from './reading-progress'
import { readInBrowser } from './browser-session'
import { browserExtensionPath } from './browser-extension'
import type { BrowserArticle, BrowserBlock } from './browser-session'
import type { components } from './api-schema'

type FeedArticle = components['schemas']['FeedArticle']
type Feed = components['schemas']['SubscriptionView']
type ArticleImage = components['schemas']['ArticleImage']
type Preferences = components['schemas']['ReaderPreferences']
type ReaderView = 'rss' | 'reader' | 'browser'

export function Reader({ id, placement, view, changeView, close, column = false, display, sites }: {
  id: string, placement?: string, view: ReaderView, changeView: (view: ReaderView) => void, close: () => void, column?: boolean,
  display: FeedDisplay, sites: ReadonlyMap<string, Feed>,
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const readerColumn = useRef<HTMLElement>(null)
  const trigger = useRef<HTMLElement | null>(null)
  const article = useQuery({
    queryKey: ['feed-article', id, placement],
    queryFn: async () => {
      const result = await api.GET('/api/feed-items/{item_id}', { params: { path: { item_id: id }, query: { subscription_id: placement } } })
      if (!result.data) throw requestError(result.error, 'This article could not be loaded.')
      return result.data
    },
  })
  const usePublisher = view === 'reader' && !!article.data?.original_url && !article.data.ai_generated
  const useBrowser = view === 'browser' && !!article.data?.original_url && !article.data.ai_generated
  const browser = useQuery({
    queryKey: ['browser-article', id, article.data?.original_url],
    enabled: useBrowser,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
    queryFn: ({ signal }) => readInBrowser(article.data!.original_url!, signal),
  })
  const browserPending = useBrowser && browser.isFetching
  const [publisherTimedOut, setPublisherTimedOut] = useState(false)
  const publisher = useQuery({
    queryKey: ['publisher-article', id, article.data?.original_url],
    enabled: usePublisher && !publisherTimedOut,
    retry: false,
    queryFn: async ({ signal }) => {
      const result = await api.POST('/api/feed-items/{item_id}/publisher-view', {
        params: { path: { item_id: id } }, signal,
      })
      if (!result.data) throw requestError(result.error, 'Publisher text is unavailable.')
      return result.data
    },
    refetchInterval: query => query.state.data?.status === 'pending' ? 1_500 : false,
  })
  const publisherPending = usePublisher && !publisherTimedOut && (publisher.isPending || publisher.data?.status === 'pending')
  const publisherBody = usePublisher ? publisher.data?.body : undefined
  useEffect(() => {
    if (!publisherPending) return
    const timer = window.setTimeout(() => setPublisherTimedOut(true), 32_000)
    return () => window.clearTimeout(timer)
  }, [publisherPending])
  const preferences = useReaderPreferences()
  const appearance = preferences.data ?? defaultReaderPreferences
  const preferencesReady = preferences.isFetchedAfterMount || preferences.isError
  const ready = !!article.data && preferencesReady && !publisherPending && !browserPending
  const { mutate: recordView } = useRecordFeedView()
  const viewed = useRef(false)
  useEffect(() => {
    if (ready && !viewed.current) {
      viewed.current = true
      recordView(id)
    }
  }, [ready, id, recordView])
  const mark = useFeedReadStatus()
  const readHandled = useRef(false)
  const [markAsRead] = useState(display.markAsRead)

  function updateRead(read: boolean) {
    readHandled.current = true
    mark.mutate({ id, read })
  }

  function autoMark(trigger: 'open' | 'scroll') {
    if (markAsRead === trigger && !readHandled.current && article.data && !article.data.read) updateRead(true)
  }

  const markOnOpen = useEffectEvent(() => autoMark('open'))
  useEffect(() => {
    if (ready) markOnOpen()
  }, [ready])

  useEffect(() => {
    const element = dialog.current
    if (!trigger.current && document.activeElement instanceof HTMLElement) trigger.current = document.activeElement
    if (column) readerColumn.current?.focus({ preventScroll: true })
    else showDialog(element)
    return () => element?.close()
  }, [column])

  function dismiss() {
    dialog.current?.close()
    trigger.current?.focus({ preventScroll: true })
    close()
  }

  const content = <>
    {!!article.data?.original_url && !article.data.ai_generated &&
      <select className="reader-mode-picker" aria-label="Article content" title="Article content" value={view}
        onChange={event => {
          const mode = event.target.value
          if (mode !== 'rss' && mode !== 'reader' && mode !== 'browser') return
          setPublisherTimedOut(false)
          changeView(mode)
        }}>
        <option value="rss">RSS content</option>
        <option value="reader">Open web content</option>
        <option value="browser">Use my browser session</option>
      </select>}
    <DialogClose className="reader-close" label="Close Reader" close={dismiss} />
    {(article.isPending || !preferencesReady || publisherPending || browserPending) && <p className="reader-message" role="status">
      {browserPending ? 'Loading with your browser session…' : publisherPending ? 'Loading publisher text…' : 'Loading article…'}
    </p>}
    {article.error && <p className="reader-message error" role="alert">{article.error.message}</p>}
    {article.data && ready && <ReaderContent key={view}
      article={article.data} site={sites.get(article.data.subscription_id)} appearance={appearance} formatDate={display.formatDate}
      updateRead={updateRead} marking={mark.isPending} markError={mark.error?.message}
      onReaderScroll={() => autoMark('scroll')}
      publisherBody={publisherBody} publisherContent={usePublisher ? publisher.data?.content : undefined}
      publisherUnavailable={usePublisher && !publisherBody}
      browserArticle={useBrowser ? browser.data ?? { status: 'unavailable' } : undefined}
      retryBrowser={() => void browser.refetch()}
      preferencesError={preferences.error?.message} />}
  </>
  if (column) return <aside ref={readerColumn} tabIndex={-1} className="feed-reader reader-column" data-reader-theme={appearance.theme ?? undefined}
    aria-label="Reader" onKeyDown={event => { if (event.key === 'Escape') dismiss() }}>
    {content}
  </aside>

  return <dialog className="feed-reader" ref={dialog} data-reader-theme={appearance.theme ?? undefined}
    aria-label="Reader" onCancel={event => { event.preventDefault(); dismiss() }}>
    {content}
  </dialog>
}

function ReaderContent({ article: item, site, appearance, preferencesError, publisherBody, publisherContent, publisherUnavailable,
  browserArticle, retryBrowser, formatDate, updateRead, marking, markError, onReaderScroll }: {
  article: FeedArticle, site?: Feed, appearance: Preferences, preferencesError?: string,
  publisherBody?: string | null, publisherContent?: components['schemas']['PublisherView']['content'], publisherUnavailable: boolean,
  browserArticle?: BrowserArticle, retryBrowser: () => void,
  formatDate: FeedDisplay['formatDate'], updateRead: (read: boolean) => void, marking: boolean,
  markError?: string, onReaderScroll: () => void,
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const reflowPosition = useRef<ReturnType<typeof capturePosition> | null>(null)
  const body = publisherBody || item.body
  const markup = browserArticle?.content?.length ? browserArticle.content : publisherContent
  const browserBlocks = browserArticle?.blocks?.length ? browserArticle.blocks : undefined
  const isFeedBody = !publisherBody && !browserBlocks && !markup?.length
  const useMarkdown = isFeedBody && item.body_format === 'markdown'
  const markdown = useMemo(() => useMarkdown ? parseReaderMarkdown(body) : undefined, [useMarkdown, body])
  const blocks = useMemo(() => browserBlocks
    ? anchorBlocks(browserBlocks) : useMarkdown ? [] : paragraphs(body).map(block => ({ ...block, kind: 'paragraph' as const })),
  [browserBlocks, body, useMarkdown])
  const images = isFeedBody && item.images?.length ? item.images
    : item.thumbnail_url ? [{ url: item.thumbnail_url, alt: '', after_paragraph: 0 }] : []
  const imagesByBlock = new Map<number, ArticleImage[]>()
  for (const image of images) {
    const after = image.after_paragraph ?? 0
    const position = markdown ? markdown.imagePosition(after) : Math.min(after, blocks.length)
    const inlineImages = imagesByBlock.get(position) ?? []
    inlineImages.push(image)
    imagesByBlock.set(position, inlineImages)
  }
  const renderImages = (position: number) => imagesByBlock.get(position)?.map(image => <ReaderImage key={image.url} image={image} />)
  const { restore, problem, positionLoaded } = useReadingProgress(item.id, viewport, onReaderScroll)
  const fontSize = appearance.font_size ?? 18

  const settings = useSaveReaderPreferences()

  useLayoutEffect(() => {
    if (reflowPosition.current) {
      const position = reflowPosition.current
      reflowPosition.current = null
      restore(position)
    }
  }, [fontSize, restore])

  function changeSize(size: number) {
    if (viewport.current) reflowPosition.current = capturePosition(viewport.current)
    settings.mutate({ font_size: size }, { onError: () => { reflowPosition.current = null } })
  }

  const [shareNotice, setShareNotice] = useState('')
  const [shareFailed, setShareFailed] = useState(false)

  async function share() {
    setShareNotice('')
    setShareFailed(false)
    const url = item.original_url || window.location.href
    try {
      if (navigator.share) {
        await navigator.share({ title: item.title, url })
      } else {
        await navigator.clipboard.writeText(url)
        setShareNotice('Link copied.')
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return
      setShareNotice('Could not share the link.')
      setShareFailed(true)
    }
  }

  const readLabel = item.read ? 'Mark unread' : 'Mark read'
  const timestamp = item.published_at ?? item.received_at
  const lastWord = item.title.lastIndexOf(' ') + 1

  return <>
    <header className="reader-toolbar" aria-label="Article actions">
      <button className="icon-button" title={readLabel} aria-label={readLabel} type="button"
        data-active={item.read} disabled={marking} onClick={() => updateRead(!item.read)}>
        {item.read ? <Check size={19} aria-hidden="true" /> : <Circle size={17} aria-hidden="true" />}
      </button>
      <button className="icon-button" type="button" title="Share article" aria-label="Share article" onClick={() => void share()}>
        <Share2 size={18} aria-hidden="true" />
      </button>
      <ArticleSaveActions item={item} toolbar />
      <ReaderFormatting appearance={appearance} fontSize={fontSize} disabled={settings.isPending}
        setSize={changeSize} setTheme={theme => settings.mutate({ theme })} />
    </header>
    {markError && <p className="reader-status error" role="alert">{markError}</p>}
    {shareNotice && <p className={shareFailed ? 'reader-status error' : 'reader-status notice'} role={shareFailed ? 'alert' : 'status'}>{shareNotice}</p>}
    {(settings.error || preferencesError || problem) && <p className="error reader-status" role="alert">
      {settings.error?.message ?? preferencesError ?? problem}
    </p>}
    <div className="reader-scroll" ref={viewport} tabIndex={0} aria-label="Article text" role="region"
      aria-busy={!positionLoaded}>
      <article>
        <p className="feed-item-meta">
          {item.ai_generated && <span className="ai-attribution">AI generated · </span>}
          <SubscriptionLink item={item} site={site} /> · <time dateTime={timestamp}>{formatDate(timestamp)}</time>
          {item.author && ` · ${item.author}`}
        </p>
        <h2 className="article-title">{item.original_url
          ? <a href={item.original_url} target="_blank" rel="noopener noreferrer">{item.title.slice(0, lastWord)}
            <span className="article-link-end">{item.title.slice(lastWord)} <ArrowUpRight size={19} aria-hidden="true" /></span>
          </a>
          : item.title}</h2>
        {publisherUnavailable && <p className="feed-item-meta" role="status">
          {body ? 'Publisher text is unavailable. Showing the RSS article.' : 'Publisher text is unavailable.'}
        </p>}
        {browserArticle && !browserBlocks && !markup?.length && <BrowserSessionNotice
          status={browserArticle.status} url={item.original_url ?? ''} retry={retryBrowser} />}
        <div className="article-body" style={{ fontSize: `${fontSize}px` }}>
          {markdown ? <ReaderMarkup content={markdown.content} headingBase={3} afterBlock={renderImages} /> : <>
            {renderImages(0)}
            {markup?.length ? <ReaderMarkup content={markup} title={item.title} headingBase={3} />
              : blocks.map((block, index) => <Fragment key={block.anchor}>
                <ArticleBlock block={block} />
                {renderImages(index + 1)}
              </Fragment>)}
          </>}
          {!blocks.length && !markup?.length && !markdown?.content.length && (item.original_url ? <a href={item.original_url} target="_blank" rel="noopener noreferrer">
              Read this article at the publisher <ArrowUpRight size={17} />
            </a> : !images.length && <p>This feed did not provide article text.</p>)}
        </div>
        {!!item.source_references?.length && <section className="reader-sources" aria-labelledby="reader-sources-heading">
          <h3 id="reader-sources-heading">Sources</h3>
          <ol>
            {item.source_references.map((source, index) => <li key={index}>
              <a href={source.url} target="_blank" rel="noopener noreferrer">{source.title || source.url}</a>
            </li>)}
          </ol>
        </section>}
      </article>
    </div>
  </>
}

function BrowserSessionNotice({ status, url, retry }: { status: BrowserArticle['status'], url: string, retry: () => void }) {
  const messages: Record<BrowserArticle['status'], string> = {
    ready: 'The browser did not find readable article text.',
    missing: 'Use the Safari extension downloaded from this Reader Station address. Enable it for this site in your signed-in Safari profile, then reload.',
    permission: 'Open the publisher and grant Reader Station access from the Safari toolbar or Safari Settings → Websites.',
    signin: 'Open the publisher and sign in to continue.',
    busy: 'Safari is finishing another article. Try again in a moment.',
    unavailable: 'Safari could not load readable article text.',
  }
  return <div className="browser-session-notice">
    <p role="status">{messages[status]}</p>
    <div>
      {status === 'missing' && <Link to={browserExtensionPath}>Download Browser Extension</Link>}
      {url && <a href={url} target="_blank" rel="noopener noreferrer">Open publisher</a>}
      <button type="button" className="secondary" onClick={retry}>Try again</button>
    </div>
  </div>
}

function ArticleBlock({ block }: { block: BrowserBlock & { anchor: string } }) {
  const Tag = block.kind === 'heading' ? 'h3' : block.kind === 'quote' ? 'blockquote' : block.kind === 'code' ? 'pre' : 'p'
  return <Tag className={block.kind === 'list' ? 'reader-list-item' : undefined}
    data-reader-anchor={block.anchor}>{block.text}</Tag>
}

function ReaderImage({ image }: { image: ArticleImage }) {
  const [failed, setFailed] = useState(false)
  const src = articleImageUrl(image.url)
  if (!src || failed) return null
  return <img className="reader-inline-image" src={src} alt={image.alt ?? ''} loading="lazy" decoding="async"
    referrerPolicy="no-referrer" onError={() => setFailed(true)} />
}
