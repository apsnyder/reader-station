import { useRef, useState } from 'react'
import type { DragEvent, ReactNode } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router'
import { Folder as FolderIcon, GripVertical } from 'lucide-react'
import { api, requestError } from './client'
import { ActiveOrganizationFilters, FolderEditButton, itemQueryKeys, OrganizationActions, sectionLabels, useOrganization, type Section } from './organization'
import { rememberLibraryAssignments } from './library-offline'
import { observeControls } from './toolbar'
import { ToolbarSearch } from './toolbar-search'
import { WorkspaceMenuButton } from './sidebar'
import type { components } from './api-schema'

type Folder = components['schemas']['FolderView']
type TreeItem = { id: string, title: string, folder_id?: string | null, tag_ids?: string[] }
type Dragged = { type: 'folder' | 'item', id: string }

export function FolderTree<Item extends TreeItem>({ kind, items, parent = null, renderItem, searchableText,
  readOnly = false, loading = false, empty, overview = false, feedback, viewSwitch }: {
  kind: Section, items: Item[], parent?: string | null, renderItem: (item: Item) => ReactNode,
  searchableText?: (item: Item) => string, readOnly?: boolean, loading?: boolean, empty: string,
  overview?: boolean, feedback?: ReactNode, viewSwitch?: ReactNode,
}) {
  const showTree = kind === 'feeds' || overview
  const organization = useOrganization(kind)
  const [params] = useSearchParams()
  const [search, setSearch] = useState('')
  const [dragging, setDragging] = useState(false)
  const [target, setTarget] = useState<string | null>()
  const [notice, setNotice] = useState('')
  const drag = useRef<Dragged | null>(null)
  const client = useQueryClient()
  const folders = new Map(organization.data?.folders.map(folder => [folder.id, folder]))
  const tags = new Map(organization.data?.tags.map(tag => [tag.id, tag.name]))
  const folderGroups = new Map<string | null, Folder[]>()
  const itemGroups = new Map<string | null, Item[]>()
  for (const folder of folders.values()) {
    const parentId = folder.parent_id ?? null
    const group = folderGroups.get(parentId) ?? []
    group.push(folder)
    folderGroups.set(parentId, group)
  }
  for (const item of items) {
    const folderId = item.folder_id && folders.has(item.folder_id) ? item.folder_id : null
    const group = itemGroups.get(folderId) ?? []
    group.push(item)
    itemGroups.set(folderId, group)
  }

  const move = useMutation({
    mutationFn: async ({ dragged, folderId }: { dragged: Dragged, folderId: string | null }) => {
      if (dragged.type === 'folder') {
        const folder = folders.get(dragged.id)
        if (!folder) throw new Error('This folder is unavailable.')
        const result = await api.PATCH('/api/organization/{kind}/folders/{folder_id}', {
          params: { path: { kind, folder_id: dragged.id } }, body: { parent_id: folderId },
        })
        if (!result.data) throw requestError(result.error, 'Could not move the folder.')
        return result.data.name
      }
      const result = await api.PATCH('/api/organization/{kind}/items/{item_id}', {
        params: { path: { kind, item_id: dragged.id } }, body: { folder_id: folderId },
      })
      if (!result.data) throw requestError(result.error, 'Could not move the item.')
      if (kind === 'read-later') await rememberLibraryAssignments([{ id: dragged.id, ...result.data }])
      return items.find(item => item.id === dragged.id)?.title ?? 'Item'
    },
    onSuccess: async (name, { folderId }) => {
      await Promise.all([['organization', kind], ...itemQueryKeys[kind].map(key => [key])]
        .map(queryKey => client.invalidateQueries({ queryKey })))
      setNotice(`${name} moved to ${folderId ? folders.get(folderId)?.name ?? 'folder' : 'top level'}.`)
    },
  })

  function endDrag() {
    drag.current = null
    setDragging(false)
    setTarget(undefined)
  }

  function dragHandle(type: Dragged['type'], id: string) {
    if (readOnly) return null
    return <span className="folder-tree-grip" draggable={!move.isPending} aria-hidden="true"
      onDragStart={event => {
        move.reset()
        setNotice('')
        drag.current = { type, id }
        event.dataTransfer.effectAllowed = 'move'
        event.dataTransfer.setData('application/x-reader-station-tree', id)
        setDragging(true)
      }} onDragEnd={endDrag}><GripVertical size={16} /></span>
  }

  function canDrop(folderId: string | null) {
    const dragged = drag.current
    if (!dragged || move.isPending) return false
    if (dragged.type === 'item') return (items.find(item => item.id === dragged.id)?.folder_id ?? null) !== folderId
    if ((folders.get(dragged.id)?.parent_id ?? null) === folderId) return false
    for (let ancestor = folderId; ancestor; ancestor = folders.get(ancestor)?.parent_id ?? null) {
      if (ancestor === dragged.id) return false
    }
    return true
  }

  function dropHandlers(folderId: string | null) {
    return {
      onDragOver(event: DragEvent<HTMLElement>) {
        if (!canDrop(folderId)) return
        event.preventDefault()
        event.dataTransfer.dropEffect = 'move'
        setTarget(folderId)
      },
      onDragLeave(event: DragEvent<HTMLElement>) {
        if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) {
          setTarget(current => current === folderId ? undefined : current)
        }
      },
      onDrop(event: DragEvent<HTMLElement>) {
        const dragged = drag.current
        if (!dragged || !canDrop(folderId)) return
        event.preventDefault()
        move.mutate({ dragged, folderId })
        endDrag()
      },
    }
  }

  const term = search.trim().toLocaleLowerCase()
  const filterTags = params.has('tag')
  const visibleItems = new Set(items.filter(item => !term || [
    item.title, searchableText?.(item), ...((item.tag_ids ?? []).map(id => tags.get(id))),
  ].some(value => value?.toLocaleLowerCase().includes(term))).map(item => item.id))

  function rows(folderId: string | null, inheritedMatch = false): ReactNode[] {
    const branches = (showTree ? folderGroups.get(folderId) ?? [] : []).flatMap(folder => {
      const matches = inheritedMatch || (!!term && folder.name.toLocaleLowerCase().includes(term))
      const children = rows(folder.id, matches)
      if ((term || filterTags) && !matches && !children.length) return []
      const next = new URLSearchParams(params)
      next.set('folder', folder.id)
      for (const key of ['source', 'article', 'view', 'placement', 'collection', 'list', 'articles']) next.delete(key)
      return [<li key={folder.id}>
        <div className="folder-tree-row folder-tree-branch" data-drop={target === folder.id} {...dropHandlers(folder.id)}>
          {dragHandle('folder', folder.id)}
          <Link className="folder-tree-link" to={{ pathname: `/${kind}`, search: next.toString() }}>
            <FolderIcon size={19} aria-hidden="true" /><strong>{folder.name}</strong>
          </Link>
          {!readOnly && <FolderEditButton kind={kind} folder={folder} />}
        </div>
        {!!children.length && <ul>{children}</ul>}
      </li>]
    })
    const orderedItems = showTree ? itemGroups.get(folderId) ?? [] : items.filter(item => !folderId || item.folder_id === folderId)
    const leaves = orderedItems.filter(item => inheritedMatch || visibleItems.has(item.id))
      .map(item => <li className="folder-tree-row" key={item.id}>
        {dragHandle('item', item.id)}{renderItem(item)}
      </li>)
    return [...branches, ...leaves]
  }

  const content = organization.data ? rows(parent) : []
  const title = kind === 'feeds' ? (filterTags ? 'Tagged feeds' : 'Subscriptions') : sectionLabels[kind].all
  const label = kind === 'feeds' ? 'Search feeds' : kind === 'bookmarks' ? 'Search bookmarks' : 'Search saved items'
  const topLevelDropTarget = dragging ? <div className="folder-tree-root" data-drop={target === null}
    {...dropHandlers(null)}>Move to top level</div> : null

  return <>
    {showTree && <header className="feed-controls" ref={observeControls}>
      <div className="list-toolbar">
        <WorkspaceMenuButton />
        <div className="toolbar-title">
          {topLevelDropTarget ?? <h1 className="workspace-title">{title}</h1>}
        </div>
        <ToolbarSearch label={label} value={search} onChange={setSearch} />
        {overview && !readOnly && <OrganizationActions kind={kind} />}
        {viewSwitch}
      </div>
      {filterTags && <ActiveOrganizationFilters kind={kind} />}
    </header>}
    {feedback}
    <div className="folder-tree">
      {!showTree && dragging && <div className="folder-tree-floating-target">{topLevelDropTarget}</div>}
      {move.error && <p className="error" role="alert">{move.error.message}</p>}
      {notice && <p className="notice" role="status">{notice}</p>}
      {organization.error && <p className="error" role="alert">{organization.error.message}</p>}
      {!!content.length && <ul className="folder-tree-list">{content}</ul>}
      {organization.data && !loading && !content.length && <p className="folder-tree-empty">
        {term || filterTags ? 'No matches found.' : empty}
      </p>}
    </div>
  </>
}

export async function loadTreeItems<Item>(loadPage: (offset: number, limit: number) => Promise<Item[]>) {
  const limit = 100
  const items: Item[] = []
  for (;;) {
    const page = await loadPage(items.length, limit)
    items.push(...page)
    if (page.length < limit) return items
  }
}
