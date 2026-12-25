import { createContext, useContext, useMemo, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router'
import { useQuery } from '@tanstack/react-query'
import { Archive, ChevronDown, ChevronsDownUp, ChevronsUpDown, CircleDot, Folder, History, Inbox, Menu } from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { DialogClose } from './dialog-close'
import type { SidebarSettings } from './display-preferences'
import { useSubscriptions } from './feed-catalog'
import { unreadCountsKey } from './feed-read-status'
import { SiteIcon } from './list-image'
import { subscriptionPath } from './subscription-link'
import { folderGroups, sectionLabels, useOrganization, type Section } from './organization'

type Feed = components['schemas']['SubscriptionView']

export const WorkspaceNavigation = createContext<{ open: boolean, show: () => void } | null>(null)

export function WorkspaceMenuButton() {
  const navigation = useContext(WorkspaceNavigation)
  if (!navigation) return null
  return <button type="button" className="icon-button mobile-menu"
    aria-label="Workspace navigation" aria-controls="workspace-navigation" aria-expanded={navigation.open}
    onClick={navigation.show}><Menu size={21} /></button>
}

function UnreadCount({ id, count }: { id: string, count: number }) {
  return <small id={`unread-${id}`} className="sidebar-unread">{count}<span className="visually-hidden"> unread</span></small>
}

export function OrganizationSection({ kind, close, refresh, feedback, sidebarSettings }: {
  kind: Section, close: () => void, refresh?: ReactNode, feedback?: ReactNode,
  sidebarSettings: SidebarSettings,
}) {
  const { data, error } = useOrganization(kind)
  const location = useLocation()
  const subscriptions = useSubscriptions(kind === 'feeds')
  const showCounts = kind === 'feeds' && sidebarSettings.showUnreadCounts
  const counts = useQuery({
    queryKey: unreadCountsKey,
    enabled: showCounts,
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/subscriptions/unread-counts', { signal })
      if (!result.data) throw requestError(result.error, 'Unread counts could not be loaded.')
      return result.data
    },
  })
  const inSection = location.pathname === `/${kind}`
  const current = inSection ? location.search : ''
  const params = new URLSearchParams(current)
  const feeds = useMemo(() => {
    const byFolder = new Map<string | null, Feed[]>()
    if (kind === 'feeds') {
      for (const feed of subscriptions.data ?? []) {
        const key = feed.folder_id ?? null
        const group = byFolder.get(key) ?? []
        group.push(feed)
        byFolder.set(key, group)
      }
    }
    return byFolder
  }, [kind, subscriptions.data])
  const folders = data?.folders ?? []
  const groups = folderGroups(folders)
  const canExpand = (id: string) => groups.has(id) || feeds.has(id)
  const branchIds = folders.filter(folder => canExpand(folder.id)).map(folder => folder.id)
  const anyExpanded = branchIds.some(sidebarSettings.isExpanded)
  const toggleLabel = anyExpanded ? 'Collapse All' : 'Expand All'
  const ToggleIcon = anyExpanded ? ChevronsDownUp : ChevronsUpDown
  const { title: label, item: singular, all, Icon } = sectionLabels[kind]
  const hasHistory = kind === 'feeds' || kind === 'read-later'
  const recent = hasHistory && params.get('list') === 'recent'
  const unfiled = kind === 'bookmarks' && params.get('list') === 'unfiled'
  const progress = kind === 'read-later' && params.get('list') === 'in-progress'
  const archive = kind === 'read-later' && params.get('list') === 'archive'
  const atRoot = inSection && !recent && !unfiled && !progress && !archive && !['folder', 'tag', 'source', 'article'].some(key => params.has(key))

  function filterParams() {
    const next = new URLSearchParams(current)
    for (const key of ['article', 'view', 'placement', 'list', 'articles', 'source']) next.delete(key)
    return next
  }

  function folderLink(id: string) {
    const next = filterParams()
    next.set('folder', id)
    if (kind !== 'read-later') next.delete('collection')
    if (kind === 'read-later' && next.get('sort') === 'folder') {
      next.delete('sort')
      next.delete('dir')
    }
    if (kind === 'bookmarks') {
      next.delete('sort')
      next.delete('dir')
    }
    return `/${kind}?${next}`
  }

  function rows(parent: string | null): ReactNode {
    return <>
      {groups.get(parent)?.map(folder => {
        const open = sidebarSettings.isExpanded(folder.id)
        const expandable = canExpand(folder.id)
        const count = showCounts ? counts.data?.folders[folder.id] : undefined
        return <li key={folder.id}>
          <div className="organization-nav-row">
            <Link data-item-folder={folder.id} to={folderLink(folder.id)} title={folder.name} onClick={close}
              aria-label={folder.name} aria-describedby={count === undefined ? undefined : `unread-${folder.id}`}
              aria-current={params.get('folder') === folder.id ? 'page' : undefined}>
              <Folder size={15} aria-hidden="true" /><span>{folder.name}</span>
              {count !== undefined && <UnreadCount id={folder.id} count={count} />}
            </Link>
            {expandable && <button className="nav-icon-button branch-toggle" type="button" aria-expanded={open}
              aria-label={`${open ? 'Collapse' : 'Expand'} ${folder.name}`}
              onClick={() => sidebarSettings.toggleFolder(folder.id)}>
              <ChevronDown size={15} aria-hidden="true" />
            </button>}
          </div>
          {open && expandable && <ul className="folder-children">{rows(folder.id)}</ul>}
        </li>
      })}
      {feeds.get(parent)?.map(feed => {
        const count = showCounts ? counts.data?.subscriptions[feed.id] : undefined
        return <li className="organization-nav-row sidebar-subscription" key={feed.id}>
          <Link to={subscriptionPath(feed.id, current)} title={feed.title} onClick={close}
            aria-label={feed.title} aria-describedby={count === undefined ? undefined : `unread-${feed.id}`}
            aria-current={params.get('source') === feed.id ? 'page' : undefined}>
            <SiteIcon site={feed.url} faviconUrl={feed.favicon_url} /><span>{feed.title}</span>
            {count !== undefined && <UnreadCount id={feed.id} count={count} />}
          </Link>
        </li>
      })}
    </>
  }

  return <section className="nav-section" aria-labelledby={`${kind}-nav-title`}>
    <header className="nav-section-heading">
      <DialogClose className="mobile-menu" label="Close navigation" close={close} />
      <h2 id={`${kind}-nav-title`}>
        <Link data-item-folder={kind === 'read-later' ? '' : undefined} className="section-title-link" to={`/${kind}`} onClick={close} title={all}
          aria-current={atRoot ? 'page' : undefined}>
          <Icon size={15} aria-hidden="true" /><span>{kind === 'read-later' ? label : all}</span>
        </Link>
      </h2>
      <div className="sidebar-header-actions">
        {refresh}
        {branchIds.length > 0 && (kind !== 'feeds' || subscriptions.data) &&
          <button type="button" className="nav-icon-button" title={toggleLabel} aria-label={toggleLabel}
            onClick={() => sidebarSettings.setAllExpanded(branchIds, !anyExpanded)}>
            <ToggleIcon size={17} aria-hidden="true" />
          </button>}
      </div>
    </header>
    {feedback}
    <nav className="sidebar-tree" aria-label={`${label} navigation`}>
      {error && <p className="error sidebar-error" role="alert">{error.message}</p>}
      {sidebarSettings.error && <p className="error sidebar-error" role="alert">Could not save sidebar changes. Please try again.</p>}
      {showCounts && counts.error && <p className="error sidebar-error" role="alert">{counts.error.message}</p>}
      {kind === 'bookmarks' && <Link data-item-folder="" className="sidebar-unfiled" to="/bookmarks?list=unfiled" onClick={close}
        aria-current={unfiled ? 'page' : undefined}><Inbox size={15} aria-hidden="true" />Unfiled</Link>}
      {kind === 'read-later' && <Link className="sidebar-unfiled" to="/read-later?list=in-progress" onClick={close}
        aria-current={progress ? 'page' : undefined}><CircleDot size={15} aria-hidden="true" />In Progress</Link>}
      {(groups.has(null) || feeds.has(null)) && <ul className={kind === 'feeds' ? 'sidebar-folders feed-folders' : 'sidebar-folders'}
        aria-label={kind === 'feeds' ? 'Feed folders and subscriptions' : `${singular} folders`}>
        {rows(null)}
      </ul>}
      {kind === 'read-later' && <Link className="sidebar-recent" to="/read-later?list=archive" onClick={close}
        aria-current={archive ? 'page' : undefined}><Archive size={15} aria-hidden="true" />Archive</Link>}
      {hasHistory && <Link className="sidebar-recent" to={`/${kind}?list=recent`} onClick={close}
        aria-current={recent ? 'page' : undefined}><History size={15} aria-hidden="true" />Recently viewed</Link>}
    </nav>
  </section>
}
