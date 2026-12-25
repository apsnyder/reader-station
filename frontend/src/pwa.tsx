import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useIsMutating } from '@tanstack/react-query'
import { Link } from 'react-router'
import { DialogClose, showDialog } from './dialog-close'
import { CloudOff, Download, RefreshCw, X } from 'lucide-react'

interface InstallPrompt extends Event {
  prompt(): Promise<{ outcome: 'accepted' | 'dismissed' }>
}

export const standalone = () => window.matchMedia('(display-mode: standalone)').matches ||
  (navigator as Navigator & { standalone?: boolean }).standalone === true

export function InstallApp({ menuOpen, close }: { menuOpen: boolean, close: () => void }) {
  const [prompt, setPrompt] = useState<InstallPrompt>()
  const [hidden, setHidden] = useState(standalone)
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    function offer(event: Event) {
      event.preventDefault()
      setPrompt(event as InstallPrompt)
    }
    const done = () => setHidden(true)
    window.addEventListener('beforeinstallprompt', offer)
    window.addEventListener('appinstalled', done)
    return () => {
      window.removeEventListener('beforeinstallprompt', offer)
      window.removeEventListener('appinstalled', done)
    }
  }, [])

  async function install() {
    close()
    if (prompt) {
      setPrompt(undefined)
      try {
        const result = await prompt.prompt()
        if (result?.outcome === 'accepted') setHidden(true)
        return
      } catch { /* The browser can withdraw an install offer. */ }
    }
    showDialog(dialog.current)
  }

  if (hidden || !import.meta.env.PROD || !window.isSecureContext) return null
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
  return <>
    {menuOpen && <button type="button" className="account-action" onClick={install}>
      <Download size={17} aria-hidden="true" />Install Reader Station
    </button>}
    {createPortal(<dialog ref={dialog} className="install-app" aria-labelledby="install-title">
      <header className="dialog-title">
        <h2 id="install-title">Install Reader Station</h2>
        <DialogClose close={() => dialog.current?.close()} />
      </header>
      {ios ? <p>In Safari, tap Share, then Add to Home Screen. Turn on Open as Web App if shown, then tap Add.</p>
        : <p>Look for Install Reader Station, Install app, or Add to Home Screen in your browser menu.
          In Safari on Mac, choose File → Add to Dock. If no install option appears, open this site in a supported browser.</p>}
      <p>Launch the app while online first. In Read Later, choose Keep offline on each item you want to take with you.</p>
    </dialog>, document.body)}
  </>
}

export function OfflinePage({ downloads, retry }: { downloads: boolean, retry: () => void }) {
  return <section className="empty offline-page">
    <span className="empty-icon"><CloudOff size={28} aria-hidden="true" /></span>
    <h2>You're offline</h2>
    <p>{downloads ? 'This section needs a connection. Your downloaded items are available in Read Later.'
      : 'Connect to Reader Station to load your account on this device.'}</p>
    <div>
      {downloads && <Link className="primary" to="/read-later">Open Read Later</Link>}
      <button type="button" className="secondary" onClick={retry}><RefreshCw size={16} />Retry</button>
    </div>
  </section>
}

export function useThemeColor(theme: string) {
  useEffect(() => {
    const system = matchMedia('(prefers-color-scheme: dark)')
    const update = () => document.querySelector('meta[name="theme-color"]')?.setAttribute(
      'content', getComputedStyle(document.documentElement).getPropertyValue('--surface').trim())
    update()
    system.addEventListener('change', update)
    return () => system.removeEventListener('change', update)
  }, [theme])
}

const scrollKey = 'reader-station.update-scroll'

// The reader saves its own position. Restore the surrounding list as its pages load.
function restoreScroll() {
  let top: number
  try {
    top = Number(sessionStorage.getItem(scrollKey))
    sessionStorage.removeItem(scrollKey)
  } catch { return }
  if (!top || !Number.isFinite(top)) return
  const observer = new ResizeObserver(() => {
    window.scrollTo(0, top)
    if (Math.abs(window.scrollY - top) < 2) stop()
  })
  const abort = new AbortController()
  const timeout = window.setTimeout(stop, 10000)
  function stop() {
    observer.disconnect()
    abort.abort()
    window.clearTimeout(timeout)
  }
  for (const event of ['wheel', 'touchstart', 'keydown', 'pointerdown']) {
    window.addEventListener(event, stop, { signal: abort.signal, passive: true })
  }
  observer.observe(document.body)
}

function registerApp() {
  if (!import.meta.env.PROD || !('serviceWorker' in navigator)) return
  restoreScroll()
  return navigator.serviceWorker.register('/reader-offline.js', { updateViaCache: 'none' })
    .catch(() => undefined)
}

const registration = registerApp()

export function AppUpdate() {
  const [update, setUpdate] = useState<ServiceWorker>()
  const [version, setVersion] = useState('')
  const [applying, setApplying] = useState(false)
  const [failed, setFailed] = useState(false)
  const busy = useIsMutating() > 0
  useEffect(() => {
    if (!registration) return
    const abort = new AbortController()
    const options = { signal: abort.signal }
    let interval: number | undefined
    void registration.then(reg => {
      if (!reg || abort.signal.aborted) return
      function offer(worker: ServiceWorker) {
        const channel = new MessageChannel()
        channel.port1.onmessage = event => {
          setVersion(event.data)
          channel.port1.close()
        }
        worker.postMessage({ type: 'version' }, [channel.port2])
        setUpdate(worker)
      }
      function watch() {
        const worker = reg?.installing
        worker?.addEventListener('statechange', () => {
          if (worker.state === 'installed' && navigator.serviceWorker.controller) offer(worker)
        }, options)
      }
      if (reg.waiting) offer(reg.waiting)
      watch()
      reg.addEventListener('updatefound', watch, options)
      const check = () => {
        if (navigator.onLine && !document.hidden && !reg.waiting) void reg.update().catch(() => undefined)
      }
      window.addEventListener('online', check, options)
      document.addEventListener('visibilitychange', check, options)
      interval = window.setInterval(check, 60 * 60 * 1000)
    })
    return () => {
      abort.abort()
      window.clearInterval(interval)
    }
  }, [])

  if (!update) return null
  function apply(worker: ServiceWorker) {
    setApplying(true)
    setFailed(false)
    const timer = window.setTimeout(() => {
      worker.removeEventListener('statechange', changed)
      setApplying(false)
      setFailed(true)
    }, 15000)
    function changed() {
      if (worker.state !== 'activated' && worker.state !== 'redundant') return
      window.clearTimeout(timer)
      worker.removeEventListener('statechange', changed)
      try { sessionStorage.setItem(scrollKey, String(window.scrollY)) } catch { /* Storage disabled */ }
      window.location.reload()
    }
    worker.addEventListener('statechange', changed)
    if (worker.state === 'installed') worker.postMessage({ type: 'activate' })
    else changed()
  }
  return <aside className="app-update" role="status">
    <span>{failed ? 'Update paused. Try again.' : `Reader Station ${version} is available.`}</span>
    <button type="button" className="primary" disabled={busy || applying} onClick={() => apply(update)}>
      {applying ? 'Updating…' : 'Update now'}
    </button>
    <button type="button" className="nav-icon-button close-control" aria-label="Update later" title="Later"
      disabled={applying} onClick={() => setUpdate(undefined)}><X size={16} /></button>
  </aside>
}
