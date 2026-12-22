import { useEffect, useId, useRef, useState } from 'react'
import type { Dispatch, FormEvent, ReactNode, SetStateAction } from 'react'
import { createPortal } from 'react-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'
import { Archive, ArchiveRestore, ArrowUp, ArrowUpRight, Bookmark, CircleDot, ChevronDown, Download, Ellipsis, Folder, FolderPlus, Hash, History, Inbox, LibraryBig, Pencil, Plus, Rss, Tags, Trash2, Upload, X, type LucideIcon } from 'lucide-react'
import { api, requestError } from './client'
import { browserExtensionPath } from './browser-extension'
import { ImportDialog } from './interchange'
import { loadLibraryOrganization, rememberLibraryAssignments, rememberLibraryTitle } from './library-offline'
import type { components } from './api-schema'

export type Section = 'bookmarks' | 'feeds' | 'read-later'
export type InterchangeSection = Exclude<Section, 'read-later'>
type FolderRow = components['schemas']['FolderView']
type TagRow = components['schemas']['TagView']
type Organization = components['schemas']['OrganizationView']
type EditorTarget = { type: 'folder', row?: FolderRow } | { type: 'tag', row?: TagRow }
export const sectionLabels = {
  bookmarks: { title: 'Bookmarks', item: 'Bookmark', all: 'All Bookmarks', Icon: Bookmark },
  feeds: { title: 'Feeds', item: 'Feed', all: 'All Feeds', Icon: Rss },
  'read-later': { title: 'Read Later', item: 'Saved item', all: 'All items', Icon: LibraryBig },
}
export const itemQueryKeys = {
  bookmarks: ['bookmarks'],
  feeds: ['subscriptions', 'feed-page', 'feed-new-count'],
  'read-later': ['library'],
}

export function selectedTagIds(params: URLSearchParams) {
  return [...new Set(params.getAll('tag').filter(Boolean))]
}

export function useOrganization(kind: Section) {
  return useQuery({
    queryKey: ['organization', kind],
    networkMode: kind === 'read-later' ? 'always' : 'online',
    queryFn: async () => {
      if (kind === 'read-later') return loadLibraryOrganization()
      const result = await api.GET('/api/organization/{kind}', { params: { path: { kind } } })
      if (!result.data) throw requestError(result.error, 'Folders and tags could not be loaded.')
      return result.data
    },
  })
}

function folderGroups(folders: FolderRow[]) {
  const groups = new Map<string | null, FolderRow[]>()
  for (const folder of folders) {
    const parent = folder.parent_id ?? null
    const siblings = groups.get(parent) ?? []
    siblings.push(folder)
    groups.set(parent, siblings)
  }
  return groups
}

function folderChoices(folders: FolderRow[], exclude?: string) {
  const groups = folderGroups(folders)
  const choices: { id: string, label: string }[] = []
  function append(parent: string | null, depth: number) {
    for (const folder of groups.get(parent) ?? []) {
      if (folder.id === exclude) continue
      const prefix = depth ? `${'\u00a0\u00a0'.repeat(depth)}↳ ` : ''
      choices.push({ id: folder.id, label: prefix + folder.name })
      append(folder.id, depth + 1)
    }
  }
  append(null, 0)
  return choices
}

export function OrganizationDialog({ heading, headingField, close, children, closeButton = true, busy = false }: {
  headingField?: ReactNode,
  heading: string, close: () => void, children: ReactNode, closeButton?: boolean, busy?: boolean,
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    if (element?.querySelector('.close-control, .info-title') === document.activeElement) title.current?.focus()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} aria-label={heading} onCancel={event => {
      event.preventDefault()
      event.stopPropagation()
      if (!busy) close()
    }}>
    <header className="dialog-title">
      <h2 ref={title} tabIndex={-1}>{headingField ?? heading}</h2>
      {closeButton && <button className="icon-button close-control" type="button" aria-label="Close"
        disabled={busy} onClick={close}><X size={20} /></button>}
    </header>
    {children}
  </dialog>
}

const newFolderOption = 'new-folder'

export function FolderSelect({ label, rootLabel, folders, value, setValue, exclude, createIn, disabled }: {
  label: string, rootLabel: string, folders: FolderRow[], value: string, setValue: (value: string) => void, exclude?: string,
  createIn?: Section, disabled?: boolean,
}) {
  const [creating, setCreating] = useState(false)
  return <>
    <label>{label}
      <select value={value} disabled={disabled} onChange={event => {
        const selected = event.target.value
        if (selected === newFolderOption && createIn) setCreating(true)
        else setValue(selected)
      }}>
        <option value="">{rootLabel}</option>
        {folderChoices(folders, exclude).map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
        {createIn && <><hr /><option value={newFolderOption}>New folder…</option></>}
      </select>
    </label>
    {creating && createIn && createPortal(<EditOrganization kind={createIn} target={{ type: 'folder' }}
      folders={folders} close={() => setCreating(false)} created={folder => setValue(folder.id)} />, document.body)}
  </>
}

export type AddDestination = 'folder' | 'tags'
export type AddPlacement = { folder_id?: string, tag_ids?: string[] }

export function AddActions({ children, noun, choose, disabled }: {
  children: ReactNode, noun: string, choose: (destination: AddDestination) => void, disabled?: boolean,
}) {
  return <div className="add-actions">
    {children}
    <button className="icon-button secondary add-destination" type="button" disabled={disabled}
      title="Add to folder" aria-label={`Add ${noun} to folder`} onClick={() => choose('folder')}>
      <Folder size={16} aria-hidden="true" />
    </button>
    <button className="icon-button secondary add-destination" type="button" disabled={disabled}
      title="Add tags" aria-label={`Add tags to ${noun}`} onClick={() => choose('tags')}>
      <Hash size={16} aria-hidden="true" />
    </button>
  </div>
}

export function useCreateTag(kind: Section) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (name: string) => {
      const result = await api.POST('/api/organization/{kind}/tags', { params: { path: { kind } }, body: { name } })
      if (!result.data) throw requestError(result.error, 'The tag could not be created.')
      return result.data
    },
    onSuccess: tag => {
      const key = ['organization', kind]
      client.setQueryData<Organization>(key, previous => previous && { ...previous, tags: [...previous.tags, tag] })
      void client.invalidateQueries({ queryKey: key })
    },
  })
}

type CreateTag = ReturnType<typeof useCreateTag>

function NewTagField({ creation, select, disabled }: {
  creation: CreateTag, select: (id: string) => void, disabled?: boolean,
}) {
  const [name, setName] = useState('')
  const blocked = disabled || creation.isPending
  const invalid = /\s/u.test(name)

  function create() {
    if (blocked || invalid || !name) return
    creation.mutate(name, { onSuccess: tag => {
      select(tag.id)
      setName('')
    } })
  }

  return <div className="organization-create tag-create">
    <input type="text" aria-label="New tag name" placeholder="Add new tag…"
      maxLength={80} value={name} disabled={disabled} readOnly={creation.isPending} aria-invalid={invalid || undefined}
      onChange={event => { creation.reset(); setName(event.target.value) }}
      onKeyDown={event => {
        if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
        event.preventDefault()
        create()
      }} />
    <button type="button" className="secondary" disabled={blocked || invalid || !name} onClick={create}
      aria-label="Create tag" title="Create tag"><Plus size={16} aria-hidden="true" /></button>
    {creation.isPending && <span className="visually-hidden" role="status">Creating tag…</span>}
    {invalid && <p className="error" role="alert">Tag names cannot contain spaces.</p>}
    {creation.error && <p className="error" role="alert">{creation.error.message}</p>}
  </div>
}

export function AddPlacementFields({ kind, destination, placement, change, creation, disabled }: {
  kind: Section, destination: AddDestination, placement: AddPlacement, change: Dispatch<SetStateAction<AddPlacement>>,
  creation: CreateTag, disabled?: boolean,
}) {
  const resources = useOrganization(kind)
  if (resources.isPending) return <p role="status">Loading {destination === 'folder' ? 'folders' : 'tags'}…</p>
  if (resources.error) return <p className="error" role="alert">{resources.error.message}</p>
  if (destination === 'folder') {
    function select(folder: string) {
      change(current => ({ ...current, folder_id: folder || undefined }))
    }
    return <FolderSelect label="Folder" rootLabel="Choose a folder" folders={resources.data.folders}
      value={placement.folder_id ?? ''} setValue={select} createIn={kind} disabled={disabled} />
  }
  const tags = placement.tag_ids ?? []
  return <TagOptions tags={resources.data.tags} selected={tags}
    change={tag_ids => change(current => ({ ...current, tag_ids }))}>
    <NewTagField creation={creation} disabled={disabled} select={tag =>
      change(current => ({ ...current, tag_ids: [...(current.tag_ids ?? []), tag] }))} />
  </TagOptions>
}

export function TagOptions({ tags, selected, change, children }: {
  tags: TagRow[], selected: string[], change: (tags: string[]) => void, children?: ReactNode,
}) {
  return <fieldset className="tag-picker">
    <legend>Tags</legend>
    {!!tags.length && <div className="tag-choices">
      {tags.map(tag => {
        const pressed = selected.includes(tag.id)
        return <button key={tag.id} type="button" className="tag-chip" aria-pressed={pressed}
          onClick={() => change(pressed ? selected.filter(id => id !== tag.id) : [...selected, tag.id])}>
          <TagName name={tag.name} />
        </button>
      })}
    </div>}
    {children}
  </fieldset>
}

function TagName({ name }: { name: string }) {
  return <span>{!name.startsWith('#') && <span aria-hidden="true">#</span>}{name}</span>
}

export function placementReady(destination: AddDestination | undefined, placement: AddPlacement) {
  if (destination === 'folder') return !!placement.folder_id
  if (destination === 'tags') return !!placement.tag_ids?.length
  return true
}

type OpeningMode = components['schemas']['SubscriptionView']['opening_mode']
export const openingOptions: { mode: OpeningMode, label: string }[] = [
  { mode: 'rss', label: 'RSS content' },
  { mode: 'reader', label: 'Open web content' },
  { mode: 'browser', label: 'Use my browser session' },
  { mode: 'original', label: 'Direct link to web' },
]

function canOpenBookmark(value: string) {
  if (!/^https?:\/\//i.test(value)) return false
  try {
    const address = new URL(value)
    return !address.username && !address.password
  } catch {
    return false
  }
}

function BookmarkAddress({ url, change, busy }: { url: string, change: (value: string) => void, busy: boolean }) {
  const id = useId()
  return <div className="bookmark-address">
    <label htmlFor={id}>URL</label>
    <input id={id} type="url" required maxLength={2048} spellCheck={false} autoCapitalize="none"
      disabled={busy} value={url} onChange={event => change(event.target.value)} />
    {canOpenBookmark(url) && <a className="icon-button" href={url} target="_blank" rel="noopener noreferrer"
      aria-label="Open URL in new tab" title="Open URL in new tab"><ArrowUpRight size={17} aria-hidden="true" /></a>}
  </div>
}

export function OrganizeItem({ kind, item, close, saved, rename = false, remove, unsubscribe, openingMode, details, archiveFeedback, undoing }: {
  kind: Section, item: { id: string, title: string, url?: string | null, folder_id?: string | null, tag_ids?: string[], notes?: string, archived?: boolean },
  details?: ReactNode,
  archiveFeedback?: (busy: boolean) => ReactNode, undoing?: boolean,
  close: () => void, saved: (archived?: boolean) => void | Promise<void>, rename?: boolean, remove?: () => Promise<void>, unsubscribe?: () => void, openingMode?: OpeningMode,
}) {
  const resources = useOrganization(kind)
  const formId = useId()
  const [folder, setFolder] = useState(item.folder_id ?? '')
  const ArchiveIcon = item.archived ? ArchiveRestore : Archive
  const [tags, setTags] = useState(item.tag_ids ?? [])
  const client = useQueryClient()
  const creation = useCreateTag(kind)
  const [editedTitle, setTitle] = useState<string>()
  const title = editedTitle ?? item.title
  const [url, setUrl] = useState(kind === 'bookmarks' ? item.url ?? undefined : undefined)
  const changedUrl = url !== undefined && url.trim() !== item.url ? url.trim() : undefined
  const [notes, setNotes] = useState(item.notes)
  const [opening, setOpening] = useState(openingMode)
  const operation = useMutation({
    mutationFn: async (archived?: boolean) => {
      const result = await api.PUT('/api/organization/{kind}/items/{item_id}', {
        params: { path: { kind, item_id: item.id } },
        body: {
          folder_id: folder || null, archived, tag_ids: tags, title: rename && title !== item.title ? title : undefined,
          url: changedUrl,
          notes: notes !== item.notes ? notes : undefined,
          opening_mode: opening !== openingMode ? opening : undefined,
        },
      })
      if (!result.data) throw requestError(result.error, 'Changes could not be saved.')
      if (kind === 'read-later') {
        await rememberLibraryAssignments([{ id: item.id, archived, ...result.data }])
        if (title !== item.title) await rememberLibraryTitle(item.id, title.trim()).catch(() => undefined)
      }
    },
    onSuccess: async (_, archived) => {
      const keys = changedUrl === undefined ? itemQueryKeys[kind]
        : ['bookmarks', 'library', 'article-saves', 'feed-recommendations']
      await Promise.all(keys.map(key => client.invalidateQueries({ queryKey: [key] })))
      await saved(archived)
    },
  })

  const [confirmRemove, setConfirmRemove] = useState(false)
  const removal = useMutation({
    mutationFn: async () => { await remove?.() },
    onSuccess: async () => {
      await Promise.all(itemQueryKeys[kind].map(key => client.invalidateQueries({ queryKey: [key] })))
      close()
    },
  })
  const busy = operation.isPending || creation.isPending || removal.isPending || !!undoing

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!busy) operation.mutate(undefined)
  }

  const heading = details ? sectionLabels[kind].item + ' info' : 'Edit ' + sectionLabels[kind].item.toLowerCase()
  return <OrganizationDialog heading={heading} headingField={details && <textarea
    className="info-title" form={formId} aria-label="Title" title="Edit title" required maxLength={300} rows={1}
    value={title} disabled={busy} onChange={event => setTitle(event.target.value.replace(/[\r\n]+/g, ' '))}
    onKeyDown={event => {
      if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
        event.preventDefault()
        event.currentTarget.form?.requestSubmit()
      }
    }} />}
    busy={busy} close={close}>
    {!rename && <p className="organization-item-title">{item.title}</p>}
    {resources.isPending && <p role="status">Loading folders and tags…</p>}
    {resources.error && <p role="alert" className="error">{resources.error.message}</p>}
    {resources.data && <form id={formId} onSubmit={submit}>
      {rename && !details && <label>Title<input required maxLength={300} value={title} onChange={event => setTitle(event.target.value)} /></label>}
      {url !== undefined && <BookmarkAddress url={url} change={setUrl} busy={busy} />}
      {details}
      {notes !== undefined && <label>Notes<textarea rows={3} maxLength={20000}
        value={notes} onChange={event => setNotes(event.target.value)} /></label>}
      <div className={kind === 'read-later' ? 'saved-item-folder' : undefined}>
        <FolderSelect label="Folder" rootLabel={kind === 'bookmarks' ? 'Unfiled' : 'No folder'} folders={resources.data.folders} value={folder}
          setValue={setFolder} createIn={kind} disabled={busy} />
        {kind === 'read-later' && <button type="button" className="secondary" disabled={busy} onClick={event => {
          if (event.currentTarget.form?.reportValidity()) operation.mutate(!item.archived)
        }}>
          <ArchiveIcon size={16} aria-hidden="true" />{item.archived ? 'Unarchive' : 'Archive'}
        </button>}
      </div>
      {archiveFeedback?.(busy)}
      <TagOptions tags={resources.data.tags} selected={tags} change={setTags}>
        <NewTagField creation={creation}
          disabled={operation.isPending} select={tag => setTags(selected => [...selected, tag])} />
      </TagOptions>
      {openingMode && <div className="feed-opening">
        <label>Default opening mode
          <select value={opening} disabled={busy} onChange={event => {
            setOpening(openingOptions.find(option => option.mode === event.target.value)?.mode)
          }}>
            {openingOptions.map(option => <option key={option.mode} value={option.mode}>{option.label}</option>)}
          </select>
        </label>
        {opening === 'browser' && <p>Use the Safari extension in the profile where you signed in.
          {' '}<Link to={browserExtensionPath}>Download Browser Extension</Link>
        </p>}
      </div>}
      {operation.error && <p role="alert" className="error">{operation.error.message}</p>}
      {removal.error && <p role="alert" className="error">{removal.error.message}</p>}
      {confirmRemove && <p role="status">Delete {item.title}?</p>}
      <footer className="organization-footer">
        {remove && <button type="button" className="secondary danger" onClick={() => {
          if (confirmRemove) removal.mutate()
          else setConfirmRemove(true)
        }} disabled={busy}><Trash2 size={16} aria-hidden="true" />{confirmRemove ? 'Confirm delete' : 'Delete'}</button>}
        {unsubscribe && <button type="button" className="secondary danger" onClick={unsubscribe} disabled={busy}>Unsubscribe</button>}
        <button type="submit" className="primary" disabled={busy}>Save changes</button>
      </footer>
    </form>}
  </OrganizationDialog>
}

function EditOrganization({ kind, target, folders, close, created }: {
  kind: Section, target: EditorTarget, folders: FolderRow[], close: () => void, created?: (folder: FolderRow) => void,
}) {
  const [name, setName] = useState(target.row?.name ?? '')
  const [parent, setParent] = useState(target.type === 'folder' ? target.row?.parent_id ?? '' : '')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const invalidTag = target.type === 'tag' && /\s/u.test(name)
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  const location = useLocation()
  const operation = useMutation({
    mutationFn: async (remove: boolean) => {
      const id = target.row?.id
      if (target.type === 'folder') {
        const body = { name, parent_id: parent || null }
        const result = id
          ? remove ? await api.DELETE('/api/organization/{kind}/folders/{folder_id}', { params: { path: { kind, folder_id: id } } })
            : await api.PUT('/api/organization/{kind}/folders/{folder_id}', { params: { path: { kind, folder_id: id } }, body })
          : await api.POST('/api/organization/{kind}/folders', { params: { path: { kind } }, body })
        if (!result.response.ok) throw requestError(result.error, 'The folder could not be updated.')
        return { remove, folder: !remove && 'data' in result ? result.data : undefined }
      } else {
        const body = { name }
        const result = id
          ? remove ? await api.DELETE('/api/organization/{kind}/tags/{tag_id}', { params: { path: { kind, tag_id: id } } })
            : await api.PUT('/api/organization/{kind}/tags/{tag_id}', { params: { path: { kind, tag_id: id } }, body })
          : await api.POST('/api/organization/{kind}/tags', { params: { path: { kind } }, body })
        if (!result.response.ok) throw requestError(result.error, 'The tag could not be updated.')
      }
      return { remove }
    },
    onSuccess: async ({ remove, folder }) => {
      if (remove && target.row && location.pathname === `/${kind}` && params.has(target.type, target.row.id)) {
        const next = new URLSearchParams(params)
        next.delete(target.type, target.row.id)
        setParams(next, { replace: true })
      }
      const keys = itemQueryKeys[kind].map(key => [key])
      await Promise.all([['organization', kind], ...keys].map(queryKey => client.invalidateQueries({ queryKey })))
      if (folder) created?.(folder)
      close()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    event.stopPropagation()
    if (!invalidTag && !operation.isPending) operation.mutate(false)
  }

  const title = `${target.row ? 'Edit' : 'New'} ${target.type}`
  return <OrganizationDialog heading={title} busy={operation.isPending} close={close}>
    <form onSubmit={submit}>
      <label>Name<input autoFocus required maxLength={80} value={name} aria-invalid={invalidTag || undefined}
        onChange={event => setName(event.target.value)} /></label>
      {invalidTag && <p className="error" role="alert">Tag names cannot contain spaces.</p>}
      {target.type === 'folder' && <FolderSelect label="Parent folder" rootLabel="Top level"
        folders={folders} value={parent} setValue={setParent} exclude={target.row?.id} />}
      {confirmDelete && <p className="notice" role="status">
        {target.type === 'tag' ? 'Deleting this tag removes it from every item.' : 'Delete this folder? Only empty folders can be deleted.'}
      </p>}
      {operation.error && <p role="alert" className="error">{operation.error.message}</p>}
      <footer className="organization-footer">
        {target.row && <button className="secondary danger" type="button" disabled={operation.isPending} onClick={() => {
          if (confirmDelete) operation.mutate(true)
          else setConfirmDelete(true)
        }}><Trash2 size={16} aria-hidden="true" />{confirmDelete ? 'Confirm delete' : `Delete ${target.type}`}</button>}
        <button className="primary" type="submit" disabled={operation.isPending || invalidTag}>{target.row ? 'Save changes' : 'Create'}</button>
      </footer>
    </form>
  </OrganizationDialog>
}

function FolderBranch({ folder, groups, selected, link, close }: {
  folder: FolderRow, groups: Map<string | null, FolderRow[]>, selected: string | null,
  link: (id: string) => string, close: () => void,
}) {
  const [open, setOpen] = useState(true)
  const children = groups.get(folder.id)
  return <li>
    <div className="organization-nav-row">
      <Link data-item-folder={folder.id} to={link(folder.id)} title={folder.name} onClick={close} aria-current={selected === folder.id ? 'page' : undefined}>
        <Folder size={15} aria-hidden="true" /><span>{folder.name}</span>
      </Link>
      {!!children?.length && <button className="nav-icon-button branch-toggle" type="button" aria-expanded={open}
        aria-label={`${open ? 'Collapse' : 'Expand'} ${folder.name}`} onClick={() => setOpen(!open)}>
        <ChevronDown size={14} />
      </button>}
    </div>
    {open && !!children?.length && <ul className="folder-children">{children.map(child =>
      <FolderBranch key={child.id} folder={child} groups={groups} selected={selected} link={link} close={close} />)}</ul>}
  </li>
}

type ToolbarActionProps = { label: string, Icon: LucideIcon } &
  ({ href: string } | { onClick: () => void, disabled?: boolean })

export function ToolbarAction({ label, Icon, ...action }: ToolbarActionProps) {
  const [dismissed, setDismissed] = useState(false)
  const icon = <Icon size={17} aria-hidden="true" />

  return <span className="toolbar-action" data-tooltip-dismissed={dismissed}
    onPointerEnter={() => setDismissed(false)} onFocus={() => setDismissed(false)}
    onKeyDown={event => { if (event.key === 'Escape') setDismissed(true) }}>
    {'href' in action
      ? <a className="secondary" href={action.href} download aria-label={label}>{icon}</a>
      : <button className="secondary" type="button" disabled={action.disabled} aria-label={label}
          onClick={action.onClick}>{icon}</button>}
    <span className="toolbar-tooltip" aria-hidden="true">{label}</span>
  </span>
}

function ManageTags({ tags, close, edit, create }: {
  tags: TagRow[], close: () => void, edit: (tag: TagRow) => void, create: () => void,
}) {
  return <OrganizationDialog heading="Manage tags" close={close}>
    {tags.length ? <ul className="manage-tags-list">
      {tags.map(tag => <li key={tag.id}>
        <button className="secondary" type="button" aria-label={`Edit tag ${tag.name}`} onClick={() => edit(tag)}>
          <TagName name={tag.name} /><Pencil size={15} aria-hidden="true" />
        </button>
      </li>)}
    </ul> : <p className="organization-item-title">No tags yet.</p>}
    <footer>
      <button className="primary" type="button" onClick={create}><Plus size={16} aria-hidden="true" />New Tag</button>
    </footer>
  </OrganizationDialog>
}

function MoreActions({ children, label }: { children: ReactNode, label: string }) {
  const [open, setOpen] = useState(false)
  const group = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    function dismiss(event: Event) {
      if (event.target instanceof Node && !group.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('focusin', dismiss)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('focusin', dismiss)
    }
  }, [open])

  return <div className="feed-actions-menu" ref={group} onKeyDown={event => {
    if (open && event.key === 'Escape') {
      setOpen(false)
      trigger.current?.focus()
    }
  }}>
    <button type="button" className="secondary" ref={trigger} aria-expanded={open}
      aria-label={label} onClick={() => setOpen(!open)}>
      <Ellipsis size={19} aria-hidden="true" />
    </button>
    <div onClick={() => setOpen(false)}>{children}</div>
  </div>
}

export function OrganizationActions({ kind }: { kind: Section }) {
  const { data } = useOrganization(kind)
  const [editing, setEditing] = useState<EditorTarget>()
  const [importOpen, setImportOpen] = useState(false)
  const [manageTags, setManageTags] = useState(false)

  const actions = (
    <div className="overview-actions" role="group" aria-label={`${sectionLabels[kind].title} actions`}>
      <ToolbarAction label="New Folder" Icon={FolderPlus} disabled={!data} onClick={() => setEditing({ type: 'folder' })} />
      <ToolbarAction label="Manage tags" Icon={Tags} disabled={!data} onClick={() => setManageTags(true)} />
      {kind !== 'read-later' && <>
        <ToolbarAction label={kind === 'bookmarks' ? 'Import bookmarks' : 'Import OPML'} Icon={Upload}
          onClick={() => setImportOpen(true)} />
        <ToolbarAction label={kind === 'bookmarks' ? 'Export bookmarks' : 'Export OPML'} Icon={Download}
          href={`/api/interchange/${kind}/export`} />
      </>}
    </div>
  )
  return <>
    {kind === 'read-later' ? actions : <MoreActions label={kind === 'feeds' ? 'More subscription actions' : 'More bookmark actions'}>
      {actions}
    </MoreActions>}
    {importOpen && kind !== 'read-later' && <ImportDialog kind={kind} dismiss={() => setImportOpen(false)} />}
    {manageTags && !editing && data && <ManageTags tags={data.tags} close={() => setManageTags(false)}
      edit={row => setEditing({ type: 'tag', row })} create={() => setEditing({ type: 'tag' })} />}
    {editing && data && <EditOrganization kind={kind} target={editing} folders={data.folders} close={() => setEditing(undefined)} />}
  </>
}

export function OrganizationSection({ kind, close, refresh, feedback }: {
  kind: Section, close: () => void, refresh?: ReactNode, feedback?: ReactNode,
}) {
  const { data, error } = useOrganization(kind)
  const location = useLocation()
  const navigate = useNavigate()
  const inSection = location.pathname === `/${kind}`
  const current = inSection ? location.search : ''
  const params = new URLSearchParams(current)
  const tags = selectedTagIds(params)
  const groups = folderGroups(data?.folders ?? [])
  const { title: label, item: singular, all, Icon } = sectionLabels[kind]
  const hasHistory = kind === 'feeds' || kind === 'read-later'
  const recent = hasHistory && params.get('list') === 'recent'
  const unfiled = kind === 'bookmarks' && params.get('list') === 'unfiled'
  const progress = kind === 'read-later' && params.get('list') === 'in-progress'
  const archive = kind === 'read-later' && params.get('list') === 'archive'
  const atRoot = inSection && !recent && !unfiled && !progress && !archive && !['folder', 'tag', 'source', 'article'].some(key => params.has(key))

  function filterParams() {
    const next = new URLSearchParams(current)
    for (const key of ['article', 'view', 'placement']) next.delete(key)
    return next
  }

  function folderLink(id: string) {
    const next = filterParams()
    next.set('folder', id)
    next.delete('source')
    for (const key of ['list', 'articles']) next.delete(key)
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

  function toggleTag(id: string) {
    const next = filterParams()
    if (archive) next.delete('list')
    if (tags.includes(id)) next.delete('tag', id)
    else next.append('tag', id)
    next.delete('source')
    if (kind === 'feeds') {
      if (!recent) next.delete('list')
      next.delete('articles')
    }
    close()
    navigate({ pathname: `/${kind}`, search: next.toString() })
  }

  return <section className="nav-section" aria-labelledby={`${kind}-nav-title`}>
    <header className="nav-section-heading">
      <h2 id={`${kind}-nav-title`}>
        <Link data-item-folder={kind === 'read-later' ? '' : undefined} className="section-title-link" to={`/${kind}`} onClick={close} title={all}
          aria-current={atRoot ? 'page' : undefined}>
          <Icon size={15} aria-hidden="true" /><span>{kind === 'read-later' ? label : all}</span>
        </Link>
      </h2>
      {refresh && <div className="sidebar-header-actions">{refresh}</div>}
    </header>
    {feedback}
    <nav className="sidebar-tree" aria-label={`${label} navigation`}>
    {error && <p className="error sidebar-error" role="alert">{error.message}</p>}
    {kind === 'bookmarks' && <Link data-item-folder="" className="sidebar-unfiled" to="/bookmarks?list=unfiled" onClick={close}
      aria-current={unfiled ? 'page' : undefined}><Inbox size={15} aria-hidden="true" />Unfiled</Link>}
    {kind === 'read-later' && <Link className="sidebar-unfiled" to="/read-later?list=in-progress" onClick={close}
      aria-current={progress ? 'page' : undefined}><CircleDot size={15} aria-hidden="true" />In Progress</Link>}
    {!!groups.get(null)?.length && <ul className="sidebar-folders" aria-label={`${singular} folders`}>
      {groups.get(null)?.map(folder => <FolderBranch key={folder.id} folder={folder} groups={groups}
        selected={params.get('folder')} link={folderLink} close={close} />)}
    </ul>}
    {!!data?.tags.length && <details className="sidebar-tags" open>
      <summary><Hash size={16} aria-hidden="true" />Tags<ChevronDown size={14} aria-hidden="true" /></summary>
      <ul>
        {data.tags.map(tag => <li key={tag.id}>
          <button className="tag-filter" type="button" title={tag.name}
            aria-pressed={tags.includes(tag.id)} onClick={() => toggleTag(tag.id)}>
            <Hash size={14} aria-hidden="true" /><span>{tag.name}</span>
          </button>
        </li>)}
      </ul>
    </details>}
    {kind === 'read-later' && <Link className="sidebar-recent" to="/read-later?list=archive" onClick={close}
      aria-current={archive ? 'page' : undefined}><Archive size={15} aria-hidden="true" />Archive</Link>}
    {hasHistory && <Link className="sidebar-recent" to={`/${kind}?list=recent`} onClick={close}
      aria-current={recent ? 'page' : undefined}><History size={15} aria-hidden="true" />Recently viewed</Link>}
    </nav>
  </section>
}

export function OrganizationHeading({ kind, folder, title, showFolderEdit = true }: {
  kind: Section, folder?: FolderRow, title: string, showFolderEdit?: boolean,
}) {
  const { data } = useOrganization(kind)
  const [params] = useSearchParams()
  const parent = folder?.parent_id ? data?.folders.find(row => row.id === folder.parent_id) : undefined
  const next = new URLSearchParams(params)
  for (const key of ['article', 'view', 'placement', 'source', 'list', 'articles']) next.delete(key)
  if (parent) next.set('folder', parent.id)
  else {
    next.delete('folder')
    if (kind === 'read-later') next.delete('collection')
  }
  const destination = next.toString() ? `/${kind}?${next}` : `/${kind}`
  const upLabel = `Up to ${parent?.name ?? sectionLabels[kind].all}`
  return <>
    {folder && <Link to={destination} className="secondary toolbar-folder-edit" aria-label={upLabel} title={upLabel}>
      <ArrowUp size={17} aria-hidden="true" />
    </Link>}
    <h1 className="workspace-title" title={title}>{title}</h1>
    {folder && showFolderEdit && <FolderEditButton key={folder.id} kind={kind} folder={folder} />}
  </>
}

export function FolderEditButton({ kind, folder }: { kind: Section, folder: FolderRow }) {
  const [editing, setEditing] = useState(false)
  const { data } = useOrganization(kind)
  const label = `Edit folder ${folder.name}`
  return <>
    <button type="button" className="secondary toolbar-folder-edit" aria-label={label} title={label}
      onClick={() => setEditing(true)}><Pencil size={16} aria-hidden="true" /></button>
    {editing && data && <EditOrganization kind={kind} target={{ type: 'folder', row: folder }}
      folders={data.folders} close={() => setEditing(false)} />}
  </>
}

export function ActiveOrganizationFilters({ kind, toggles = [] }: {
  kind: Section, toggles?: readonly { param: string, label: string, Icon: LucideIcon, value?: string }[],
}) {
  const { data } = useOrganization(kind)
  const [params, setParams] = useSearchParams()
  const tags = selectedTagIds(params)
  const active = toggles.filter(toggle => params.get(toggle.param) === (toggle.value ?? '1'))
  if (!active.length && !tags.length) return null

  function clear(param: string, value?: string) {
    const next = new URLSearchParams(params)
    next.delete(param, value)
    setParams(next)
  }

  return <div className="organization-filters" aria-label="Active filters">
    {active.map(({ param, label, Icon }) =>
      <button key={param} type="button" title={`Clear ${label} filter`} aria-label={`Clear ${label} filter`}
        className="filter-chip" onClick={() => clear(param)}>
        <Icon size={14} aria-hidden="true" />{label}<X size={14} aria-hidden="true" />
      </button>)}
    {tags.map(id => {
      const name = data?.tags.find(row => row.id === id)?.name ?? 'Tag'
      return <button key={id} type="button" title="Clear tag filter" aria-label={`Clear tag filter: ${name}`}
        className="filter-chip" onClick={() => clear('tag', id)}>
        <Hash size={14} aria-hidden="true" />{name}<X size={14} aria-hidden="true" />
      </button>
    })}
  </div>
}

export function OrganizationLabels({ kind, item, showFolder = true }: {
  kind: Section, showFolder?: boolean, item: { folder_id?: string | null, tag_ids?: string[] },
}) {
  const { data } = useOrganization(kind)
  const [params] = useSearchParams()
  const folder = !showFolder || params.has('folder') ? undefined : data?.folders.find(row => row.id === item.folder_id)
  const tags = data?.tags.filter(row => item.tag_ids?.includes(row.id)) ?? []
  if (!folder && !tags.length) return null

  return <ul className="organization-labels" aria-label="Folder and tags">
    {folder && <li><Folder size={13} />{folder.name}</li>}
    {tags.map(tag => <li key={tag.id}><Hash size={13} aria-hidden="true" />{tag.name}</li>)}
  </ul>
}
