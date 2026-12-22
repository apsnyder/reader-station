import { useEffect, useRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { components } from './api-schema'
import { hasOffline, rememberPosition } from './library-offline'

type Detail = components['schemas']['LibraryDetail']
type Position = components['schemas']['PositionInput']
export type Locator = Position['location']
export type PdfLocation = Extract<Locator, { kind: 'pdf' }>
export type EpubLocation = Extract<Locator, { kind: 'epub' }>

function positionWriter(item: Detail, onError: (message: string) => void, complete: () => void) {
  const endpoint = `/api/library/${item.id}/position`
  let revision = item.position?.revision ?? 0
  type Draft = { location: Locator, at_end: boolean }
  let pending: Draft | undefined
  let offlineDraft: Draft | undefined
  let previous = JSON.stringify(item.position?.location)
  let timer: number | undefined
  let saving = false
  let stopped = false

  async function flush() {
    window.clearTimeout(timer)
    if (saving || stopped) return
    const draft = pending ?? offlineDraft
    if (!draft) return
    pending = undefined
    offlineDraft = undefined
    saving = true
    const position = { ...draft, revision }
    try {
      const response = await fetch(endpoint, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(position), keepalive: true,
      }).catch(() => undefined)
      if (!response) {
        if (await hasOffline(item.id)) {
          offlineDraft = draft
          await rememberPosition(item.id, position, true)
        }
        else onError('Reading position could not be saved.')
      } else if (response.status === 409) {
        stopped = true
        onError('This item is open in another session. Reopen it to sync your reading position.')
      } else if (!response.ok) {
        onError('Reading position could not be saved.')
      } else {
        const saved: Position = await response.json()
        revision = saved.revision
        if (draft.at_end) complete()
        await rememberPosition(item.id, { ...saved, at_end: draft.at_end })
      }
    } catch {
      onError('Reading position could not be saved.')
    } finally {
      saving = false
      if (pending) void flush()
    }
  }

  return {
    queue(location: Locator, atEnd = location.kind === 'article' && location.fraction >= 0.999) {
      const serialized = JSON.stringify(location)
      if (serialized === previous) return
      previous = serialized
      pending = { location, at_end: atEnd }
      window.clearTimeout(timer)
      timer = window.setTimeout(() => void flush(), 500)
    },
    flush,
  }
}

export function useLibraryPosition(item: Detail, onError: (message: string) => void) {
  const client = useQueryClient()
  const current = useRef<{ id: string, writer: ReturnType<typeof positionWriter> }>(null)
  if (current.current?.id !== item.id) {
    current.current = { id: item.id, writer: positionWriter(item, onError, () => {
      void client.invalidateQueries({ queryKey: ['library'] })
    }) }
  }
  const { writer } = current.current
  useEffect(() => {
    const flush = () => void writer.flush()
    window.addEventListener('pagehide', flush)
    window.addEventListener('online', flush)
    document.addEventListener('visibilitychange', flush)
    return () => {
      window.removeEventListener('pagehide', flush)
      window.removeEventListener('online', flush)
      document.removeEventListener('visibilitychange', flush)
      void writer.flush()
    }
  }, [writer])
  return writer.queue
}
