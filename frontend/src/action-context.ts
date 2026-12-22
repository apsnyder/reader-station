import { createContext, useContext } from 'react'
import type { components } from './api-schema'

type Bookmark = components['schemas']['BookmarkView']
type Saved = components['schemas']['SavedBookmark']
type LibraryItem = components['schemas']['LibrarySummary']
export type Notice = {
  message?: string
  bookmark?: Bookmark
  addedItem?: LibraryItem
  undo?: () => Promise<void>
}
export const Feedback = createContext<{
  saved: (result: Saved) => void
  removed: (id: string) => void
  addedToLibrary: (item: LibraryItem, response: Response) => void
  notify: (notice: Notice) => void
} | null>(null)

export function useActionFeedback() {
  return useContext(Feedback)!
}
