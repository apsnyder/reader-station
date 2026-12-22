import { StrictMode, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate, useSearchParams } from 'react-router'
import { QueryClient, QueryClientProvider, useMutation, useQuery } from '@tanstack/react-query'
import {
  BookOpen, ChevronDown, Compass, Download,
  LogIn, LogOut, Menu, Plus, RefreshCw, Settings, Shield, UserRound, X,
} from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { AddFeed, Feeds } from './feeds'
import { AddActions, AddPlacementFields, OrganizationSection,
  placementReady, sectionLabels, useCreateTag, type AddDestination, type AddPlacement } from './organization'
import { Explore } from './explore'
import { DisplaySettings, SettingsPage, useDisplaySettings } from './settings'
import { ApplicationKeys } from './agent-access'
import { AccountAdmin, accountAdminPath } from './account-admin'
import { UserSettings } from './user-settings'
import { BrowserExtensionPage, browserExtensionPath } from './browser-extension'
import { Bookmarks } from './bookmarks'
import { ActionFeedback } from './action-feedback'
import { useActionFeedback } from './action-context'
import { pendingSafariCapture, storeSafariCapture, type SafariCapture } from './safari-capture'
import { AddReadLater, ReadLater, SavedItem } from './read-later'
import { clearOfflineLibrary, loadReaderViewer, registerOfflineReader } from './library-offline'
import { ReaderStationLogo } from './reader-station-logo'
import './style.css'

const queryClient = new QueryClient()
const accessPath = '/account/access'
type Viewer = components['schemas']['ViewerInfo']

function Account({ viewer }: { viewer: Viewer | undefined }) {
  const [open, setOpen] = useState(false)
  const [logoutFailed, setLogoutFailed] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !panel.current?.contains(event.target)) setOpen(false)
    }
    if (open) document.addEventListener('pointerdown', dismiss)
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [open])

  async function signOut() {
    try {
      const response = await fetch('/auth/logout', { method: 'POST' })
      if (!response.ok) throw new Error('Sign-out failed')
      await clearOfflineLibrary()
      queryClient.clear()
      window.location.assign('/')
    } catch {
      setLogoutFailed(true)
    }
  }

  return (
    <div className="account" ref={panel} onKeyDown={(event) => {
      if (event.key === 'Escape') {
        setOpen(false)
        trigger.current?.focus()
      }
    }}>
      <button ref={trigger} type="button" className="account-button" aria-label="Account"
        aria-expanded={open} aria-controls="account-panel" onClick={() => setOpen(!open)}>
        <span className="avatar"><UserRound size={17} /></span><ChevronDown size={14} />
      </button>
      {open && <div className="account-panel" id="account-panel">
        {viewer && <div className="account-name">{viewer.name}</div>}
        <Link className="account-action" to="/settings" onClick={() => setOpen(false)}>
          <Settings size={17} aria-hidden="true" />Settings
        </Link>
        {viewer &&
          <Link className="account-action" to={browserExtensionPath} onClick={() => setOpen(false)}>
            <Download size={17} aria-hidden="true" />Download Browser Extension
          </Link>}
        {viewer?.reader_admin && <Link className="account-action" to={accountAdminPath} onClick={() => setOpen(false)}>
          <Shield size={17} aria-hidden="true" /> Reader administration
        </Link>}
        {viewer?.mode === 'oidc' && <button className="account-action" type="button" onClick={signOut}><LogOut size={17} />Sign out</button>}
        {logoutFailed && <p className="error" role="alert">Sign-out failed. Try again.</p>}
      </div>}
    </div>
  )
}

const modes = (['feeds', 'bookmarks', 'read-later'] as const).map(id => ({
  id, label: sectionLabels[id].title, Icon: sectionLabels[id].Icon,
}))
type Mode = typeof modes[number]['id']

function Sidebar({ mode, open, close, add, version }: {
  mode: Mode, open: boolean, close: () => void, add: () => void, version: string,
}) {
  const refresh = useMutation({
    mutationFn: async () => {
      const result = await api.POST('/api/subscriptions/refresh')
      if (!result.data) throw requestError(result.error, 'Could not refresh feeds.')
      return result.data.queued
    },
  })
  const refreshButton = mode === 'feeds' && <button type="button" className="nav-icon-button refresh-feeds"
    aria-label="Refresh all feeds" title="Refresh all feeds" disabled={refresh.isPending} onClick={() => refresh.mutate()}>
    <RefreshCw size={16} aria-hidden="true" />
  </button>
  const refreshStatus = mode === 'feeds' && <>
    {refresh.error && <p className="sidebar-feedback error" role="alert">{refresh.error.message}</p>}
    {refresh.isSuccess && <p className="sidebar-feedback" role="status">
      {refresh.data === 0 ? 'No feeds need refreshing yet.' : refresh.data === 1 ? 'Refresh queued for 1 feed.' : `Refresh queued for ${refresh.data} feeds.`}
    </p>}
  </>
  return (
    <aside id="workspace-navigation" className={open ? 'sidebar sidebar-open' : 'sidebar'}>
      <OrganizationSection kind={mode} close={close} refresh={refreshButton} feedback={refreshStatus} />
      <div className="sidebar-footer">
        <button className="primary sidebar-add" type="button" onClick={add} aria-haspopup="dialog">
          <Plus size={16} aria-hidden="true" />{mode === 'feeds' ? 'Add Feed' : mode === 'read-later' ? 'Add to Read Later' : 'Add Bookmark'}
        </button>
        {mode === 'feeds' && <NavLink className="sidebar-settings" to="/feeds/explore" onClick={close}>
          <Compass size={18} aria-hidden="true" />Explore
        </NavLink>}
        <div className="sidebar-settings-divider">
          <NavLink className="sidebar-settings" to="/settings" onClick={close}>
            <Settings size={18} aria-hidden="true" />Settings
          </NavLink>
        </div>
        <small className="sidebar-version">Version {version}</small>
      </div>
    </aside>
  )
}

function BookmarkDialog({ close, onSaved, initialUrl = '', initialTitle = '' }: {
  close: () => void, onSaved: (organized: boolean) => void,
  initialUrl?: string, initialTitle?: string,
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [url, setUrl] = useState(initialUrl)
  const [title, setTitle] = useState(initialTitle)
  const [destination, setDestination] = useState<AddDestination>()
  const [placement, setPlacement] = useState<AddPlacement>({})
  const creation = useCreateTag('bookmarks')
  const feedback = useActionFeedback()
  const save = useMutation({
    mutationFn: async () => {
      const { data, response, error } = await api.POST('/api/bookmarks', {
        body: { url, title, organization: destination ? placement : undefined },
      })
      if (!data) throw response.status === 422 ? new Error('Enter a valid HTTP or HTTPS link without credentials.')
        : requestError(error, 'The bookmark could not be saved. Try again.')
      return data
    },
    onSuccess: async (data) => {
      await queryClient.invalidateQueries({ queryKey: ['bookmarks'] })
      void queryClient.invalidateQueries({ queryKey: ['feed-recommendations'] })
      feedback.saved(data)
      if (!data.created) onSaved(!!destination)
      close()
    },
  })
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    element?.querySelector<HTMLInputElement>('input[type="url"]')?.focus()
    return () => element?.close()
  }, [])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!creation.isPending && placementReady(destination, placement)) save.mutate()
  }

  return (
    <dialog ref={dialog} aria-labelledby="new-title" onCancel={(event) => {
      event.preventDefault()
      if (!save.isPending && !creation.isPending) close()
    }}>
      <header className="dialog-title">
        <h2 id="new-title">Add bookmark</h2>
        <button className="icon-button close-control" type="button" aria-label="Close" onClick={close} disabled={save.isPending || creation.isPending}>
          <X size={20} />
        </button>
      </header>
      <form onSubmit={submit}>
        <label>URL<input autoFocus type="url" value={url} required maxLength={2048}
          placeholder="https://example.com" onChange={(event) => setUrl(event.target.value)} /></label>
        <label>Title <span className="optional">(optional)</span>
          <input value={title} maxLength={300} onChange={(event) => setTitle(event.target.value)} /></label>
        {destination && <AddPlacementFields kind="bookmarks" destination={destination} placement={placement} change={setPlacement}
          creation={creation} disabled={save.isPending} />}
        {save.error && <p className="error" role="alert">{save.error.message}</p>}
        <footer>
          <AddActions noun="bookmark" choose={value => { creation.reset(); setDestination(value) }} disabled={save.isPending || creation.isPending}>
            <button type="submit" className="primary" disabled={save.isPending || creation.isPending || !placementReady(destination, placement)}>
              {save.isPending ? 'Saving…' : 'Save bookmark'}
            </button>
          </AddActions>
        </footer>
      </form>
    </dialog>
  )
}

function App() {
  const settings = useDisplaySettings()
  const [navigation, setNavigation] = useState(false)
  const location = useLocation()
  const navigate = useNavigate()
  const [capture, setCapture] = useState<SafariCapture | null>(() => pendingSafariCapture(location.hash))
  const [params, setParams] = useSearchParams()
  const settingsRoute = /^\/settings(?:\/|$)/.test(location.pathname)
  const mainKey = settingsRoute ? '/settings' : location.pathname
  const accountPage = settingsRoute || [accessPath, browserExtensionPath, accountAdminPath].includes(location.pathname)
  const main = useRef<HTMLElement>(null)
  const currentMode = modes.find(({ id }) => location.pathname === `/${id}` || location.pathname.startsWith(`/${id}/`))?.id
  const lastMode = useRef<Mode | undefined>(undefined)
  const mode = currentMode ?? lastMode.current ?? settings.startPage
  const [adding, setAdding] = useState<{ mode: Mode, url?: string, title?: string } | null>(null)
  const [feedback, setFeedback] = useState<{ mode: Mode, text: string } | null>(null)
  const display = { previewLines: Number(settings.previewLines), showImages: settings.images === 'show' }

  useEffect(() => {
    if (currentMode) lastMode.current = currentMode
    setNavigation(false)
    setAdding(null)
    setFeedback(null)
  }, [location.pathname, currentMode])
  const viewer = useQuery({
    queryKey: ['viewer'],
    queryFn: loadReaderViewer,
    networkMode: 'always',
    retry: false,
  })
  const signedOut = viewer.isSuccess && viewer.data === null
  const showWorkspaceNavigation = !!viewer.data && (!accountPage || settingsRoute)

  useEffect(() => {
    if (accountPage && !viewer.isPending) {
      window.scrollTo(0, 0)
      main.current?.focus({ preventScroll: true })
    }
  }, [mainKey, accountPage, viewer.isPending])

  useEffect(() => {
    if (!capture) return
    if (!viewer.data) {
      if (signedOut) storeSafariCapture(capture)
      return
    }
    const pathname = `/${capture.mode}`
    if (location.pathname !== pathname) {
      navigate(pathname, { replace: true })
      return
    }
    setAdding(capture)
    storeSafariCapture(null)
    setCapture(null)
    if (location.hash.startsWith('#capture=')) navigate(pathname, { replace: true })
  }, [capture, location.hash, location.pathname, navigate, signedOut, viewer.data])

  return <>
    <a className="skip" href="#main">Skip to content</a>
    <header className="topbar">
      <div className="brand-group">
        {showWorkspaceNavigation && <button type="button" className={navigation ? "icon-button mobile-menu close-control" : "icon-button mobile-menu"} aria-label="Workspace navigation"
          aria-controls="workspace-navigation" aria-expanded={navigation} onClick={() => setNavigation(!navigation)}>
          {navigation ? <X size={21} /> : <Menu size={21} />}
        </button>}
        <NavLink className="brand" to="/">
          <ReaderStationLogo />
        </NavLink>
      </div>
      {viewer.data && <nav className="mode-navigation" aria-label="Reader Station modes">
        {modes.map(({ id, label, Icon }) => <NavLink key={id} to={location.pathname === `/${id}` ? location : `/${id}`}>
          <Icon size={17} aria-hidden="true" />{label}
        </NavLink>)}
      </nav>}
      <Account viewer={viewer.data ?? undefined} />
    </header>
    <div className={showWorkspaceNavigation ? 'workspace' : 'workspace workspace-full'}>
      {showWorkspaceNavigation && viewer.data && <Sidebar key={mode} mode={mode} version={viewer.data.version} open={navigation} close={() => setNavigation(false)}
        add={() => { setFeedback(null); setAdding({ mode }) }} />}
      <main id="main" ref={main} data-mode={showWorkspaceNavigation ? settingsRoute ? 'settings' : mode : undefined}
        aria-label={settingsRoute ? 'Settings' : showWorkspaceNavigation ? modes.find(item => item.id === mode)?.label : undefined}
        tabIndex={-1} key={mainKey}>
        {viewer.isPending && <p role="status">Loading Reader Station…</p>}
        {viewer.isError && <p className="error" role="alert">{viewer.error.message}</p>}
        {signedOut && !settingsRoute && <section className="welcome">
          <span className="empty-icon"><BookOpen size={30} strokeWidth={1.6} /></span>
          <h1>Sign in to Reader Station</h1>
          <p>Your bookmarks and feeds in one place.</p>
          <a className="primary" href="/auth/login"><LogIn size={17} />Sign in</a>
        </section>}
        {feedback?.mode === mode && <p className="notice workspace-notice" role="status">{feedback.text}</p>}
        {signedOut && settingsRoute && <Routes>
          <Route path="/settings" element={<SettingsPage signedIn={false} />}>
            <Route index element={<DisplaySettings settings={settings} signedIn={false} />} />
            <Route path="*" element={<Navigate to="/settings" replace />} />
          </Route>
        </Routes>}
        {viewer.data && <Routes>
          <Route path="/bookmarks" element={<Bookmarks timeZone={settings.timeZone} />} />
          <Route path="/feeds/explore" element={<Explore />} />
          <Route path="/feeds" element={<Feeds display={{ ...display, timeZone: settings.timeZone, formatDate: settings.formatDate,
            markAsRead: settings.markAsRead }} readerLayout={settings.readerLayout} />} />
          <Route path="/read-later" element={<ReadLater timeZone={settings.timeZone} />} />
          <Route path="/read-later/:id" element={<SavedItem />} />
          <Route path="/settings" element={<SettingsPage />}>
            <Route index element={<DisplaySettings settings={settings} />} />
            <Route path="keys" element={<ApplicationKeys />} />
            <Route path="user" element={<UserSettings viewer={viewer.data} />} />
            <Route path="*" element={<Navigate to="/settings" replace />} />
          </Route>
          <Route path={accessPath} element={<Navigate to="/settings/keys" replace />} />
          <Route path={accountAdminPath} element={viewer.data.reader_admin ? <AccountAdmin /> : <Navigate to="/" replace />} />
          <Route path={browserExtensionPath} element={<BrowserExtensionPage />} />
          <Route path="*" element={<Navigate to={`/${capture?.mode ?? settings.startPage}`} replace />} />
        </Routes>}
      </main>
    </div>
    {adding?.mode === 'bookmarks' && <BookmarkDialog initialUrl={adding.url} initialTitle={adding.title} close={() => setAdding(null)} onSaved={organized => {
      setFeedback({ mode: 'bookmarks', text: organized ? 'Bookmark updated.' : 'This link is already bookmarked.' })
    }} />}
    {adding?.mode === 'feeds' && <AddFeed initialUrl={adding.url} close={() => setAdding(null)} removed={id => {
      setFeedback({ mode: 'feeds', text: 'Subscription removed.' })
      if (params.get('source') !== id) return
      const next = new URLSearchParams(params)
      for (const name of ['source', 'article', 'view']) next.delete(name)
      setParams(next)
    }} select={(feed, existing) => {
      setFeedback({ mode: 'feeds', text: existing ? 'You already follow this feed.' : 'Subscription added.' })
      if (location.pathname !== '/feeds') return
      const next = new URLSearchParams(params)
      for (const name of ['folder', 'tag', 'article', 'view', 'placement', 'list']) next.delete(name)
      next.set('source', feed.id)
      setParams(next)
    }} />}
    {adding?.mode === 'read-later' && <AddReadLater close={() => setAdding(null)} />}
  </>
}

registerOfflineReader()

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={queryClient}>
    <BrowserRouter><ActionFeedback><App /></ActionFeedback></BrowserRouter>
  </QueryClientProvider></StrictMode>,
)
