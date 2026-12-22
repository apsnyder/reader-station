import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUpRight } from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { savedTimeZone } from './display-time-zones'
import { formatBytes } from './format-bytes'
import { useLibraryState } from './library-state'
import { hasOffline } from './library-offline'
import { OrganizationDialog, OrganizeItem } from './organization'

type EditView = components['schemas']['LibraryEditView']

function downloadStatus(item: EditView, downloaded: boolean) {
  if (downloaded) return 'Saved offline'
  if (item.status === 'pending') return 'Fetching copy…'
  if (item.status === 'unavailable') return 'Original site only'
  return 'Not downloaded'
}

function ItemURL({ url }: { url: string }) {
  return <div className="saved-item-url">
    <span>URL</span>
    <a href={url} title={url} target="_blank" rel="noopener noreferrer">
      <span>{url}</span><ArrowUpRight size={14} aria-hidden="true" />
    </a>
  </div>
}

function DateAdded({ value }: { value: string }) {
  const zone = savedTimeZone()
  const date = new Date(value).toLocaleDateString(undefined, {
    dateStyle: 'medium', timeZone: zone === 'auto' ? undefined : zone,
  })
  return <div><dt>Date added</dt><dd><time dateTime={value}>{date}</time></dd></div>
}

function SavedItemDetails({ item, downloaded }: { item: EditView, downloaded: boolean }) {
  const size = item.size_bytes === null ? item.status === 'pending' ? 'Pending' : 'Unavailable' : formatBytes(item.size_bytes)
  return <>
    {item.original_url && <ItemURL url={item.original_url} />}
    <dl className="saved-item-details library-details">
      <DateAdded value={item.created_at} />
      <div><dt>{item.kind === 'article' ? 'Text size' : 'File size'}</dt><dd>{size}</dd></div>
      <div><dt>Download status</dt><dd>{downloadStatus(item, downloaded)}</dd></div>
      <div><dt>Format</dt><dd>{item.kind === 'article' ? 'Article' : item.kind.toUpperCase()}</dd></div>
    </dl>
  </>
}

type InfoProps = {
  kind: 'bookmarks' | 'read-later',
  id: string, close: () => void, saved: () => void, remove?: () => Promise<void>,
}

export function ItemInfo({ kind, id, close, saved, remove }: InfoProps) {
  const client = useQueryClient()
  const { update } = useLibraryState(id)
  const [archiveChange, setArchiveChange] = useState<boolean>()
  const savedInDialog = useRef(false)
  const details = useQuery({
    // Refreshing the list after deletion must not refetch the removed item.
    queryKey: ['item-info', kind, id],
    queryFn: async ({ signal }) => {
      if (kind === 'bookmarks') {
        const result = await api.GET('/api/bookmarks/{bookmark_id}', { params: { path: { bookmark_id: id } }, signal })
        if (!result.data) throw requestError(result.error, 'Could not load the bookmark.')
        return { item: result.data, downloaded: false }
      }
      const [result, downloaded] = await Promise.all([
        api.GET('/api/library/{item_id}/edit', { params: { path: { item_id: id } }, signal }),
        hasOffline(id),
      ])
      if (!result.data) throw requestError(result.error, 'Could not load the saved item.')
      return { item: result.data, downloaded }
    },
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchInterval: query => {
      const item = query.state.data?.item
      return item && 'status' in item && item.status === 'pending' ? 1800 : false
    },
  })
  const undo = useMutation({
    scope: { id: 'library-views' },
    mutationFn: update,
    onSuccess: async () => {
      await Promise.all([details.refetch(), client.invalidateQueries({ queryKey: ['library'] })])
      setArchiveChange(undefined)
    },
  })
  useEffect(() => {
    if (archiveChange === undefined || undo.isPending || undo.error) return
    const timer = window.setTimeout(() => setArchiveChange(undefined), 12000)
    return () => window.clearTimeout(timer)
  }, [archiveChange, undo.isPending, undo.error])
  if (!details.data) return <OrganizationDialog heading={kind === 'bookmarks' ? 'Bookmark info' : 'Saved item info'} close={close}>
    {details.error ? <p className="error" role="alert">{details.error.message}
      <button type="button" className="secondary" onClick={() => void details.refetch()}>Retry</button>
    </p> : <p role="status">Loading item details…</p>}
  </OrganizationDialog>
  const { item, downloaded } = details.data
  async function onSaved(archived?: boolean) {
    if (archived === undefined) return saved()
    // Keep the mounted form, including when it was opened from a save notification.
    savedInDialog.current = true
    await details.refetch()
    undo.reset()
    setArchiveChange(archived)
  }
  return <OrganizeItem kind={kind} item={item} rename close={() => savedInDialog.current ? saved() : close()}
    saved={onSaved} remove={remove}
    undoing={undo.isPending}
    archiveFeedback={busy => archiveChange !== undefined && <div className="info-archive-notice" role="status">
      {archiveChange ? 'Item archived.' : 'Restored from Archive.'}
      <button type="button" disabled={busy}
        onClick={() => undo.mutate(archiveChange ? 'restore' : 'archive')}>Undo</button>
      {undo.error && <span className="error" role="alert">{undo.error.message}</span>}
    </div>}
    details={'url' in item
      ? <dl className="bookmark-date-added"><DateAdded value={item.created_at} /></dl>
      : <SavedItemDetails item={item} downloaded={downloaded} />} />
}
