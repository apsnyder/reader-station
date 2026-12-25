import { useMemo, useState, type ReactNode } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router'
import { ArrowUp, BookOpen, FileText, Folder, Globe, Inbox, Link2 } from 'lucide-react'
import type { components } from './api-schema'
import { useItemDrag } from './item-move'
import { compareText as compare, useItemSort } from './item-sort'
import { FilterMenu } from './filter-menu'
import { ToolbarSearch } from './toolbar-search'
import { WorkspaceMenuButton } from './sidebar'
import { observeControls } from './toolbar'
import { useListDates } from './list-dates'
import { SiteIcon } from './list-image'
import { ActiveOrganizationFilters, OrganizationActions, OrganizationHeading, sectionLabels } from './organization'
import './bookmarks.css'

type TableItem = components['schemas']['BookmarkRow'] | components['schemas']['LibraryRow']
type Organization = components['schemas']['OrganizationView']

const collectionFilters = [
  { param: 'collection', value: 'websites', label: 'Web Pages', Icon: Globe },
  { param: 'collection', value: 'books', label: 'Books', Icon: BookOpen },
]

export function ItemToolbar({ kind, children }: { kind: 'bookmarks' | 'read-later', children: ReactNode }) {
  return <header className="item-controls" ref={observeControls}>
    <div className="list-toolbar"><WorkspaceMenuButton />{children}</div>
    <ActiveOrganizationFilters kind={kind} toggles={kind === 'read-later' ? collectionFilters : undefined} />
  </header>
}

export function useItemRows<Item extends TableItem>(items: Item[], organization: Organization | undefined,
  { field, descending }: ReturnType<typeof useItemSort>, hideFolder = false) {
  const [search, setSearch] = useState('')
  const rows = useMemo(() => {
    const folders = new Map(hideFolder ? [] : organization?.folders.map(folder => [folder.id, folder]))
    const tags = new Map(organization?.tags.map(tag => [tag.id, tag.name]))
    const term = search.trim().toLocaleLowerCase()
    const entries = items.map((item, index) => {
      const path = []
      for (let folder = item.folder_id ? folders.get(item.folder_id) : undefined; folder;
        folder = folder.parent_id ? folders.get(folder.parent_id) : undefined) path.unshift(folder.name)
      const names = (item.tag_ids ?? []).flatMap(id => tags.get(id) ?? [])
      const url = 'url' in item ? item.url : item.original_url
      const source = 'kind' in item ? item.kind === 'article' ? item.source_title ?? 'Article' : item.kind.toUpperCase() : ''
      return { item, index, url, source, folder: path.at(-1) ?? 'Unfiled', path: hideFolder ? '' : path.join(' / ') || 'Unfiled', names }
    }).filter(({ item, url, source, path, names }) => !term || [item.title, url ?? '', source, path, ...names.map(name => '#' + name)]
      .some(value => value.toLocaleLowerCase().includes(term)))
    return entries.sort((a, b) => {
      let order
      switch (field) {
        case 'custom': return a.index - b.index
        case 'name': order = compare(a.item.title, b.item.title); break
        case 'url': order = compare(a.url ?? '', b.url ?? ''); break
        case 'viewed': order = b.index - a.index; break
        case 'folder': order = compare(a.folder, b.folder) || compare(a.path, b.path); break
        case 'added': order = Date.parse(a.item.created_at ?? '') - Date.parse(b.item.created_at ?? ''); break
      }
      return (descending ? -order : order) || compare(a.item.title, b.item.title)
    })
  }, [organization, items, search, field, descending, hideFolder])

  return { rows, search, setSearch }
}

export function ItemTable<Item extends TableItem>({ items, organization, actions, feedback, loaded,
  kind, title, overview, hideFolder, empty, recent, offline, openOriginal, folder }: {
  items: Item[], organization?: Organization, actions: (item: Item) => ReactNode,
  feedback: ReactNode, loaded: boolean, kind: 'bookmarks' | 'read-later',
  title: string, overview: boolean, hideFolder?: boolean, empty: string, recent?: boolean,
  offline?: boolean, openOriginal?: (id: string) => void, folder?: components['schemas']['FolderView'],
}) {
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const library = kind === 'read-later'
  const collection = library ? params.get('collection') : null
  const defaultSort = recent ? 'viewed' : folder ? 'custom' : 'added'
  const sorting = useItemSort(defaultSort, hideFolder, library)
  const { columns, field, descending, active, sort, controls, Direction } = sorting
  const { rows, search, setSearch } = useItemRows(items, organization, sorting, hideFolder)
  const customFolder = field === 'custom' && !offline ? folder?.id : undefined
  const drag = useItemDrag(kind, customFolder)
  const searchLabel = library ? 'Search saved items' : 'Search bookmarks'
  const dates = useListDates()

  return <section className="bookmarks-overview">
    <ItemToolbar kind={kind}>
      {!overview ? <>
        {!folder && <Link to={'/' + kind} className="icon-button toolbar-up" aria-label={'Up to ' + sectionLabels[kind].all}>
          <ArrowUp size={17} aria-hidden="true" />
        </Link>}
        <OrganizationHeading kind={kind} title={title} folder={folder} />
      </> : <div className="toolbar-title"><h1 className="workspace-title">{title}</h1></div>}
      <ToolbarSearch label={searchLabel} value={search} onChange={setSearch} />
      {overview && !offline && <OrganizationActions kind={kind} />}
      <FilterMenu tags={organization?.tags ?? []} active={active || !!collection}>
        {library && <label className="library-type">Type
          <select value={collection ?? ''} onChange={event => {
            const next = new URLSearchParams(params)
            if (event.target.value) next.set('collection', event.target.value)
            else next.delete('collection')
            setParams(next)
          }}>
            <option value="">All types</option>
            <option value="websites">Web Pages</option>
            <option value="books">Books</option>
          </select>
        </label>}
        {controls}
      </FilterMenu>
    </ItemToolbar>
    {feedback}
    {drag.error && <p role="alert" className="error">{drag.error.message}</p>}
    {loaded && (rows.length ? <table className="bookmark-table" data-unfiled={!!hideFolder} data-library={library} aria-label={title}>
      <thead><tr>
        {columns.map(option => <th key={option.key} scope="col" data-field={option.key}
          aria-sort={field === option.key ? descending ? 'descending' : 'ascending' : undefined}>
          <button type="button" onClick={() => sort(option.key, field === option.key ? !descending : undefined)}>
            {option.label}{field === option.key && <Direction size={14} aria-hidden="true" />}
          </button>
        </th>)}
        <th scope="col">Tags</th>
        <th scope="col"><span className="visually-hidden">Actions</span></th>
      </tr></thead>
      <tbody aria-busy={drag.busy}>{rows.map(({ item, folder, path, names, url, source }, index) => {
        const isLibraryItem = 'kind' in item
        const Icon = item.folder_id ? Folder : Inbox
        const folderLink = item.folder_id ? '/' + kind + '?folder=' + item.folder_id
          : library ? '/read-later' : '/bookmarks?list=unfiled'
        const fallback = !isLibraryItem ? <Link2 size={17} /> : item.kind === 'article' ? <FileText size={17} /> : <BookOpen size={17} />
        const name = <><SiteIcon site={url}>{fallback}</SiteIcon><strong>{item.title}</strong></>
        return <tr key={item.id} data-order-id={customFolder && item.id} {...offline ? {} : drag.handlers(item)}>
          <td className="bookmark-name">
            {drag.handle(item, rows[index - 1]?.item, rows[index + 1]?.item)}
            {isLibraryItem ? <Link to={'/read-later/' + item.id} state={{ listSearch: location.search }} title={item.title}>{name}</Link>
              : <a href={item.url} target="_blank" rel="noopener noreferrer" title={item.title}>{name}</a>}
            {isLibraryItem && item.status !== 'ready' && <small>{item.status === 'pending' ? 'Fetching Reader copy' : 'Original site only'}</small>}
          </td>
          <td className="bookmark-url">{url
            ? <a href={url} target="_blank" rel="noopener noreferrer" title={url}
                aria-label={library ? 'Open original site for ' + item.title : undefined}
                onClick={() => openOriginal?.(item.id)} onAuxClick={event => { if (event.button === 1) openOriginal?.(item.id) }}>{url}</a>
            : <span>{source}</span>}</td>
          <td className="bookmark-date">{item.created_at && dates.render(item.created_at)}</td>
          {!hideFolder && <td className="bookmark-folder">
            <Link to={folderLink} title={path}><Icon size={14} aria-hidden="true" /><span>{folder}</span></Link>
          </td>}
          <td className="bookmark-tags">
            <ul aria-label="Tags" title={names.map(name => '#' + name).join(', ')}>
              {names.map(name => <li key={name}>#{name}</li>)}
            </ul>
          </td>
          <td className="bookmark-actions"><div>{actions(item)}</div></td>
        </tr>
      })}</tbody>
    </table> : <p className="folder-tree-empty">{search.trim() || params.has('tag') || collection ? 'No matches found.' : empty}</p>)}
  </section>
}
