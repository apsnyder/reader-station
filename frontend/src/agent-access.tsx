import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy } from 'lucide-react'
import { api, requestError } from './client'
import { useSubscriptions } from './feed-catalog'
import type { components } from './api-schema'

type Scope = components['schemas']['CredentialInput']['scopes'][number]
type TokenKind = components['schemas']['CredentialView']['kind']
const options: { scope: Scope, label: string, description: string }[] = [
  { scope: 'read', label: 'Read', description: 'List and read permitted content.' },
  { scope: 'manage', label: 'Manage', description: 'Add, edit, and organize resources.' },
  { scope: 'publish', label: 'Publish', description: 'Publish and revise virtual articles.' },
]
const credentialsKey = ['mcp-credentials']

export function ApplicationKeys() {
  const client = useQueryClient()
  const [name, setName] = useState('')
  const [kind, setKind] = useState<TokenKind>('mcp')
  const [scopes, setScopes] = useState<Scope[]>(['read'])
  const [feedId, setFeedId] = useState('')
  const [copied, setCopied] = useState(false)
  const [copyError, setCopyError] = useState(false)
  const feeds = useSubscriptions()
  const virtualFeeds = feeds.data?.filter(feed => feed.kind === 'virtual') ?? []
  const credentials = useQuery({
    queryKey: credentialsKey,
    queryFn: async () => {
      const result = await api.GET('/api/mcp-credentials')
      if (!result.data) throw requestError(result.error, 'Credentials could not be loaded.')
      return result.data
    },
  })

  const create = useMutation({
    gcTime: 0,
    mutationFn: async () => {
      const result = await api.POST('/api/mcp-credentials', { body: {
        kind, name, scopes: kind === 'api' ? ['read'] : scopes, feed_id: kind === 'mcp' && feedId ? feedId : null,
      } })
      if (!result.data) throw requestError(result.error, 'Token could not be created.')
      return result.data
    },
    onSuccess: () => {
      setCopied(false)
      setCopyError(false)
      setName('')
      void client.invalidateQueries({ queryKey: credentialsKey })
    },
  })

  const revoke = useMutation({
    mutationFn: async (id: string) => {
      const result = await api.DELETE('/api/mcp-credentials/{credential_id}', { params: { path: { credential_id: id } } })
      if (!result.response.ok) throw requestError(result.error, 'Credential could not be revoked.')
      return id
    },
    onSuccess: id => {
      if (create.data?.id === id) create.reset()
      void client.invalidateQueries({ queryKey: credentialsKey })
    },
  })

  function issue(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    create.mutate()
  }

  async function copy() {
    if (!create.data) return
    try {
      await navigator.clipboard.writeText(create.data.token)
      setCopied(true)
      setCopyError(false)
    } catch {
      setCopyError(true)
    }
  }

  return <section className="agent-access" aria-label="Application keys">
    <div className="access-panels">
      <section className="account-card" aria-labelledby="create-token-heading">
        <h2 id="create-token-heading">Create a token</h2>
        {create.data ? <div className="agent-token">
          <label>New {create.data.kind === 'mcp' ? 'MCP' : 'API'} token
            <input readOnly value={create.data.token} onFocus={event => event.target.select()} spellCheck={false} />
          </label>
          <p>Copy this token now. It is shown once.</p>
          <div className="feed-actions">
            <button type="button" className="secondary" onClick={copy}><Copy size={16} aria-hidden="true" />Copy token</button>
            <button type="button" className="secondary" onClick={() => create.reset()}>Done</button>
          </div>
          {copied && <p role="status">Token copied.</p>}
          {copyError && <p className="error" role="alert">Clipboard is unavailable. Select the token and copy it manually.</p>}
        </div> : <form onSubmit={issue}>
          <label>Token type
            <select value={kind} onChange={event => setKind(event.target.value as TokenKind)}>
              <option value="mcp">MCP</option>
              <option value="api">API</option>
            </select>
          </label>
          <label>Token name<input required maxLength={80} value={name} onChange={event => setName(event.target.value)} /></label>
          {kind === 'mcp' ? <>
            <label>Virtual feed restriction
              <select value={feedId} onChange={event => {
                const id = event.target.value
                setFeedId(id)
                if (id) setScopes(current => current.filter(scope => scope !== 'manage'))
              }}>
                <option value="">Account-wide</option>
                {virtualFeeds.map(feed => <option key={feed.id} value={feed.id}>{feed.title}</option>)}
              </select>
            </label>
            {feeds.error && <p className="error" role="alert">{feeds.error.message}</p>}
            <fieldset className="organization-tags">
              <legend>Scopes</legend>
              {options.map(({ scope, label, description }) => <label className="agent-scope" key={scope}>
                <input type="checkbox" checked={scopes.includes(scope)} disabled={!!feedId && scope === 'manage'}
                  onChange={event => {
                    const checked = event.target.checked
                    setScopes(current => checked ? [...current, scope] : current.filter(value => value !== scope))
                  }} />
                <span>{label}<small>{description}</small></span>
              </label>)}
            </fieldset>
          </> : <p>API tokens have read access to your bookmarks, feeds, saved items, folders, and tags.</p>}
          {create.error && <p className="error" role="alert">{create.error.message}</p>}
          <button type="submit" className="primary" disabled={create.isPending || (kind === 'mcp' && scopes.length === 0)}>Create token</button>
        </form>}
      </section>
      <section className="account-card" aria-labelledby="tokens-heading">
        <h2 id="tokens-heading">Your tokens</h2>
        {credentials.isPending && <p role="status">Loading tokens…</p>}
        {credentials.data?.length === 0 && <p>No tokens yet.</p>}
        {credentials.error && <p className="error" role="alert">{credentials.error.message}</p>}
        {revoke.error && <p className="error" role="alert">{revoke.error.message}</p>}
        {!!credentials.data?.length && <ul className="agent-credentials">
          {credentials.data.map(row => <li key={row.id}>
            <div><strong>{row.name}</strong><small>{row.kind === 'mcp' ? 'MCP' : 'API'} · {row.revoked_at ? 'Revoked' : row.scopes.join(', ')}
              {row.feed_id && ` · ${virtualFeeds.find(feed => feed.id === row.feed_id)?.title ?? 'Virtual feed'}`}</small></div>
            {!row.revoked_at && <button className="secondary danger" type="button" disabled={revoke.isPending}
              aria-label={`Revoke ${row.name}`} onClick={() => revoke.mutate(row.id)}>Revoke</button>}
          </li>)}
        </ul>}
      </section>
    </div>
    <section className="access-connection" aria-labelledby="connection-heading">
      <h2 id="connection-heading">Connect a client</h2>
      <dl>
        <div><dt>MCP endpoint</dt><dd><code>{window.location.origin}/mcp</code></dd></div>
        <div><dt>API base URL</dt><dd><code>{window.location.origin}/api/v1</code></dd></div>
        <div><dt>Request header</dt><dd><code>Authorization: Bearer &lt;token&gt;</code></dd></div>
      </dl>
    </section>
  </section>
}
