import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronDown, ChevronLeft, ChevronRight, Search } from 'lucide-react'
import { api, requestError } from './client'
import type { components } from './api-schema'
import { catalogChoices, FeedChoices, useAddSubscription, useCatalog, useDebouncedInput } from './feed-catalog'
import { ToolbarSearch } from './toolbar-search'
import { WorkspaceMenuButton } from './sidebar'
import { observeControls } from './toolbar'
import { AddFeed } from './feeds'

type Site = components['schemas']['CatalogSite']
const pageSize = 25

export function Explore() {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [website, setWebsite] = useState<string>()
  const term = search.trim()
  const query = useDebouncedInput(term)
  const catalog = useCatalog(query, pageSize, page * pageSize, !!term && query === term)
  const recommendations = useQuery({
    queryKey: ['feed-recommendations'],
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/feed-catalog/recommendations', { signal })
      if (!result.data) throw requestError(result.error, 'Recommendations could not be loaded.')
      return result.data
    },
  })
  const add = useAddSubscription()
  const suggested = recommendations.data

  function checkSites(sites: Site[], label: string) {
    return !!sites.length && <details className="explore-sites">
      <summary>{label}<ChevronDown size={15} aria-hidden="true" /></summary>
      <ul>{sites.map(site => <li key={site.domain}>
        <button className="secondary" type="button" onClick={() => setWebsite(site.website)}>
          <Search size={14} aria-hidden="true" />{site.domain}
        </button>
      </li>)}</ul>
    </details>
  }

  return <div className="workspace-section explore">
    <header className="workspace-section-header" ref={observeControls}>
      <div className="workspace-section-title">
        <WorkspaceMenuButton />
        <h1 className="workspace-title">Explore feeds</h1>
        <ToolbarSearch label="Search feeds" value={search} maxLength={200}
          onChange={value => { setSearch(value); setPage(0) }} />
      </div>
      {!term && <nav className="explore-jump" aria-label="Explore sections">
        <a href="#bookmark-feeds-heading">From My Bookmarks</a>
        <a href="#publisher-feeds-heading">More From Publishers You Follow</a>
      </nav>}
    </header>
    {add.error && <p className="error" role="alert">{add.error.message}</p>}
    <p className="visually-hidden" role="status">
      {add.isSuccess ? `${add.data.feed.title} is in your subscriptions.` : ''}
    </p>
    {term && <section aria-labelledby="catalog-heading">
      <h2 id="catalog-heading">Search results</h2>
      {(query !== term || catalog.isPending) && <p role="status">Loading feeds…</p>}
      {catalog.error && query === term && <p className="error" role="alert">{catalog.error.message}</p>}
      {query === term && catalog.data && <>
        {catalog.data.feeds.length > 0
          ? <FeedChoices feeds={catalogChoices(catalog.data.feeds)} add={add} label="Feed catalog" />
          : <p>No feeds match this search.</p>}
        {(page > 0 || catalog.data.has_more) && <nav className="pagination catalog-pagination" aria-label="Catalog pages">
          <button className="secondary" type="button" aria-label="Previous page" title="Previous page"
            disabled={page === 0} onClick={() => setPage(page - 1)}>
            <ChevronLeft size={16} aria-hidden="true" />
          </button>
          <span>Page {page + 1}</span>
          <button className="secondary" type="button" aria-label="Next page" title="Next page"
            disabled={!catalog.data.has_more} onClick={() => setPage(page + 1)}>
            <ChevronRight size={16} aria-hidden="true" />
          </button>
        </nav>}
      </>}
    </section>}
    {!term && <>
      {recommendations.isPending && <p role="status">Looking for related feeds…</p>}
      {recommendations.error && <p className="error" role="alert">{recommendations.error.message}</p>}
      {suggested && <>
        <section aria-labelledby="for-you-heading">
          <h2 id="for-you-heading">For You</h2>
          {suggested.for_you.length
            ? <FeedChoices feeds={catalogChoices(suggested.for_you)} add={add} label="For You" />
            : <p>Search to find more feeds.</p>}
        </section>
        <section aria-labelledby="bookmark-feeds-heading">
          <h2 id="bookmark-feeds-heading">From My Bookmarks</h2>
          {suggested.bookmarks.length
            ? <FeedChoices feeds={catalogChoices(suggested.bookmarks)} add={add} label="Feeds from bookmarks" />
            : <p>{suggested.bookmark_sites.length ? 'No new catalog feeds match your bookmarked sites.' : 'Save bookmarks to find related feeds here.'}</p>}
          {checkSites(suggested.bookmark_sites, 'Find feeds on bookmarked sites')}
        </section>
        <section aria-labelledby="publisher-feeds-heading">
          <h2 id="publisher-feeds-heading">More From Publishers You Follow</h2>
          {suggested.publishers.length
            ? <FeedChoices feeds={catalogChoices(suggested.publishers)} add={add} label="Additional publisher feeds" />
            : <p>{suggested.publisher_sites.length ? 'No additional catalog feeds match your publishers.' : 'Subscribe to feeds to see more from their publishers.'}</p>}
          {checkSites(suggested.publisher_sites, 'Find more feeds on publisher sites')}
        </section>
      </>}
    </>}
    {website && <AddFeed initialUrl={website} close={() => setWebsite(undefined)} />}
  </div>
}
