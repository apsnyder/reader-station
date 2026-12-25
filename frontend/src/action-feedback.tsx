import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router'
import { BookmarkCheck, Check, X } from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { removeOffline } from './library-offline'
import { Feedback, type Notice } from './action-context'
import { ItemInfo } from './item-info'
import { useMoveItem } from './item-move'
import { FolderSelect, OrganizationDialog, useOrganization } from './organization'

type Bookmark = components['schemas']['BookmarkView']
type Saved = components['schemas']['SavedBookmark']
type LibraryItem = components['schemas']['LibrarySummary']
export function ActionFeedback({ children }: { children: ReactNode }) {
  const [notice, setNotice] = useState<Notice & { key: number }>()
  const sequence = useRef(0)
  function notify(data: Notice) {
    setNotice({ ...data, key: ++sequence.current })
  }
  function removed(id: string) {
    setNotice(current => current?.bookmark?.id === id ? undefined : current)
  }
  function saved({ bookmark, created }: Saved) {
    if (!created) return
    notify({ bookmark, undo: async () => {
      const result = await api.DELETE('/api/bookmarks/{bookmark_id}', { params: { path: { bookmark_id: bookmark.id } } })
      if (!result.response.ok && result.response.status !== 404) throw requestError(result.error, 'Could not undo the bookmark.')
    } })
  }
  function addedToLibrary(item: LibraryItem, response: Response) {
    if (response.headers.get('X-Reader-Created') !== 'true') {
      notify({ message: 'Already in Read Later.' })
      return
    }
    notify({ message: 'Added to Read Later.', addedItem: item, undo: async () => {
      const result = await api.DELETE('/api/library/{item_id}', { params: { path: { item_id: item.id } } })
      if (!result.response.ok && result.response.status !== 404) throw requestError(result.error, 'Could not undo the save.')
      await removeOffline(item.id).catch(() => undefined)
    } })
  }
  return <Feedback value={{ saved, removed, addedToLibrary, notify }}>
    {children}
    {notice && <ActionNotice key={notice.key} notice={notice}
      dismiss={() => setNotice(current => current === notice ? undefined : current)} />}
  </Feedback>
}

function ActionNotice({ notice, dismiss }: { notice: Notice, dismiss: () => void }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const [hovered, setHovered] = useState(false)
  const [focused, setFocused] = useState(false)
  const [dialog, setDialog] = useState<'move' | 'edit'>()
  const undo = useMutation({
    mutationFn: async () => notice.undo?.(),
    onSuccess: () => {
      if (notice.addedItem && location.pathname === '/read-later/' + notice.addedItem.id) {
        navigate('/read-later', { replace: true })
      }
      for (const key of ['bookmarks', 'library', 'article-saves', 'feed-page', 'feed-recommendations', 'account-totals']) {
        void client.invalidateQueries({ queryKey: [key] })
      }
      dismiss()
    },
  })
  useEffect(() => {
    if (dialog || hovered || focused || undo.isPending || undo.error) return
    const timer = window.setTimeout(dismiss, 12000)
    return () => window.clearTimeout(timer)
  }, [dialog, hovered, focused, undo.isPending, undo.error, dismiss])

  const Icon = notice.bookmark ? BookmarkCheck : Check
  // A modal Reader makes the rest of the document inert, including body-level notices.
  const [host, setHost] = useState(() => document.querySelector('dialog.feed-reader[open]') ?? document.body)
  useEffect(() => {
    if (host === document.body) return
    function returnToPage() {
      setHovered(false)
      setFocused(false)
      setHost(document.body)
    }
    host.addEventListener('close', returnToPage)
    return () => host.removeEventListener('close', returnToPage)
  }, [host])
  return createPortal(<div className="action-notice" role="status" hidden={!!dialog}
      onPointerEnter={() => setHovered(true)} onPointerLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}>
      <Icon size={19} aria-hidden="true" />
      {notice.bookmark
        ? <NewBookmark bookmark={notice.bookmark} dialog={dialog} setDialog={setDialog} disabled={undo.isPending} dismiss={dismiss} />
        : <span>{notice.message}</span>}
      {(notice.bookmark || notice.addedItem) && <button className="notice-edit" type="button"
        aria-label={notice.bookmark ? 'Bookmark info' : 'Saved item info'} disabled={undo.isPending}
        onClick={() => setDialog('edit')}>Info</button>}
      {dialog === 'edit' && notice.addedItem && createPortal(<ItemInfo kind="read-later" id={notice.addedItem.id}
        close={() => setDialog(undefined)} saved={dismiss} />, document.body)}
      {notice.undo && <button type="button" disabled={undo.isPending} onClick={() => undo.mutate()}>Undo</button>}
      <button type="button" className="close-control" aria-label="Dismiss notification" onClick={dismiss}><X size={16} /></button>
      {undo.error && <span role="alert">{undo.error.message}</span>}
    </div>, host)
}

function NewBookmark({ bookmark, dialog, setDialog, disabled, dismiss }: {
  bookmark: Bookmark, dialog?: 'move' | 'edit', setDialog: (dialog?: 'move' | 'edit') => void,
  disabled: boolean, dismiss: () => void,
}) {
  const folders = useOrganization('bookmarks')
  const move = useMoveItem('bookmarks')
  const current = move.isSuccess ? move.data : bookmark.folder_id
  const destination = folders.data?.folders.find(row => row.id === current)?.name ?? (current ? 'folder' : 'Unfiled')
  const [folder, setFolder] = useState('')
  return <>
    <span>Bookmark added to <button type="button" disabled={disabled} onClick={() => {
      setFolder(current ?? '')
      setDialog('move')
    }}>{destination}</button>.</span>
    {dialog === 'edit' && createPortal(<ItemInfo kind="bookmarks" id={bookmark.id}
      close={() => setDialog()} saved={dismiss} />, document.body)}
    {dialog === 'move' && createPortal(<OrganizationDialog heading="Move bookmark" close={() => setDialog()} busy={move.isPending}>
      <p className="organization-item-title">{bookmark.title}</p>
      {folders.error && <p role="alert" className="error">{folders.error.message}</p>}
      {folders.data && <form onSubmit={event => {
        event.preventDefault()
        move.mutate({ id: bookmark.id, folder: folder || null }, { onSuccess: () => setDialog() })
      }}>
        <FolderSelect label="Folder" rootLabel="Unfiled" folders={folders.data.folders}
          value={folder} setValue={setFolder} createIn="bookmarks" disabled={move.isPending} />
        {move.error && <p className="error" role="alert">{move.error.message}</p>}
        <footer>
          <button type="button" className="secondary" disabled={move.isPending} onClick={() => setDialog()}>Cancel</button>
          <button type="submit" className="primary" disabled={move.isPending || folder === (current ?? '')}>Move</button>
        </footer>
      </form>}
    </OrganizationDialog>, document.body)}
  </>
}
