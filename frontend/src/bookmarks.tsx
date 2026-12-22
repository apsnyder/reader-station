import { useMemo, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Link2, Info } from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { useActionFeedback } from './action-context'
import { ItemInfo } from './item-info'
import { ItemTable } from './item-table'
import { FilterMenu } from './filter-menu'
import { compareText, useItemSort } from './item-sort'
import { useItemDrag } from './item-move'
import { loadTreeItems } from './folder-tree'
import { SiteIcon } from './list-image'
import { ActiveOrganizationFilters, OrganizationHeading, OrganizationLabels,
  selectedTagIds, useOrganization } from './organization'
import { BookmarkReadLater } from './save-actions'

type Bookmark = components['schemas']['BookmarkRow']

export function Bookmarks({ timeZone }: { timeZone: string }) {
  const [params] = useSearchParams()
  const folder = params.get('folder') ?? undefined
  const unfiled = !folder && params.get('list') === 'unfiled'
  const tags = selectedTagIds(params)
  const [editing, setEditing] = useState<Bookmark>()
  const notice = useActionFeedback()
  const organization = useOrganization('bookmarks')
  const bookmarks = useQuery({
    queryKey: ['bookmarks', 'tree', folder, tags, unfiled],
    queryFn: ({ signal }) => loadTreeItems(async (offset, limit) => {
      const result = await api.GET('/api/bookmarks', {
        params: { query: { limit, offset, folder_id: folder, unfiled, tag_id: tags.length ? tags : undefined, include_descendants: false } }, signal,
      })
      if (!result.data) throw requestError(result.error, 'Bookmarks could not be loaded.')
      return result.data
    }),
  })
  const feedback = <>
    <ActiveOrganizationFilters kind="bookmarks" />
    {bookmarks.isPending && <p role="status">Loading bookmarks…</p>}
    {bookmarks.error && <p className="error" role="alert">{bookmarks.error.message}</p>}
  </>
  function actions(bookmark: Bookmark) {
    return <>
      <BookmarkReadLater bookmark={bookmark} />
      <button className="icon-button item-info-button" type="button" aria-label={`Bookmark info ${bookmark.title}`}
        title="Bookmark info" onClick={() => setEditing(bookmark)}><Info size={17} aria-hidden="true" /></button>
    </>
  }

  return <>
    {!folder
      ? <ItemTable key={unfiled ? 'unfiled' : 'all'} kind="bookmarks" hideFolder={unfiled}
        title={unfiled ? 'Unfiled' : 'All Bookmarks'} overview={!unfiled}
        empty={unfiled ? 'No unfiled bookmarks.' : 'No bookmarks yet.'}
        items={bookmarks.data ?? []} organization={organization.data} actions={actions} timeZone={timeZone}
        loaded={bookmarks.isSuccess && organization.isSuccess} feedback={<>{feedback}
          {organization.error && <p className="error" role="alert">{organization.error.message}</p>}
        </>} />
      : <BookmarkFolder key={folder} folder={folder} items={bookmarks.data ?? []} loaded={bookmarks.isSuccess}
          actions={actions} feedback={feedback} />}
    {editing && <ItemInfo kind="bookmarks" id={editing.id} close={() => setEditing(undefined)}
      saved={() => setEditing(undefined)} remove={async () => {
        const result = await api.DELETE('/api/bookmarks/{bookmark_id}', { params: { path: { bookmark_id: editing.id } } })
        if (!result.response.ok) throw requestError(result.error, 'Could not remove the bookmark.')
        notice.removed(editing.id)
      }} />}
  </>
}

function BookmarkFolder({ folder, items, loaded, actions, feedback }: {
  folder: string, items: Bookmark[], loaded: boolean, actions: (bookmark: Bookmark) => ReactNode, feedback: ReactNode,
}) {
  const organization = useOrganization('bookmarks')
  const currentFolder = organization.data?.folders.find(row => row.id === folder)
  const [params] = useSearchParams()
  const { field, descending, active, controls } = useItemSort('custom', true)
  const custom = field === 'custom'
  const sorted = useMemo(() => {
    if (field === 'custom') return items
    return [...items].sort((a, b) => {
      const order = field === 'added' ? Date.parse(a.created_at) - Date.parse(b.created_at)
        : field === 'url' ? compareText(a.url, b.url) : compareText(a.title, b.title)
      return (descending ? -order : order) || compareText(a.title, b.title)
    })
  }, [items, field, descending])

  const drag = useItemDrag('bookmarks', custom ? folder : undefined)
  const error = organization.error ?? drag.error
  return <section className="bookmarks-overview">
    <header className="list-toolbar">
      <OrganizationHeading kind="bookmarks" folder={currentFolder} title={currentFolder?.name ?? 'Bookmarks'} />
      <FilterMenu tags={organization.data?.tags ?? []} active={active}>{controls}</FilterMenu>
    </header>
    {feedback}
    <div className="folder-tree">
      {drag.dragging && <div className="folder-tree-floating-target">
        <div className="folder-tree-root" data-item-folder="">Move to Unfiled</div>
      </div>}
      {error && <p className="error" role="alert">{error.message}</p>}
      {loaded && !items.length && <p className="folder-tree-empty">
        {params.has('tag') ? 'No matches found.' : 'No bookmarks here.'}
      </p>}
      {!!sorted.length && <ul className="folder-tree-list" aria-busy={drag.busy}>
        {sorted.map((bookmark, index) => <li className="folder-tree-row" key={bookmark.id} data-order-id={bookmark.id}>
          {drag.handle(bookmark, sorted[index - 1], sorted[index + 1])}
          <div className="folder-tree-item">
            <a className="folder-tree-link" href={bookmark.url} target="_blank" rel="noopener noreferrer">
              <SiteIcon site={bookmark.url}><Link2 size={18} /></SiteIcon>
              <span><strong>{bookmark.title} <ArrowUpRight size={13} aria-hidden="true" /></strong><small>{bookmark.url}</small></span>
            </a>
            <OrganizationLabels kind="bookmarks" item={bookmark} showFolder={false} />
          </div>
          {actions(bookmark)}
        </li>)}
      </ul>}
    </div>
  </section>
}
