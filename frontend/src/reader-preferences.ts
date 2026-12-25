import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, requestError } from './client'
import { device } from './display-preferences'
import type { components } from './api-schema'

type Preferences = components['schemas']['ReaderPreferences']
type PreferenceChanges = components['schemas']['ReaderPreferencesPatch']

const queryKey = ['reader-preferences', device]
export const defaultReaderPreferences: Preferences = { theme: null, font_size: 18 }
export const readerFontSizes = Array.from({ length: 19 }, (_, index) => 14 + index)

export function useReaderPreferences(enabled = true) {
  return useQuery({
    queryKey,
    enabled,
    refetchOnMount: 'always',
    queryFn: async () => {
      const result = await api.GET('/api/reader/preferences', { params: { query: { device } } })
      if (!result.data) throw requestError(result.error, 'Could not load Reader preferences.')
      return result.data
    },
  })
}

export function useSaveReaderPreferences() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (change: PreferenceChanges) => {
      await client.cancelQueries({ queryKey })
      const result = await api.PATCH('/api/reader/preferences', { params: { query: { device } }, body: change })
      if (!result.data) throw requestError(result.error, 'Could not save Reader preferences.')
      return result.data
    },
    onSuccess: result => client.setQueryData(queryKey, result),
  })
}
