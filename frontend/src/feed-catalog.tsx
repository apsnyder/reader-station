import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { Pencil, Rss } from 'lucide-react'
import { api, requestError } from './client'
import type { components } from './api-schema'
import { OrganizeItem, OrganizationDialog } from './organization'

export const subscriptionsKey = ['subscriptions']
type Subscription = components['schemas']['SubscriptionView']
type CatalogFeed = components['schemas']['CatalogResult']
export type FeedChoice = components['schemas']['DiscoveredFeed'] & Partial<Pick<CatalogFeed, 'description' | 'keywords'>>

export function useSubscriptions() {
  return useQuery({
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

export function EditFeedDialog({ feed, close, removed }: {
  feed: Subscription, close: () => void, removed?: () => void,
}) {
  const [confirm, setConfirm] = useState(false)
  return <>
    <OrganizeItem kind="feeds" item={feed} rename openingMode={feed.kind === 'virtual' ? undefined : feed.opening_mode}
      close={close} saved={close} unsubscribe={() => setConfirm(true)} />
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
          <Rss size={17} aria-hidden="true" />
          <div className="catalog-feed-details">
            <strong>{feed.title}</strong>
            <small>{feed.kind === 'atom' ? 'Atom' : 'RSS'} · {new URL(feed.url).hostname}</small>
            {feed.description && <p>{feed.description}</p>}
            {!!feed.keywords?.length && <small>{feed.keywords.join(' · ')}</small>}
          </div>
          {id ? <div className="add-actions">
            <button type="button" className="secondary danger" disabled={add.isPending}
              aria-label={`Subscribed to ${feed.title}`} title={`Unsubscribe from ${feed.title}`} aria-haspopup="dialog"
              onClick={() => setConfirmation({ id, title: feed.title })}>Subscribed</button>
            {subscription && <button type="button" className="secondary icon-button add-destination"
              aria-label={`Edit feed ${subscription.title}`} title="Edit feed" aria-haspopup="dialog"
              onClick={() => setEditing(subscription)}><Pencil size={16} aria-hidden="true" /></button>}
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
