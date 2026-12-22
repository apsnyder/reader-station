import { useQueryClient } from '@tanstack/react-query'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { useActionFeedback } from './action-context'
import { rememberLibraryState } from './library-offline'

type StateAction = components['schemas']['LibraryAction']['action']
const stateMessages = {
  start: 'Added to In Progress.', remove: 'Removed from In Progress.', complete: 'Marked complete.',
  archive: 'Item archived.', restore: 'Restored from Archive.', reset: 'Marked unopened.',
}

export function useLibraryState(id: string) {
  const client = useQueryClient()
  const { notify } = useActionFeedback()
  async function update(action: StateAction) {
    const result = await api.PUT('/api/library/{item_id}/state', { params: { path: { item_id: id } }, body: { action } })
    if (!result.data) throw requestError(result.error, 'Could not update the saved item.')
    const updated = result.data
    void rememberLibraryState(updated).catch(() => undefined)
    client.setQueryData<components['schemas']['LibraryDetailView']>(['library', id], current => current && { ...current, ...updated })
  }

  function confirm(action: StateAction, reverse: StateAction) {
    notify({ message: stateMessages[action], undo: () => update(reverse) })
  }

  return { update, confirm }
}
