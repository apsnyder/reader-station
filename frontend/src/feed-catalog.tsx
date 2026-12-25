import { useContext, useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { Info, RefreshCw } from 'lucide-react'
import { api, requestError } from './client'
import type { components } from './api-schema'
import { DisplayDates } from './display-time-zones'
import { DateAdded, ItemURL } from './item-details'
import { SiteIcon } from './list-image'
import { OrganizeItem, OrganizationDialog } from './organization'

export const subscriptionsKey = ['subscriptions']
type Subscription = components['schemas']['SubscriptionView']
type CatalogFeed = components['schemas']['CatalogResult']
export type FeedChoice = components['schemas']['DiscoveredFeed'] & Partial<Pick<CatalogFeed, 'description' | 'keywords'>>

export function useSubscriptions(enabled = true) {
  return useQuery({
    enabled,
    queryKey: subscriptionsKey,
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/subscriptions', { signal })
      if (!result.data) throw requestError(result.error, 'Subscriptions could not be loaded.')
      return result.data
    },
  })
}

export function useDebouncedInput(input: string) {
  const [query, setQuery] = useState(input)
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(input), 300)
    return () => window.clearTimeout(timer)
  }, [input])
  return query
}

export function useCatalog(query: string, limit: number, offset = 0, enabled = true) {
  return useQuery({
    queryKey: ['feed-catalog', query, limit, offset],
    enabled,
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/feed-catalog', { params: { query: { q: query, limit, offset } }, signal })
      if (!result.data) throw requestError(result.error, 'The feed catalog could not be loaded.')
      return result.data
    },
  })
}

function invalidateFeedViews(client: QueryClient) {
  for (const key of [subscriptionsKey, ['feed-catalog'], ['feed-recommendations'], ['feed-discovery'], ['feed-page'], ['feed-new-count']]) {
    void client.invalidateQueries({ queryKey: key })
  }
}

export function useAddSubscription(saved?: (feed: Subscription, existing: boolean) => void) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (url: string) => {
      const result = await api.POST('/api/subscriptions', { body: { url } })
      if (!result.data) throw requestError(result.error, 'This subscription could not be saved.')
      return { feed: result.data, existing: result.response.status === 200 }
    },
    onSuccess: ({ feed, existing }) => {
      client.setQueryData<Subscription[]>(subscriptionsKey, feeds =>
        [...(feeds ?? []).filter(item => item.id !== feed.id), feed])
      invalidateFeedViews(client)
      saved?.(feed, existing)
    },
  })
}

export function UnsubscribeDialog({ id, title, close, removed }: {
  id: string, title: string, close: () => void, removed: () => void,
}) {
  const client = useQueryClient()
  const remove = useMutation({
    mutationFn: async () => {
      const result = await api.DELETE('/api/subscriptions/{subscription_id}', {
        params: { path: { subscription_id: id } },
      })
      if (!result.response.ok) throw requestError(result.error, 'Could not remove this subscription.')
    },
    onSuccess: () => {
      client.setQueryData<Subscription[]>(subscriptionsKey, feeds => {
        const url = feeds?.find(feed => feed.id === id)?.url
        return feeds?.filter(feed => feed.id !== id && (!url || feed.url !== url))
      })
      invalidateFeedViews(client)
      removed()
    },
  })
  return <OrganizationDialog heading="Unsubscribe from feed?" close={close} closeButton={false} busy={remove.isPending}>
    <p>Remove {title} from your subscriptions?</p>
    {remove.error && <p className="error" role="alert">{remove.error.message}</p>}
    <footer>
      <button className="secondary" type="button" autoFocus disabled={remove.isPending} onClick={close}>Cancel</button>
      <button className="secondary danger" type="button" disabled={remove.isPending} onClick={() => remove.mutate()}>Unsubscribe</button>
    </footer>
  </OrganizationDialog>
}

function articleAge(timestamp: string, now: number) {
  const minutes = Math.floor((now - Date.parse(timestamp)) / 60_000)
  if (minutes < 1) return 'Just now'
  const relative = new Intl.RelativeTimeFormat('en')
  if (minutes < 60) return relative.format(-minutes, 'minute')
  if (minutes < 1440) return relative.format(-Math.floor(minutes / 60), 'hour')
  return relative.format(-Math.floor(minutes / 1440), 'day')
}

function FeedDetails({ feed }: { feed: Subscription }) {
  const { formatDate } = useContext(DisplayDates)
  const params = { path: { subscription_id: feed.id } }
  const info = useQuery({
    queryKey: ['feed-info', feed.id],
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/subscriptions/{subscription_id}/info', { params, signal })
      if (!result.data) throw requestError(result.error, 'Feed details could not be loaded.')
      return result.data
    },
    refetchInterval: 60_000,
    gcTime: 0,
  })
  const refresh = useMutation({
    mutationFn: async () => {
      const result = await api.POST('/api/subscriptions/{subscription_id}/refresh', { params })
      if (!result.response.ok) throw requestError(result.error, 'Could not request a feed refresh.')
    },
    onSuccess: () => void info.refetch(),
  })
  const data = info.data
  return <>
    {feed.url ? <div className="feed-info-address">
      <ItemURL url={feed.url} label={feed.kind === 'atom' ? 'Atom URL' : feed.kind === 'rss' ? 'RSS URL' : 'Feed URL'} />
      <button type="button" className="icon-button" title="Refresh feed" aria-label="Refresh feed"
        disabled={refresh.isPending} onClick={() => refresh.mutate()}><RefreshCw size={16} aria-hidden="true" /></button>
    </div> : <p>Agent-published feed</p>}
    {info.isPending && <p role="status">Loading feed details…</p>}
    {info.error && <p className="error" role="alert">{info.error.message}</p>}
    {data && <dl className="saved-item-details feed-details">
      <DateAdded value={data.created_at} />
      <div><dt>Last updated</dt><dd>{data.last_success_at
        ? <time dateTime={data.last_success_at}>{formatDate(data.last_success_at)}</time> : 'Never'}</dd></div>
      <div><dt>Last article</dt><dd>{data.last_article_at
        ? <time dateTime={data.last_article_at} title={formatDate(data.last_article_at)}>
          {articleAge(data.last_article_at, info.dataUpdatedAt)}
        </time> : 'No articles yet'}</dd></div>
    </dl>}
    {data?.error && <p className="error">Last check failed. Reader Station will retry. {data.error}</p>}
    {refresh.isSuccess && <p role="status">Refresh queued.</p>}
    {refresh.error && <p className="error" role="alert">{refresh.error.message}</p>}
  </>
}

export function EditFeedDialog({ feed, close, removed }: {
  feed: Subscription, close: () => void, removed?: () => void,
}) {
  const [confirm, setConfirm] = useState(false)
  return <>
    <OrganizeItem kind="feeds" item={feed} rename openingMode={feed.kind === 'virtual' ? undefined : feed.opening_mode}
      details={<FeedDetails feed={feed} />} close={close} saved={close} unsubscribe={() => setConfirm(true)} />
    {confirm && <UnsubscribeDialog id={feed.id} title={feed.title} close={() => setConfirm(false)} removed={() => {
      close()
      removed?.()
    }} />}
  </>
}

export function catalogChoices(feeds: CatalogFeed[]): FeedChoice[] {
  return feeds.map(feed => ({ ...feed, title: feed.name }))
}

export function FeedChoices({ feeds, add, label, removed }: {
  feeds: FeedChoice[], add: ReturnType<typeof useAddSubscription>, label: string, removed?: (id: string) => void,
}) {
  const [editing, setEditing] = useState<Subscription>()
  const [confirmation, setConfirmation] = useState<{ id: string, title: string }>()
  const { data: subscriptions } = useSubscriptions()

  return <>
    <ul className="feed-discovery-results" aria-label={label}>
      {feeds.map(feed => {
        const resultId = add.isSuccess && add.variables === feed.url ? add.data.feed.id : feed.subscription_id
        const subscription = subscriptions?.find(item => item.id === resultId || item.url === feed.url)
        const id = subscriptions ? subscription?.id : resultId
        return <li key={feed.url}>
          <div className="catalog-feed-details">
            <strong>
              {subscription && <SiteIcon site={subscription.url} faviconUrl={subscription.favicon_url} />}
              {feed.title}
            </strong>
            <small>{feed.kind === 'atom' ? 'Atom' : 'RSS'} · {new URL(feed.url).hostname}</small>
            {feed.description && <p>{feed.description}</p>}
            {!!feed.keywords?.length && <small>{feed.keywords.join(' · ')}</small>}
          </div>
          {id ? <div className="add-actions">
            <button type="button" className="secondary danger" disabled={add.isPending}
              aria-label={`Subscribed to ${feed.title}`} title={`Unsubscribe from ${feed.title}`} aria-haspopup="dialog"
              onClick={() => setConfirmation({ id, title: feed.title })}>Subscribed</button>
            {subscription && <button type="button" className="secondary icon-button add-destination"
              aria-label={`Feed info for ${subscription.title}`} title="Feed info" aria-haspopup="dialog"
              onClick={() => setEditing(subscription)}><Info size={16} aria-hidden="true" /></button>}
          </div> : <button type="button" className="secondary" disabled={add.isPending}
            aria-label={`Add ${feed.title}`} onClick={() => add.mutate(feed.url)}>
            {add.isPending && add.variables === feed.url ? 'Adding…' : 'Add'}
          </button>}
        </li>
      })}
    </ul>
    {editing && <EditFeedDialog feed={editing} close={() => setEditing(undefined)} removed={() => removed?.(editing.id)} />}
    {confirmation && <UnsubscribeDialog {...confirmation} close={() => setConfirmation(undefined)} removed={() => {
      setConfirmation(undefined)
      removed?.(confirmation.id)
    }} />}
  </>
}
