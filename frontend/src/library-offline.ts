import type { components } from './api-schema'

type Viewer = components['schemas']['ViewerInfo']
type Detail = components['schemas']['LibraryDetail']
type Summary = components['schemas']['LibrarySummary']
type Position = components['schemas']['PositionInput']
type Organization = components['schemas']['OrganizationView']
type Assignment = components['schemas']['Assignment'] & Pick<Summary, 'folder_position'>
type ReadingState = Pick<Summary, 'reading_state' | 'archived'>

const privateCache = 'reader-private-library-v1'
const viewerPath = '/api/viewer'
const itemPath = (id: string) => `/api/library/${id}`
const offlineWrite = (id: string) => `/reader-offline-position/${id}`
const assignmentPath = (id: string) => `/reader-offline-assignment/${id}`
const statePath = (id: string) => `/reader-offline-state/${id}`
const organizationPath = '/api/organization/read-later'
const recentPath = '/reader-offline-recent'

async function openCache() {
  return 'caches' in window ? caches.open(privateCache).catch(() => undefined) : undefined
}

async function cached<T>(path: string): Promise<T | undefined> {
  const cache = await openCache()
  const response = await cache?.match(path)
  return response ? response.json() : undefined
}

function write<T>(cache: Cache, path: string, value: T) {
  return cache.put(path, Response.json(value))
}

export async function clearOfflineLibrary() {
  if ('caches' in window) await caches.delete(privateCache).catch(() => undefined)
}

export async function rememberViewer(viewer: Viewer) {
  const cache = await openCache()
  if (cache) await write(cache, viewerPath, viewer).catch(() => undefined)
}

export async function loadReaderViewer(importDisplay: (viewer: Viewer) => Promise<void>, setOffline: (offline: boolean) => void): Promise<Viewer | null> {
  const response = await fetch(viewerPath).catch(() => undefined)
  setOffline(!response)
  if (!response) {
    const viewer = await cached<Viewer>(viewerPath)
    if (viewer) return viewer
    throw new Error('Reader Station could not load your account.')
  }
  if (response.status === 401) {
    await clearOfflineLibrary()
    return null
  }
  if (!response.ok) throw new Error('Reader Station could not load your account.')
  const viewer: Viewer = await response.json()
  const previous = await cached<Viewer>(viewerPath)
  if (previous && previous.account_scope !== viewer.account_scope) await clearOfflineLibrary()
  await importDisplay(viewer)
  await rememberViewer(viewer)
  return viewer
}

export async function requestLibrary(path: string, signal?: AbortSignal): Promise<Response> {
  try {
    return await fetch(path, { signal })
  } catch (error) {
    if (signal?.aborted) throw error
    const cache = await openCache()
    const response = await cache?.match(path)
    if (response) return response
    throw new Error('This item is unavailable offline.')
  }
}

export async function rememberLibraryView(id: string) {
  const cache = await openCache()
  if (!cache) return
  const recent = await cached<string[]>(recentPath) ?? []
  await write(cache, recentPath, [id, ...recent.filter(other => other !== id)].slice(0, 10))
  await updateOfflineState(id, 'in_progress')
}

async function updateOfflineState(id: string, state: 'completed' | 'in_progress') {
  const cache = await openCache()
  if (!cache || !await cache.match(itemPath(id))) return
  const current = await cached<ReadingState>(statePath(id)) ?? await cached<Detail>(itemPath(id))
  if (current?.archived || current?.reading_state === 'removed' || current?.reading_state === 'completed') return
  await write(cache, statePath(id), { reading_state: state, archived: false })
}

export async function rememberLibraryState({ id, reading_state, archived }: Summary) {
  const cache = await openCache()
  if (cache && await cache.match(itemPath(id))) await write(cache, statePath(id), { reading_state, archived })
}

export async function offlineItems(recent = false): Promise<Summary[]> {
  const cache = await openCache()
  const paths = recent
    ? (await cached<string[]>(recentPath) ?? []).map(itemPath)
    : (await cache?.keys() ?? []).map(key => new URL(key.url).pathname).filter(path => /^\/api\/library\/[0-9a-f-]+$/.test(path))
  const entries = await Promise.all(paths.map(async path => (await cache?.match(path))?.json() as Promise<Detail | undefined>))
  return Promise.all(entries.filter((entry): entry is Detail => !!entry).map(async entry => ({
    ...entry, ...await cached<Assignment>(assignmentPath(entry.id)), ...await cached<ReadingState>(statePath(entry.id)),
  })))
}

export async function loadLibraryOrganization(): Promise<Organization> {
  const response = await fetch(organizationPath).catch(() => undefined)
  if (!response) return await cached<Organization>(organizationPath) ?? { folders: [], tags: [] }
  if (!response.ok) throw new Error('Folders and tags could not be loaded.')
  const organization: Organization = await response.json()
  const cache = await openCache()
  if (cache) await write(cache, organizationPath, organization).catch(() => undefined)
  return organization
}

export async function rememberLibraryTitle(id: string, title: string) {
  const cache = await openCache()
  const snapshot = cache && await cached<Detail>(itemPath(id))
  if (cache && snapshot) await write(cache, itemPath(id), { ...snapshot, title })
}

export async function rememberLibraryAssignments(items: (Assignment & { id: string } & Partial<ReadingState>)[]) {
  const cache = await openCache()
  if (!cache) return
  await Promise.all(items.map(async ({ id, folder_id, folder_position, tag_ids, reading_state, archived }) => {
    if (!await cache.match(itemPath(id))) return
    if (folder_position === undefined) {
      const previous = await cached<Assignment>(assignmentPath(id)) ?? await cached<Detail>(itemPath(id))
      folder_position = previous?.folder_id === folder_id ? previous?.folder_position : null
    }
    await write(cache, assignmentPath(id), { folder_id, folder_position, tag_ids })
    if (reading_state) await write(cache, statePath(id), { reading_state, archived })
    else if (archived !== undefined) {
      const state = await cached<ReadingState>(statePath(id)) ?? await cached<Detail>(itemPath(id))
      if (state) await write(cache, statePath(id), { reading_state: state.reading_state, archived })
    }
  })).catch(() => undefined)
}

async function checkedFetch(path: string) {
  const response = await fetch(path)
  if (!response.ok) throw new Error('Could not download this item for offline reading.')
  return response
}

async function prepareReader(worker: ServiceWorker, format: 'pdf' | 'epub') {
  const channel = new MessageChannel()
  const ready = await new Promise<boolean>(resolve => {
    const timer = window.setTimeout(() => resolve(false), 90000)
    channel.port1.onmessage = event => {
      window.clearTimeout(timer)
      resolve(event.data === true)
    }
    worker.postMessage({ type: 'prepare-reader', format }, [channel.port2])
  }).finally(() => channel.port1.close())
  if (!ready) throw new Error('Could not download the offline reader. Check your connection and try again.')
}

export async function keepOffline(item: Detail) {
  if (!('serviceWorker' in navigator) || !await navigator.serviceWorker.getRegistration()) {
    throw new Error('Offline reading requires the built app and a browser that supports offline storage.')
  }
  const registration = await navigator.serviceWorker.ready
  const cache = await openCache()
  if (!cache) throw new Error('Offline storage is unavailable.')
  const path = itemPath(item.id)
  const fresh = await checkedFetch(path)
  const detail: Detail = await fresh.clone().json()
  if (detail.kind !== 'article') {
    if (!registration.active) throw new Error('The offline reader is still starting. Please try again.')
    await prepareReader(registration.active, detail.kind)
    if (registration.waiting) await prepareReader(registration.waiting, detail.kind)
    const [file, bookmarks] = await Promise.all([checkedFetch(`${path}/file`), checkedFetch(`${path}/bookmarks`)])
    await cache.put(`${path}/file`, file)
    await cache.put(`${path}/bookmarks`, bookmarks)
  } else if (!detail.body) {
    throw new Error('Reader text is unavailable for this page.')
  }
  await cache.put(path, fresh)
}

export async function removeOffline(id: string) {
  const cache = await openCache()
  const path = itemPath(id)
  await Promise.all([path, `${path}/file`, `${path}/bookmarks`, offlineWrite(id), assignmentPath(id), statePath(id)].map(key => cache?.delete(key)))
}

export async function hasOffline(id: string) {
  return !!await (await openCache())?.match(itemPath(id))
}

export async function rememberRefreshedArticle(item: Detail) {
  const cache = await openCache()
  const path = itemPath(item.id)
  const existing = await cache?.match(path)
  if (!cache || !existing) return
  const snapshot: Detail = await existing.json()
  await write(cache, path, {
    ...snapshot, body: item.body, content: item.content, status: item.status, refresh_status: item.refresh_status,
  })
}

export async function rememberPosition(id: string, position: Position & { at_end?: boolean }, pending = false) {
  const cache = await openCache()
  const path = itemPath(id)
  const detail = await cached<Detail>(path)
  if (!cache || !detail) return
  await write(cache, path, { ...detail, position })
  if (position.at_end) await updateOfflineState(id, 'completed')
  if (pending) await write(cache, offlineWrite(id), position)
  else await cache.delete(offlineWrite(id))
}

export async function syncOfflinePosition(item: Detail) {
  const pending = await cached<Position>(offlineWrite(item.id))
  if (!pending) return item
  if ((item.position?.revision ?? 0) === pending.revision) {
    const response = await fetch(`${itemPath(item.id)}/position`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(pending),
    }).catch(() => undefined)
    if (!response) return { ...item, position: pending }
    if (response.ok) item = { ...item, position: await response.json() }
    else if (response.status !== 409 && response.status !== 422) return item
    else if (response.status === 409) {
      const latest = await checkedFetch(itemPath(item.id))
      item = await latest.json()
    }
  }
  const cache = await openCache()
  if (cache && await cache.match(itemPath(item.id))) {
    await write(cache, itemPath(item.id), item)
    await cache.delete(offlineWrite(item.id))
  }
  return item
}

export async function updateOfflineBookmarks(id: string, bookmarks: components['schemas']['SavedPageBookmark'][]) {
  const cache = await openCache()
  if (cache && await cache.match(itemPath(id))) await write(cache, `${itemPath(id)}/bookmarks`, bookmarks)
}
