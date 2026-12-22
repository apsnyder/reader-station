import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ArrowRight, ChevronDown, ChevronRight, Shield } from 'lucide-react'
import { api, requestError } from './client'
import type { components, paths } from './api-schema'
import { formatBytes } from './format-bytes'
import './account-admin.css'

export const accountAdminPath = '/account/admin'
const pageSize = 25
type Account = components['schemas']['AccountSummary']

export function AccountAdmin() {
  const [page, setPage] = useState(0)
  const [feedback, setFeedback] = useState('')
  const client = useQueryClient()
  const accounts = useQuery({
    queryKey: ['reader-admin-accounts', page],
    retry: false,
    queryFn: async () => {
      const result = await api.GET('/api/admin/reader-accounts', { params: { query: { offset: page * pageSize, limit: pageSize } } })
      if (!result.data) throw requestError(result.error, 'Reader accounts could not be loaded.')
      return result.data
    },
  })
  const change = useMutation({
    mutationFn: async ({ account, disabled }: { account: Account, disabled: boolean }) => {
      const result = await api.PUT('/api/admin/reader-accounts/{account}/suspension', {
        params: { path: { account: account.account } }, body: { disabled },
      })
      if (!result.data) throw requestError(result.error, 'Account access could not be changed.')
      return result.data
    },
    onSuccess: async (account) => {
      setFeedback(`${account.name ?? 'Account'} is now ${account.disabled_at ? 'suspended' : 'active'}.`)
      await Promise.all([
        client.invalidateQueries({ queryKey: ['reader-admin-accounts'] }),
        client.invalidateQueries({ queryKey: ['reader-admin-audit-log'] }),
      ])
    },
  })
  return <section className="account-page reader-admin">
    <header>
      <h1><Shield size={25} aria-hidden="true" /> Reader administration</h1>
      <p>Review per-account usage, set quotas, and temporarily suspend or re-enable access.</p>
    </header>
    {accounts.isPending && <p role="status">Loading accounts…</p>}
    {accounts.error && <p className="error" role="alert">{accounts.error.message}</p>}
    {change.error && <p className="error" role="alert">{change.error.message}</p>}
    {feedback && <p role="status">{feedback}</p>}
    {accounts.data?.length === 0 && <p>No Reader accounts on this page.</p>}
    {accounts.data?.map(account => <article className="account-card reader-admin-account" key={account.account}>
      <div className="reader-admin-account-heading">
        <div>
          <h2>{account.name || 'Reader account'}</h2>
          <p className="reader-admin-account-key">Account ID: <code>{account.account}</code></p>
          <p className="reader-admin-last-sign-in">Last sign-in: {account.last_signed_in_at
            ? <time dateTime={account.last_signed_in_at}>{new Date(account.last_signed_in_at).toLocaleString()}</time>
            : 'Not recorded'}</p>
        </div>
        <span className="reader-admin-state">{account.is_admin ? 'Administrator' : account.disabled_at ? 'Suspended' : 'Active'}</span>
      </div>
      <dl className="reader-admin-usage">
        <div><dt>Subscriptions</dt><dd>{account.subscriptions}</dd></div>
        <div><dt>Bookmarks</dt><dd>{account.bookmarks}</dd></div>
        <div><dt>Saved items</dt><dd>{account.saved_items}</dd></div>
        <div><dt>Stored files and images</dt><dd>{formatBytes(account.stored_bytes)}</dd></div>
      </dl>
      <AccountQuotas account={account} />
      {!account.is_admin && <div className="reader-admin-actions">
        <button className={account.disabled_at ? 'secondary' : 'secondary reader-admin-suspend'} type="button" disabled={change.isPending} onClick={() => {
          const disabled = !account.disabled_at
          const name = account.name || 'this Reader account'
          if (!window.confirm(disabled
            ? `Suspend ${name}? This signs them out and pauses account access and application keys without deleting data.`
            : `Re-enable ${name}? Any unrevoked application keys will work again.`)) return
          setFeedback('')
          change.mutate({ account, disabled })
        }}>{account.disabled_at ? 'Re-enable account' : 'Suspend account'}</button>
      </div>}
    </article>)}
    {(page > 0 || accounts.data?.length === pageSize) && <nav className="reader-admin-actions" aria-label="Account pages">
      <button type="button" className="secondary" disabled={page === 0 || accounts.isPending}
        onClick={() => setPage(page - 1)}><ArrowLeft size={16} aria-hidden="true" /> Previous</button>
      <button type="button" className="secondary" disabled={accounts.data?.length !== pageSize || accounts.isPending}
        onClick={() => setPage(page + 1)}>Next <ArrowRight size={16} aria-hidden="true" /></button>
    </nav>}
    <AuditLog />
  </section>
}

type LimitMode = 'default' | 'custom' | 'unlimited'
type LimitDraft = { mode: LimitMode, amount: string }

function limitDraft(value: number | null): LimitDraft {
  if (value === null) return { mode: 'default', amount: '' }
  if (value === 0) return { mode: 'unlimited', amount: '' }
  return { mode: 'custom', amount: String(value) }
}

function limitLabel(value: number, unit: string) {
  return value === 0 ? 'Unlimited' : `${value.toLocaleString()} ${unit}`
}

function quotaSummary(value: number | null, fallback: number, unit: string) {
  return value === null ? `Default (${limitLabel(fallback, unit)})` : limitLabel(value, unit)
}

function draftValue(draft: LimitDraft, maximum: number, field: string) {
  if (draft.mode === 'default') return null
  if (draft.mode === 'unlimited') return 0
  const value = Number(draft.amount)
  if (!/^\d+$/.test(draft.amount) || !Number.isInteger(value) || value < 1 || value > maximum) {
    throw new Error(`${field} must be a whole number from 1 to ${maximum.toLocaleString()}.`)
  }
  return value
}

function QuotaField({ title, unit, fallback, maximum, draft, onChange }: {
  title: string, unit: string, fallback: number, maximum: number, draft: LimitDraft,
  onChange: (draft: LimitDraft) => void,
}) {
  return <fieldset>
    <legend>{title}</legend>
    <label>Limit type
      <select value={draft.mode} onChange={event => {
        onChange({ ...draft, mode: event.currentTarget.value as LimitMode })
      }}>
        <option value="default">Default ({limitLabel(fallback, unit)})</option>
        <option value="custom">Custom</option>
        <option value="unlimited">Unlimited</option>
      </select>
    </label>
    {draft.mode === 'custom' && <label>{title} ({unit})
      <input type="number" inputMode="numeric" min={1} max={maximum} step={1} required
        value={draft.amount} onChange={event => onChange({ ...draft, amount: event.currentTarget.value })} />
    </label>}
  </fieldset>
}

function AccountQuotas({ account }: { account: Account }) {
  const [feeds, setFeeds] = useState<LimitDraft | null>(null)
  const [space, setSpace] = useState<LimitDraft | null>(null)
  const [feedback, setFeedback] = useState('')
  const [validation, setValidation] = useState('')
  const client = useQueryClient()
  const update = useMutation({
    mutationFn: async (body: { feed_limit: number | null, storage_limit_mib: number | null }) => {
      const result = await api.PUT('/api/admin/reader-accounts/{account}/quotas', {
        params: { path: { account: account.account } }, body,
      })
      if (!result.data) throw requestError(result.error, 'Account quotas could not be saved.')
      return result.data
    },
    onSuccess: async (result) => {
      client.setQueriesData<Account[]>({ queryKey: ['reader-admin-accounts'] },
        cached => cached?.map(item => item.account === result.account ? result : item))
      setFeeds(null)
      setSpace(null)
      setFeedback('Account quotas saved.')
      await Promise.all([
        client.invalidateQueries({ queryKey: ['reader-admin-accounts'] }),
        client.invalidateQueries({ queryKey: ['reader-admin-audit-log'] }),
      ])
    },
  })
  const feedDraft = feeds ?? limitDraft(account.feed_limit)
  const spaceDraft = space ?? limitDraft(account.storage_limit_mib)
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setValidation('')
    setFeedback('')
    try {
      update.mutate({
        feed_limit: draftValue(feedDraft, 100_000, 'Maximum feeds'),
        storage_limit_mib: draftValue(spaceDraft, 1_048_576, 'Storage quota'),
      })
    } catch (error) {
      setValidation(error instanceof Error ? error.message : 'Enter valid account quotas.')
    }
  }
  const edit = (setDraft: (value: LimitDraft) => void, draft: LimitDraft) => {
    setDraft(draft)
    setFeedback('')
    setValidation('')
    update.reset()
  }

  return <details className="reader-admin-quotas">
    <summary>
      <span className="reader-admin-quota-summary">
        <strong>Quotas</strong>
        <span>Feeds: {quotaSummary(account.feed_limit, account.default_feed_limit, 'feeds')}</span>
        <span>Storage: {quotaSummary(account.storage_limit_mib, account.default_storage_limit_mib, 'MiB')}</span>
      </span>
      <ChevronRight className="reader-admin-quota-chevron reader-admin-quota-chevron-closed" size={20} aria-hidden="true" />
      <ChevronDown className="reader-admin-quota-chevron reader-admin-quota-chevron-open" size={20} aria-hidden="true" />
    </summary>
    <form onSubmit={submit} aria-label="Account quotas">
      <fieldset className="reader-admin-quota-fields" disabled={update.isPending}>
        <legend className="reader-admin-quota-help">Storage quota covers private documents and uploaded feed images only.</legend>
        <QuotaField title="Maximum feeds" unit="feeds" fallback={account.default_feed_limit}
          maximum={100_000} draft={feedDraft} onChange={draft => edit(setFeeds, draft)} />
        <QuotaField title="Storage quota" unit="MiB" fallback={account.default_storage_limit_mib}
          maximum={1_048_576} draft={spaceDraft} onChange={draft => edit(setSpace, draft)} />
      </fieldset>
      {(validation || update.error) && <p className="error" role="alert">{validation || update.error?.message}</p>}
      {feedback && <p role="status">{feedback}</p>}
      <button type="submit" className="secondary" disabled={update.isPending || (!feeds && !space)}>
        {update.isPending ? 'Saving…' : 'Save quotas'}
      </button>
    </form>
  </details>
}

type AuditQuery = NonNullable<paths['/api/admin/reader-accounts/audit-log']['get']['parameters']['query']>
type AuditCategory = 'all' | NonNullable<AuditQuery['category']>
const auditCategories: { value: AuditCategory, label: string }[] = [
  { value: 'all', label: 'All events' },
  { value: 'sign_in', label: 'Sign-in activity' },
  { value: 'account_change', label: 'Account changes' },
]

function eventLabel(action: string) {
  switch (action) {
    case 'suspend': return 'Account suspended'
    case 'reactivate': return 'Account re-enabled'
    case 'quotas_changed': return 'Quotas changed'
    case 'sign_in': return 'Signed in'
    case 'sign_in_failed': return 'Sign-in failed'
    case 'sign_out': return 'Signed out'
  }
  if (action.startsWith('export:')) return `Data exported: ${action.slice(7)}`
  if (action.startsWith('delete:')) return `Data deleted: ${action.slice(7)}`
  return action
}

function reasonLabel(reason: string) {
  switch (reason) {
    case 'authorization_denied': return 'Authorization denied'
    case 'identity_unavailable': return 'Identity service unavailable'
    case 'invalid_response': return 'Invalid sign-in response'
    case 'account_suspended': return 'Account suspended'
    default: return reason
  }
}

type AuditEvent = components['schemas']['AuditEvent']

function auditIdentity(name: string | null, id: string | null) {
  return name || (id ? <code title={id}>{id.slice(0, 12)}…</code> : 'Unknown account')
}

function eventDescription(event: AuditEvent) {
  const distinctTarget = event.target && event.target !== event.actor
  return <>
    {(event.actor || event.actor_name) && <strong>{auditIdentity(event.actor_name, event.actor)}</strong>}
    {distinctTarget && <> → {auditIdentity(event.target_name, event.target)}</>}
    {event.reason && <span className="reader-audit-reason">
      {(event.actor || event.actor_name) && ' · '}{reasonLabel(event.reason)}
    </span>}
    {!event.actor && !event.actor_name && !distinctTarget && !event.reason && 'Not recorded'}
  </>
}

const auditDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
const auditTime = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit', second: '2-digit' })

function AuditLog() {
  const [category, setCategory] = useState<AuditCategory>('all')
  const [cursors, setCursors] = useState<(number | undefined)[]>([undefined])
  const beforeId = cursors.at(-1)
  const audit = useQuery({
    queryKey: ['reader-admin-audit-log', category, beforeId],
    retry: false,
    queryFn: async () => {
      const result = await api.GET('/api/admin/reader-accounts/audit-log', {
        params: { query: { category: category === 'all' ? undefined : category, before_id: beforeId, limit: pageSize } },
      })
      if (!result.data) throw requestError(result.error, 'Audit events could not be loaded.')
      return result.data
    },
  })
  const next = audit.data?.next_before_id
  return <section className="reader-admin-audit" aria-labelledby="reader-admin-audit-heading">
    <div className="reader-admin-audit-heading">
      <div>
        <h2 id="reader-admin-audit-heading">Audit Log</h2>
        <p>Sign-in activity and changes to Reader accounts, newest first.</p>
      </div>
      <label>Event type
        <select value={category} onChange={event => {
          setCategory(event.currentTarget.value as AuditCategory)
          setCursors([undefined])
        }}>
          {auditCategories.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
    </div>
    {audit.isPending && <p role="status">Loading audit events…</p>}
    {audit.error && <p className="error" role="alert">{audit.error.message}</p>}
    {audit.data?.events.length === 0 && <p>No audit events match this filter.</p>}
    {!!audit.data?.events.length && <div className="reader-audit-table-wrap">
      <table className="reader-audit-table" aria-label="Reader audit events">
        <thead><tr>
          <th scope="col" className="reader-audit-category">Category</th>
          <th scope="col" className="reader-audit-event">Event</th>
          <th scope="col">Description</th>
          <th scope="col" className="reader-audit-date">Date / Time</th>
        </tr></thead>
        <tbody>{audit.data.events.map(event => {
          const date = new Date(event.created_at)
          const signIn = ['sign_in', 'sign_in_failed', 'sign_out'].includes(event.action)
          return <tr key={event.id}>
            <td className="reader-audit-category">{signIn ? 'Sign-in' : 'Account'}</td>
            <th scope="row" className="reader-audit-event">{eventLabel(event.action)}</th>
            <td className="reader-audit-description">{eventDescription(event)}</td>
            <td className="reader-audit-date">
              <time dateTime={event.created_at}>
                <span>{auditDate.format(date)}</span>{' '}<span>{auditTime.format(date)}</span>
              </time>
            </td>
          </tr>
        })}</tbody>
      </table>
    </div>}
    {(cursors.length > 1 || next != null) && <nav className="reader-admin-actions" aria-label="Audit log pages">
      <button type="button" className="secondary" disabled={cursors.length <= 1 || audit.isPending}
        onClick={() => setCursors(previous => previous.slice(0, -1))}><ArrowLeft size={16} aria-hidden="true" /> Newer events</button>
      <button type="button" className="secondary" disabled={next == null || audit.isPending}
        onClick={() => { if (next != null) setCursors(previous => [...previous, next]) }}>Older events <ArrowRight size={16} aria-hidden="true" /></button>
    </nav>}
  </section>
}
