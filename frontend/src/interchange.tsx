import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { components } from './api-schema'
import { api, requestError } from './client'
import type { ParsedImport } from './import-files'
import type { InterchangeSection as Section } from './organization'

type Report = components['schemas']['ImportReport']

export function ImportDialog({ kind, dismiss }: { kind: Section, dismiss: () => void }) {
  const title = kind === 'bookmarks' ? 'Import bookmarks' : 'Import feeds'
  const label = kind === 'bookmarks' ? 'bookmarks' : 'subscriptions'
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLElement | null>(null)
  const client = useQueryClient()
  const [parsed, setParsed] = useState<ParsedImport | null>(null)
  const [report, setReport] = useState<Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const element = dialog.current
    if (!trigger.current && document.activeElement instanceof HTMLElement) trigger.current = document.activeElement
    element?.showModal()
    return () => element?.close()
  }, [])

  function close() {
    if (busy) return
    dialog.current?.close()
    trigger.current?.focus()
    dismiss()
  }

  async function preview(input: File | ParsedImport) {
    setBusy(true)
    setError('')
    setReport(null)
    try {
      let imported: ParsedImport
      if (input instanceof File) {
        setParsed(null)
        const { readImport } = await import('./import-files')
        imported = await readImport(input, kind)
      } else {
        imported = input
      }
      setParsed(imported)
      const result = await api.POST('/api/interchange/{kind}/preview', {
        params: { path: { kind } }, body: imported.records,
      })
      if (!result.data) throw requestError(result.error, 'This import could not be previewed.')
      setReport(result.data)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'This file could not be read.')
    } finally {
      setBusy(false)
    }
  }

  async function apply() {
    if (!parsed || !report) return
    setBusy(true)
    setError('')
    try {
      const result = await api.POST('/api/interchange/{kind}/import', {
        params: { path: { kind } }, body: parsed.records,
      })
      if (!result.data) throw requestError(result.error, 'This import could not be saved.')
      setReport(result.data)
      setDone(true)
      const keys = kind === 'bookmarks' ? [['bookmarks']] : [['subscriptions'], ['feed-page'], ['feed-new-count'], ['feed-catalog'], ['feed-discovery']]
      keys.push(['feed-recommendations'])
      await Promise.all([['organization', kind], ...keys].map(queryKey => client.invalidateQueries({ queryKey })))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'This import could not be saved.')
    } finally {
      setBusy(false)
    }
  }

  const issues = [...(report?.issues ?? []), ...(parsed?.issues ?? [])].slice(0, 100)
  const sample = report?.sample ?? []
  const totalIssues = (report?.duplicates ?? 0) + (report?.invalid ?? 0) + (parsed?.skipped ?? 0)
  const folderPaths: string[] = []
  for (const folder of parsed?.records.folders.slice(0, 15) ?? []) {
    folderPaths.push(folder.parent != null ? `${folderPaths[folder.parent]} / ${folder.name}` : folder.name)
  }

  return <dialog ref={dialog} className="import-dialog" aria-labelledby="import-title"
    onCancel={event => { event.preventDefault(); close() }}>
    <header className="dialog-title">
      <h2 id="import-title">{title}</h2>
    </header>
    {!done && <label>{kind === 'bookmarks' ? 'Bookmark HTML or Safari ZIP' : 'OPML file'}
      <input type="file" accept={kind === 'bookmarks' ? '.html,.htm,.zip' : '.opml,.xml'} disabled={busy}
        onChange={event => {
          const file = event.target.files?.[0]
          if (file) void preview(file)
        }} />
    </label>}
    {busy && <p role="status">{report ? 'Saving import…' : 'Preparing preview…'}</p>}
    {error && <p role="alert" className="error">{error}</p>}
    {report && <section className="import-report" aria-labelledby="import-result-heading">
      <h3 id="import-result-heading">{done ? 'Import complete' : 'Import preview'}</h3>
      <dl>
        <div><dt>{done ? 'Imported' : 'New'} {label}</dt><dd>{report.added}</dd></div>
        <div><dt>{done ? 'Created folders' : 'New folders'}</dt><dd>{report.folders_created}</dd></div>
        <div><dt>Duplicates</dt><dd>{report.duplicates}</dd></div>
        <div><dt>Invalid or unsupported</dt><dd>{report.invalid + (parsed?.skipped ?? 0)}</dd></div>
      </dl>
      {!done && !!folderPaths.length && <details><summary>Folders in file</summary>
        <ul>{folderPaths.map((path, index) => <li key={index}>{path || 'Unnamed folder'}</li>)}</ul>
        {parsed && parsed.records.folders.length > folderPaths.length && <p>First {folderPaths.length} folders shown.</p>}
      </details>}
      {!done && !!sample.length && <details><summary>{sample.length} {label} to import</summary>
        <ul>{sample.map((item, index) => <li key={index}>{item}</li>)}</ul>
      </details>}
      {!!issues.length && <details open><summary>Skipped items</summary>
        <ul>{issues.map((issue, index) => <li key={index}><strong>{issue.label}</strong><br />{issue.message}</li>)}</ul>
        {totalIssues > issues.length && <p>First {issues.length} of {totalIssues} issues shown.</p>}
      </details>}
    </section>}
    <footer>
      <button className={done ? 'primary' : 'secondary'} type="button" onClick={close} disabled={busy}>{done ? 'Done' : 'Cancel'}</button>
      {!done && <button className="primary" type="button" onClick={() => void apply()}
        disabled={busy || !report || !(report.added || report.folders_created)}>Import</button>}
    </footer>
  </dialog>
}
