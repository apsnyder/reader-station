import { Link, useLocation } from 'react-router'
import type { components } from './api-schema'
import { SiteIcon } from './list-image'

export function subscriptionPath(id: string, search: string | URLSearchParams) {
  const params = new URLSearchParams(search)
  for (const key of ['folder', 'tag', 'article', 'view', 'placement', 'list', 'articles']) params.delete(key)
  params.set('source', id)
  return `/feeds?${params}`
}

export function SubscriptionLink({ item, site }: {
  item: { subscription_id: string, source_title: string }, site?: components['schemas']['SubscriptionView'],
}) {
  const { search } = useLocation()
  return <Link className="feed-item-source" to={subscriptionPath(item.subscription_id, search)}
    title={`View feed: ${item.source_title}`}>
    <SiteIcon site={site?.url} faviconUrl={site?.favicon_url} />
    {item.source_title}
  </Link>
}
