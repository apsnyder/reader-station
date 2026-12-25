import { useMutation, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { api, requestError } from './client'
import type { components, paths } from './api-schema'
import { useActionFeedback } from './action-context'

type Article = components['schemas']['FeedArticle']
export const unreadCountsKey = ['subscriptions', 'unread-counts']
export type MarkAllQuery = paths['/api/feed-items/mark-all-read']['put']['parameters']['query']

function refreshReadStatus(client: QueryClient) {
  void client.invalidateQueries({ queryKey: unreadCountsKey })
  void client.invalidateQueries({ queryKey: ['feed-new-count'] })
  return client.invalidateQueries({ queryKey: ['feed-page'] })
}

export function useMarkAllRead() {
  const client = useQueryClient()
  const { notify } = useActionFeedback()
  function refresh() {
    refreshReadStatus(client)
    void client.invalidateQueries({ queryKey: ['feed-article'] })
  }
  return useMutation({
    mutationFn: async (query: MarkAllQuery) => {
      const result = await api.PUT('/api/feed-items/mark-all-read', { params: { query } })
      if (!result.data) throw requestError(result.error, 'Articles could not be marked as read.')
      return result.data
    },
    onSettled: refresh,
    onError: error => notify({ message: error.message }),
    onSuccess: ({ batch_id, count }) => {
      if (!count) return notify({ message: 'No unread articles matched.' })
      notify({
        message: `Marked ${count} ${count === 1 ? 'article' : 'articles'} as read`,
        undo: async () => {
          const result = await api.DELETE('/api/feed-items/read-batches/{batch_id}', { params: { path: { batch_id } } })
          if (!result.response.ok) throw requestError(result.error, 'Could not undo Mark All as Read.')
          refresh()
        },
      })
    },
  })
}

export function useRecordFeedView() {
  const client = useQueryClient()
  return useMutation({
    scope: { id: 'feed-views' },
    mutationFn: async (item_id: string) => {
      const result = await api.PUT('/api/feed-items/{item_id}/viewed', {
        params: { path: { item_id } }, keepalive: true,
      })
      if (!result.response.ok) throw requestError(result.error, 'Could not update recently viewed articles.')
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['feed-page', { recent: true }] })
    },
  })
}

export function useFeedReadStatus() {
  const client = useQueryClient()
  const { notify } = useActionFeedback()
  async function update(id: string, read: boolean) {
    const result = await api.PUT('/api/feed-items/{item_id}/read', {
      params: { path: { item_id: id } }, body: { read }, keepalive: true,
    })
    if (!result.response.ok) throw requestError(result.error, 'Read status could not be saved.')
    client.setQueriesData<Article>({ queryKey: ['feed-article', id] }, row => row && { ...row, read })
    void client.invalidateQueries({ queryKey: ['feed-article', id], refetchType: 'none' })
    await refreshReadStatus(client)
  }
  return useMutation({
    mutationFn: ({ id, read }: { id: string, read: boolean, manual?: boolean }) => update(id, read),
    onSuccess: (_, { id, read, manual }) => {
      if (manual) notify({ message: read ? 'Marked as read.' : 'Marked as unread.', undo: () => update(id, !read) })
    },
    onError: (error, { manual }) => {
      if (manual) notify({ message: error.message })
    },
  })
}
