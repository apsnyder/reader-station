import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, requestError } from './client'
import type { components } from './api-schema'

type Article = components['schemas']['FeedArticle']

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
  return useMutation({
    mutationFn: async ({ id, read }: { id: string, read: boolean }) => {
      const result = await api.PUT('/api/feed-items/{item_id}/read', {
        params: { path: { item_id: id } }, body: { read }, keepalive: true,
      })
      if (!result.response.ok) throw requestError(result.error, 'Read status could not be saved.')
    },
    onSuccess: (_, { id, read }) => {
      client.setQueriesData<Article>({ queryKey: ['feed-article', id] }, row => row && { ...row, read })
      void client.invalidateQueries({ queryKey: ['feed-page'] })
      void client.invalidateQueries({ queryKey: ['feed-new-count'] })
      void client.invalidateQueries({ queryKey: ['feed-article', id], refetchType: 'none' })
    },
  })
}
