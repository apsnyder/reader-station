import type { ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bookmark, Check, LibraryBig } from 'lucide-react'
import { useNavigate } from 'react-router'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { useActionFeedback } from './action-context'
import { removeOffline } from './library-offline'
import { useReaderMenu } from './reader-formatting'

type FeedItem = components['schemas']['FeedItemView']
type BookmarkRow = components['schemas']['BookmarkRow']
type LibraryRow = components['schemas']['LibraryRow']
type Destination = 'library' | 'bookmarks'

function useToggleBookmark() {
  const { saved, removed, notify } = useActionFeedback()
  return async function toggleBookmark(url: string, title: string, bookmark_id?: string | null) {
    if (bookmark_id) {
      const params = { path: { bookmark_id } }
      const previous = await api.GET('/api/bookmarks/{bookmark_id}', { params })
      if (!previous.data && previous.response.status !== 404) throw requestError(previous.error, 'Could not read the bookmark.')
      const result = await api.DELETE('/api/bookmarks/{bookmark_id}', { params })
      if (!result.response.ok && result.response.status !== 404) throw requestError(result.error, 'Could not remove the bookmark.')
      removed(bookmark_id)
      if (result.response.ok && previous.data) {
        const { title, url, folder_id, tag_ids, notes } = previous.data
        notify({ message: 'Bookmark removed.', undo: async () => {
          const restored = await api.POST('/api/bookmarks', { body: { title, url, notes, organization: { folder_id, tag_ids }, organize_if_new: true } })
          if (!restored.data) throw requestError(restored.error, 'Could not restore the bookmark.')
        } })
      }
      return null
    }
    const result = await api.POST('/api/bookmarks', { body: { url, title: title.slice(0, 300) } })
    if (!result.data) throw requestError(result.error, 'Could not save the bookmark.')
    if (result.data.created) saved(result.data)
    else notify({ message: 'Already in Bookmarks.' })
    return result.data.bookmark.id
  }
}

export function LibraryBookmark({ item }: { item: LibraryRow }) {
  const client = useQueryClient()
  const { original_url: url, title, bookmark_id: bookmarkId } = item
  const toggleBookmark = useToggleBookmark()
  const toggle = useMutation({
    mutationFn: (link: string) => toggleBookmark(link, title, bookmarkId),
    onSuccess: id => {
      client.setQueryData<components['schemas']['LibraryDetailView']>(['library', item.id], detail =>
        detail && { ...detail, bookmark_id: id })
      for (const list of ['tree', 'recent']) {
        client.setQueriesData<{ items: LibraryRow[], offline: boolean }>({ queryKey: ['library', list] }, data =>
          data && { ...data, items: data.items.map(row => row.original_url === url ? { ...row, bookmark_id: id } : row) })
      }
      void client.invalidateQueries({ queryKey: ['bookmarks'] })
      void client.invalidateQueries({ queryKey: ['feed-recommendations'] })
      void client.invalidateQueries({ queryKey: ['article-saves'] })
    },
    onSettled: () => { void client.invalidateQueries({ queryKey: ['library'] }) },
  })
  if (!url) return null
  const label = bookmarkId ? 'Remove from Bookmarks' : 'Save to Bookmarks'
  return <>
    {toggle.error && <span className="error" role="alert">{toggle.error.message}</span>}
    <button className="icon-button library-bookmark" type="button" title={label} aria-label={`${label}: ${title}`}
      aria-pressed={!!bookmarkId} disabled={toggle.isPending} onClick={() => toggle.mutate(url)}>
      <Bookmark size={17} fill={bookmarkId ? 'currentColor' : 'none'} aria-hidden="true" />
    </button>
  </>
}

function BookmarkMenu({ active, children }: { active: boolean, children: ReactNode }) {
  const { menu, button } = useReaderMenu()
  return <details className="reader-bookmark" ref={menu}>
    <summary className="icon-button" ref={button} title="Bookmark" aria-label="Bookmark" data-active={active}>
      <Bookmark size={19} fill={active ? 'currentColor' : 'none'} aria-hidden="true" />
    </summary>
    <div className="article-opening-menu">{children}</div>
  </details>
}

async function saveArticle(item: FeedItem, restore?: components['schemas']['SavedArticleState']) {
  const result = await api.POST('/api/library/feed', { body: { item_id: item.id, subscription_id: item.subscription_id, restore } })
  if (!result.data) throw requestError(result.error, 'Could not save to Read Later.')
  return { saved: result.data, response: result.response }
}

function useArticleToggle(item: FeedItem, libraryId?: string | null, bookmarkId?: string | null) {
  const client = useQueryClient()
  const feedback = useActionFeedback()
  const toggleBookmark = useToggleBookmark()
  return useMutation({
    mutationFn: async (destination: Destination) => {
      if (destination === 'bookmarks') {
        if (item.original_url) await toggleBookmark(item.original_url, item.title, bookmarkId)
      } else if (libraryId) {
        const params = { path: { item_id: libraryId } }
        const previous = await api.GET('/api/library/{item_id}/edit', { params })
        if (!previous.data && previous.response.status !== 404) throw requestError(previous.error, 'Could not read the saved article.')
        const result = await api.DELETE('/api/library/{item_id}', { params })
        if (!result.response.ok && result.response.status !== 404) throw requestError(result.error, 'Could not remove from Read Later.')
        if (result.response.ok && previous.data) {
          const { folder_id, tag_ids, location, archived, reading_state, notes, title, title_edited } = previous.data
          feedback.notify({ message: 'Removed from Read Later.', undo: async () => {
            await saveArticle(item, { folder_id, tag_ids, archived, reading_state, notes,
              custom_title: title_edited ? title : null, location: location?.kind === 'article' ? location : null })
          } })
        }
        await removeOffline(libraryId).catch(() => undefined)
      } else {
        const { saved, response } = await saveArticle(item)
        feedback.addedToLibrary(saved, response)
      }
    },
    onSettled: async (_, error, destination) => {
      if (!error) {
        void client.invalidateQueries({ queryKey: ['bookmarks'] })
        void client.invalidateQueries({ queryKey: [destination === 'library' ? 'library' : 'feed-recommendations'] })
      }
      if (destination === 'library') await client.invalidateQueries({ queryKey: ['feed-page'] })
      await client.invalidateQueries({ queryKey: ['article-saves', item.id] })
    },
  })
}

export function ArticleReadLater({ item, libraryId }: { item: FeedItem, libraryId?: string }) {
  const toggle = useArticleToggle(item, libraryId)
  const feedback = useActionFeedback()
  const label = libraryId ? 'Remove from Read Later' : 'Save to Read Later'
  return <button className="icon-button" type="button" title={label} aria-label={label}
    aria-pressed={!!libraryId} disabled={toggle.isPending}
    onClick={() => toggle.mutate('library', { onError: error => feedback.notify({ message: error.message }) })}>
    <LibraryBig size={17} aria-hidden="true" />
  </button>
}

export function ArticleSaveActions({ item, toolbar = false }: { item: FeedItem, toolbar?: boolean }) {
  const saves = useQuery({
    queryKey: ['article-saves', item.id],
    queryFn: async ({ signal }) => {
      const result = await api.GET('/api/library/feed/{item_id}/saves', { params: { path: { item_id: item.id } }, signal })
      if (!result.data) throw requestError(result.error, 'Could not check saved items.')
      return result.data
    },
  })
  const toggle = useArticleToggle(item, saves.data?.library_id, saves.data?.bookmark_id)
  const later = !!saves.data?.library_id
  const bookmarked = !!item.original_url && !!saves.data?.bookmark_id
  const disabled = !saves.data || saves.isError || saves.isFetching || toggle.isPending
  const laterLabel = later ? 'Remove from Read Later' : 'Save to Read Later'
  const error = saves.error ?? toggle.error
  const errorNotice = error && <p role="alert" className="error">{error.message}
    {saves.error && <button type="button" onClick={() => void saves.refetch()}>Retry</button>}
  </p>
  if (toolbar && !item.original_url) {
    return <div className="reader-read-later">
      <button className="icon-button" type="button" title={laterLabel} aria-label={laterLabel}
        disabled={disabled} aria-pressed={later} data-active={later} onClick={() => toggle.mutate('library')}>
        <LibraryBig size={19} aria-hidden="true" />
      </button>
      {errorNotice && <div className="article-opening-menu article-save-actions">{errorNotice}</div>}
    </div>
  }
  const actions = <div className="article-save-actions" role="group" aria-label="Save article">
    {toolbar && <button type="button" disabled={disabled} aria-pressed={later} title={laterLabel}
      onClick={() => toggle.mutate('library')}>
      <LibraryBig size={16} aria-hidden="true" />Read Later{later && <Check size={16} aria-hidden="true" />}
    </button>}
    {item.original_url && <button type="button" disabled={disabled} aria-pressed={bookmarked} title={bookmarked ? 'Remove from Bookmarks' : 'Save to Bookmarks'}
      onClick={() => toggle.mutate('bookmarks')}>
      <Bookmark size={16} aria-hidden="true" />Save to Bookmarks{bookmarked && <Check size={16} aria-hidden="true" />}
    </button>}
    {errorNotice}
  </div>
  return toolbar ? <BookmarkMenu active={later || bookmarked}>{actions}</BookmarkMenu> : actions
}

export function BookmarkReadLater({ bookmark }: { bookmark: BookmarkRow }) {
  const client = useQueryClient()
  const feedback = useActionFeedback()
  const navigate = useNavigate()
  const save = useMutation({
    mutationFn: async () => {
      const result = await api.POST('/api/library/bookmark/{bookmark_id}', { params: { path: { bookmark_id: bookmark.id } } })
      if (!result.data) throw requestError(result.error, 'Could not save to Read Later.')
      feedback.addedToLibrary(result.data, result.response)
      return result.data
    },
    onSuccess: saved => {
      client.setQueriesData<BookmarkRow[]>({ queryKey: ['bookmarks', 'tree'] }, rows => rows?.map(row =>
        row.url === bookmark.url ? { ...row, library_id: saved.id } : row))
      void client.invalidateQueries({ queryKey: ['library'] })
      void client.invalidateQueries({ queryKey: ['article-saves'] })
      void client.invalidateQueries({ queryKey: ['bookmarks'] })
    },
  })
  const id = bookmark.library_id
  const label = id ? 'Open in Read Later' : 'Save to Read Later'
  return <>
    {save.error && <span className="error" role="alert">{save.error.message}</span>}
    <button className="icon-button bookmark-read-later" type="button" title={label} aria-label={`${label}: ${bookmark.title}`}
      data-active={!!id} disabled={save.isPending} onClick={() => id ? navigate(`/read-later/${id}`) : save.mutate()}>
      <LibraryBig size={17} aria-hidden="true" />
    </button>
  </>
}
