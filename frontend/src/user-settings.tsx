import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Upload } from 'lucide-react'
import type { components } from './api-schema'
import { api, requestError } from './client'
import { clearOfflineLibrary } from './library-offline'
import type { Section } from './organization'

const totalsKey = ['account-totals']
const sections = {
  feeds: {
    label: 'Feeds',
    button: 'Delete All Feed Data',
    warning: 'This permanently deletes all your feed subscriptions, feed articles, viewing history, read status, and reading progress. Articles from feeds used by other accounts remain available to those accounts.',
    success: 'Feed data deleted.',
    queries: ['subscriptions', 'feed-page', 'feed-article', 'feed-new-count', 'mcp-credentials', 'feed-discovery'],
  },
  bookmarks: {
    label: 'Bookmarks',
    button: 'Delete all Bookmarks',
    warning: 'This permanently deletes all your saved bookmarks.',
    success: 'Bookmarks deleted.',
    queries: ['bookmarks'],
  },
  'read-later': {
    label: 'Read Later',
    button: 'Delete all Read Later',
    warning: 'This permanently deletes all your saved articles and documents, including their viewing history, reading progress, and page bookmarks.',
    success: 'Read Later items deleted.',
    queries: ['library'],
  },
} as const

export function UserSettings({ viewer }: { viewer: components['schemas']['ViewerInfo'] }) {
  const client = useQueryClient()
  const [selected, setSelected] = useState<{ kind: Section, action: 'delete' | 'restore' }>()
  const [notice, setNotice] = useState('')
  const totals = useQuery({
    queryKey: totalsKey,
    queryFn: async () => {
      const result = await api.GET('/api/account/data')
      if (!result.data) throw requestError(result.error, 'Account totals could not be loaded.')
      return result.data
    },
  })

  function choose(kind: Section, action: 'delete' | 'restore') {
    setNotice('')
    setSelected({ kind, action })
  }

  function updated(kind: Section, message: string) {
    for (const key of sections[kind].queries) void client.invalidateQueries({ queryKey: [key] })
    void client.invalidateQueries({ queryKey: ['organization', kind] })
    void client.invalidateQueries({ queryKey: totalsKey })
    setNotice(message)
    setSelected(undefined)
  }

  return <div className="user-settings">
    <section className="account-card" aria-labelledby="account-details-title">
      <h2 id="account-details-title">Account</h2>
      <dl className="user-details">
        <div><dt>Name</dt><dd>{viewer.name}</dd></div>
        <div><dt>Sign-in mode</dt><dd>{viewer.mode === 'single-user' ? 'Single user' : 'OpenID Connect'}</dd></div>
      </dl>
    </section>
    <section className="account-card" aria-labelledby="account-totals-title">
      <h2 id="account-totals-title">Your data</h2>
      {totals.isPending && <p role="status">Loading totals…</p>}
      {totals.error && <p className="error" role="alert">{totals.error.message}</p>}
      {totals.data && <dl className="user-totals">
        <div><dt>Feed subscriptions</dt><dd>{totals.data.feed_subscriptions.toLocaleString()}</dd></div>
        <div><dt>Bookmarks</dt><dd>{totals.data.bookmarks.toLocaleString()}</dd></div>
        <div><dt>Read Later items</dt><dd>{totals.data.read_later_items.toLocaleString()}</dd></div>
      </dl>}
    </section>
    <section className="account-card" aria-labelledby="save-backups-title">
      <h2 id="save-backups-title">Save Backups</h2>
      <div className="user-backup-actions">
        {(Object.keys(sections) as Section[]).map(kind => <BackupLink key={kind} kind={kind}>
          Save {sections[kind].label} Backup
        </BackupLink>)}
      </div>
    </section>
    <section className="account-card" aria-labelledby="restore-data-title">
      <h2 id="restore-data-title">Restore from Backup</h2>
      <div className="user-restore-actions">
        {(Object.keys(sections) as Section[]).map(kind => <button key={kind} className="secondary" type="button"
          aria-haspopup="dialog" onClick={() => choose(kind, 'restore')}><Upload size={16} aria-hidden="true" />
          Restore {sections[kind].label}</button>)}
      </div>
    </section>
    <section className="account-card" aria-labelledby="delete-data-title">
      <h2 id="delete-data-title">Delete data</h2>
      <div className="user-delete-actions">
        {(Object.keys(sections) as Section[]).map(kind => <button key={kind} className="destructive" type="button"
          aria-haspopup="dialog" onClick={() => choose(kind, 'delete')}>{sections[kind].button}</button>)}
      </div>
    </section>
    {notice && <p className="notice" role="status">{notice}</p>}
    {selected?.action === 'delete' && <DeleteDataDialog kind={selected.kind} close={() => setSelected(undefined)}
      deleted={kind => updated(kind, sections[kind].success)} />}
    {selected?.action === 'restore' && <RestoreDataDialog kind={selected.kind} close={() => setSelected(undefined)}
      restored={(kind, result) => updated(kind,
        `${sections[kind].label} backup restored. Added ${result.restored.toLocaleString()} · Already present ${result.skipped.toLocaleString()}.`)} />}
  </div>
}

type RestoreResult = components['schemas']['RestoreResult']

function BackupLink({ kind, children }: { kind: Section, children: ReactNode }) {
  return <a className="secondary" href={`/api/account/data/${kind}/backup`} download={`reader-station-${kind}.zip`}
    target="_blank" rel="noopener noreferrer"><Download size={16} aria-hidden="true" />{children}</a>
}

function RestoreDataDialog({ kind, close, restored }: {
  kind: Section, close: () => void, restored: (kind: Section, result: RestoreResult) => void,
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [file, setFile] = useState<File>()
  const restore = useMutation({
    mutationFn: async (backup: File): Promise<RestoreResult> => {
      const response = await fetch(`/api/account/data/${kind}/restore`, {
        method: 'POST', headers: { 'Content-Type': 'application/zip' }, body: backup,
      })
      if (!response.ok) throw requestError(await response.json().catch(() => undefined), 'Restore failed. Try again.')
      return response.json()
    },
    onSuccess: result => { dialog.current?.close(); restored(kind, result) },
  })
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  return <dialog ref={dialog} className="restore-data-dialog" aria-labelledby="restore-data-heading"
    onCancel={event => { event.preventDefault(); if (!restore.isPending) { dialog.current?.close(); close() } }}>
    <header className="dialog-title"><h2 id="restore-data-heading">Restore {sections[kind].label}</h2></header>
    <p>Choose a Reader Station ZIP backup for this section. Restoring adds missing data and keeps existing items.</p>
    <form onSubmit={event => { event.preventDefault(); if (file && !restore.isPending) restore.mutate(file) }}>
      <label>Backup ZIP
        <input type="file" accept=".zip,application/zip" required disabled={restore.isPending}
          onChange={event => { restore.reset(); setFile(event.target.files?.[0]) }} />
      </label>
      {restore.error && <p className="error" role="alert">{restore.error.message}</p>}
      <footer>
        <button type="button" className="secondary" disabled={restore.isPending}
          onClick={() => { dialog.current?.close(); close() }}>Cancel</button>
        <button type="submit" className="primary" disabled={!file || restore.isPending}>
          {restore.isPending ? 'Restoring…' : 'Restore'}
        </button>
      </footer>
    </form>
  </dialog>
}

function DeleteDataDialog({ kind, close, deleted }: {
  kind: Section, close: () => void, deleted: (kind: Section) => void,
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const trigger = useRef(document.activeElement)
  const section = sections[kind]
  function dismiss() {
    dialog.current?.close()
    if (trigger.current instanceof HTMLElement) trigger.current.focus()
  }
  const remove = useMutation({
    mutationFn: async () => {
      const result = await api.DELETE('/api/account/data/{kind}', { params: { path: { kind } } })
      if (!result.response.ok) throw requestError(result.error, 'Deletion failed. Try again.')
      if (kind === 'read-later') await clearOfflineLibrary()
    },
    onSuccess: () => { dismiss(); deleted(kind) },
  })
  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    cancel.current?.focus()
    return () => element?.close()
  }, [])

  return <dialog ref={dialog} className="delete-data-dialog" role="alertdialog"
    aria-labelledby="delete-data-heading" aria-describedby="delete-data-warning"
    onCancel={event => { event.preventDefault(); if (!remove.isPending) { dismiss(); close() } }}>
    <header className="dialog-title"><h2 id="delete-data-heading">{section.button}</h2></header>
    <p id="delete-data-warning"><strong>This action cannot be undone.</strong> {section.warning}</p>
    <p>Download a backup before you delete this data.</p>
    <BackupLink kind={kind}>Download Backup</BackupLink>
    {remove.error && <p className="error" role="alert">{remove.error.message}</p>}
    <footer>
      <button ref={cancel} type="button" className="secondary" disabled={remove.isPending}
        onClick={() => { dismiss(); close() }}>Cancel</button>
      <button type="button" className="destructive" disabled={remove.isPending} onClick={() => remove.mutate()}>
        {remove.isPending ? 'Deleting…' : section.button}
      </button>
    </footer>
  </dialog>
}
