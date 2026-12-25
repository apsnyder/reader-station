import { useLayoutEffect, useMemo, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, requestError } from './client'
import type { components } from './api-schema'
import { validTimeZone } from './display-time-zones'
import { rememberViewer } from './library-offline'
import type { Section } from './organization'

type Viewer = components['schemas']['ViewerInfo']
type Display = components['schemas']['DisplayPreferences']

// Store only exceptions to each section's default, including for newly created folders.
const folderKeys = {
  feeds: 'expanded_feed_folders',
  bookmarks: 'collapsed_bookmark_folders',
  'read-later': 'collapsed_read_later_folders',
} as const

const widthKeys = {
  feeds: 'feeds_sidebar_width',
  bookmarks: 'bookmarks_sidebar_width',
  'read-later': 'read_later_sidebar_width',
} as const

export type SidebarSettings = {
  width: number | null
  resize: (width: number | null) => void
  showUnreadCounts: boolean
  isExpanded: (id: string) => boolean
  toggleFolder: (id: string) => void
  setAllExpanded: (ids: string[], expanded: boolean) => void
  error: Error | null
}

// Keep the same profile on rotation, with a mouse attached, or in a resized desktop window.
export const device = /Mobi|Android|iPad/i.test(navigator.userAgent) ||
  window.matchMedia('(hover: none) and (pointer: coarse)').matches ? 'mobile' : 'desktop'

const defaultHourFormat = new Intl.DateTimeFormat(undefined, { hour: 'numeric' }).resolvedOptions().hour12 ? '12' : '24'

async function saveDisplay(body: Display, initialize = false) {
  const result = await api.PATCH('/api/reader/display/{device}', {
    params: { path: { device }, query: { initialize } }, body,
    // Let sidebar changes finish during reload, within the browser's 64 KiB keepalive limit.
    keepalive: [...Object.values(folderKeys), ...Object.values(widthKeys)].some(key => key in body)
      && JSON.stringify(body).length < 65536,
  }).catch(() => { throw new Error('Could not save display settings. Check your connection and try again.') })
  if (!result.data) throw requestError(result.error, 'Could not save display settings.')
  return result.data
}

// Older versions wrote these unscoped keys on every visit. Only seed an empty profile once.
export async function importBrowserDisplay(viewer: Viewer) {
  const keys = ['theme', 'density', 'start-page', 'reader-layout', 'preview-lines', 'list-images',
    'time-zone', 'hour-format', 'mark-as-read']
  try {
    const values = keys.map(key => localStorage.getItem('reader-station.' + key))
    if (values.every(value => value === null)) return
    if (!Object.keys(viewer.display[device] ?? {}).length) {
      const [theme, density, start, layout, lines, images, zone, hours, mark] = values
      const changes: Display = {}
      if (theme === 'light' || theme === 'dark' || theme === 'system') changes.theme = theme
      if (density === 'compact' || density === 'comfortable' || density === 'spacious') changes.density = density
      if (start === 'feeds' || start === 'bookmarks' || start === 'read-later') changes.start_page = start
      if (layout === 'popup' || layout === 'column') changes.reader_layout = layout
      if (lines && /^[0-5]$/.test(lines)) changes.preview_lines = Number(lines)
      if (images === 'show' || images === 'hide') changes.show_images = images === 'show'
      if (zone) changes.time_zone = validTimeZone(zone)
      if (hours === '12' || hours === '24') changes.hour_format = hours
      if (mark === 'manual' || mark === 'open' || mark === 'scroll') changes.mark_as_read = mark
      viewer.display[device] = await saveDisplay(changes, true)
    }
    for (const key of keys) localStorage.removeItem('reader-station.' + key)
  } catch {
    // Storage may be blocked. Leave old keys in place for retry after a network failure.
  }
}

export function useDisplaySettings(viewer: Viewer | null | undefined) {
  const client = useQueryClient()
  const [preview, setPreview] = useState<Display>({})
  const account = viewer?.account_scope
  const [pending, setPending] = useState<Display[]>([])
  const save = useMutation({
    scope: { id: `display-${account}-${device}` },
    networkMode: 'always',
    mutationFn: (change: Display) => saveDisplay(change),
    onSuccess: async display => {
      await client.cancelQueries({ queryKey: ['viewer'] })
      const updated = client.setQueryData<Viewer | null>(['viewer'], current =>
        current && current.account_scope === account
          ? { ...current, display: { ...current.display, [device]: display } } : undefined)
      if (updated) await rememberViewer(updated)
    },
    onSettled: (_result, _error, change) => setPending(queue => queue.filter(item => item !== change)),
  })
  const profile: Display = Object.assign({}, viewer ? viewer.display?.[device] : preview, ...pending)
  function change(values: Display) {
    if (!viewer) return setPreview(current => ({ ...current, ...values }))
    // Reflect controlled inputs immediately, even while earlier writes are in flight.
    setPending(queue => [...queue, values])
    save.mutate(values)
  }

  const { theme = 'system', density = 'comfortable', start_page: startPage = 'bookmarks',
    reader_layout: readerLayout = device === 'desktop' ? 'column' : 'popup', feed_list_percent: feedListPercent,
    preview_lines: previewLines = 2, show_images: showImages = false,
    show_unread_counts: showUnreadCounts = true,
    hour_format: hourFormat = defaultHourFormat, mark_as_read: markAsRead = 'manual' } = profile
  const timeZone = useMemo(() => validTimeZone(profile.time_zone), [profile.time_zone])
  const formatDate = useMemo(() => {
    const formatter = new Intl.DateTimeFormat(undefined, {
      dateStyle: 'medium', timeStyle: 'short', timeZone: timeZone === 'auto' ? undefined : timeZone,
      hourCycle: hourFormat === '24' ? 'h23' : 'h12',
    })
    return (timestamp: string) => formatter.format(new Date(timestamp))
  }, [timeZone, hourFormat])

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme
    document.documentElement.dataset.density = density
  }, [theme, density])

  function sidebar(kind: Section): SidebarSettings {
    const key = folderKeys[kind]
    const widthKey = widthKeys[kind]
    const defaultExpanded = kind !== 'feeds'
    const exceptions = new Set(profile[key])
    return {
      width: profile[widthKey] ?? null,
      resize: width => change({ [widthKey]: width }),
      showUnreadCounts,
      isExpanded: id => exceptions.has(id) ? !defaultExpanded : defaultExpanded,
      toggleFolder(id) {
        const next = new Set(exceptions)
        if (next.has(id)) next.delete(id)
        else next.add(id)
        change({ [key]: [...next] })
      },
      setAllExpanded(ids, expanded) {
        change({ [key]: expanded === defaultExpanded ? [] : ids })
      },
      error: save.variables && (key in save.variables || widthKey in save.variables) ? save.error : null,
    }
  }

  return { theme, density, startPage, readerLayout, feedListPercent, previewLines, showImages, showUnreadCounts, timeZone,
    widthError: save.variables?.feed_list_percent ? save.error : null,
    listHourFormat: profile.hour_format ?? '24', hourFormat, markAsRead, formatDate, change, error: save.error, saving: pending.length > 0, sidebar }
}
