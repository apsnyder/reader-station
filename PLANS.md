# Reader Station proposal and implementation plan

Reader Station combines a subscription reader, a bookmark manager, and a read-it-later service in one responsive web app. **Feeds** collect new material. **Bookmarks** organize links worth keeping. **Read Later** holds pages and documents you want to sit down and read. A user can bookmark an item from a feed, then add it to Read Later for offline reading. Keep shared metadata, tags, and navigation consistent across these workflows.

Use **Reader Station** and the `reader-station` slug during development. Public name, domain, and store availability are release decisions.

## Delivery phases

| Phase | Scope | Acceptance |
| --- | --- | --- |
| 1. RSS, bookmarks, and MCP | RSS and Atom reader, bookmark manager, HTML bookmark interchange, OPML, OIDC and single-user modes, and MCP access to read and manage feeds and bookmarks. | Import and round-trip nested feed and bookmark archives. Through MCP, read existing content, add and organize an RSS subscription and a bookmark, and create a virtual feed and publish and revise a cited digest. Verify these changes in the web UI and exercise both sign-in modes. |
| 2. Read Later and documents | Dedicated queue for web pages, Feed articles, PDFs, and DRM-free EPUBs. Include folders, tags, offline reading, progress, page bookmarks, and document navigation. | Save from Feed and by URL. Organize items into one folder and any number of tags, and browse saved items together in a folder tree. Reopen cached articles and documents offline. Navigate using links, contents, or thumbnails in PDF and EPUB. Resume saved positions and download the original files. |
| 3. Email newsletters | Dedicated intake address, selective forwarding, newsletter grouping, and a review flow for unfamiliar senders and confirmations. | Deliver a directly subscribed issue and a forwarded issue with readable formatting. Confirm a test subscription and verify retries produce one item. |

Chrome capture, Apple Share extensions, X bookmark sync, and full native reader apps remain follow-on work. Keep the API reusable across the web, browser extensions, and future native clients.

## Installable web app in 0.15.0

Install from the account menu or browser controls, launch in a standalone window, and open section shortcuts where supported. Verify cold launches on every application route without a connection, offline reading of downloaded articles, PDFs, and EPUBs, recovery on reconnect, and user-controlled upgrades that retain downloads and reading positions. Full offline Feeds and Bookmarks data, queued edits, and push notifications remain future work.

## Publisher Accounts and Automatic article opening

**Status** — Proposed work after 0.15.0. Deliver the web app and extension first. No companion computer, always-on personal browser, or native client is required for server connectors or for reading a previously captured article. A first capture through an extension does require a compatible, signed-in browser.

### Reader experience

1. In **Settings → Publisher Accounts**, choose a publisher and a supported method. Paste a private subscriber feed, authorize an API connection, or connect with OAuth. Explain which articles can be retrieved, when background retrieval runs, and what can be stored. Show a masked account label, connection status, last success, linked subscriptions, and actions to test, reconnect, disconnect, or clear copies.
2. In **Add Feed** and **Feed info**, link a subscription to a connection owned by the current user. Allow one connection to cover multiple publications and explicit selection between accounts at the same publisher. Match only verified publisher domains and publication identifiers. Never assume a login covers every publication on a platform.
3. Offer **Automatic** as the proposed default for new subscriptions. Preserve existing opening choices and offer an explicit switch for existing subscriptions. Keep per-article overrides for feed text, public web text, browser session, and original site. Show the source used and a discreet progress or reconnect message in Reader. Keep read state, position, and the original link when a better copy arrives.
4. On any device, opening an article should reuse the owner's permitted full copy immediately. Distinguish this server cache from **Keep offline** on one device. On an uncached phone without a compatible extension, show the available excerpt, connection options, and a publisher link. Offer to retry when another device has supplied the copy. Never require a desktop to be online to serve a cached copy.

### How Automatic resolves an article

| Priority | Decision | Fallback |
| --- | --- | --- |
| 1 | Authorize the item and connection, then use a current full copy for this account and edition. Recheck expiry and retention policy on every read. | Revalidate stale copies when required. Discard revoked access. |
| 2 | Use complete, authorized feed content already ingested. Prefer the subscriber edition over a public excerpt. | If incomplete, try the linked private feed and authorized article API in the publisher's supported order. OAuth supplies authorization to an API where offered. |
| 3 | For public articles, reuse the bounded public Reader fetch when appropriate. | For subscriber articles without a complete response, ask the approved local web extension on article open. Skip unavailable methods promptly. |
| 4 | If separately enabled and permitted, try an isolated server browser when the extension cannot supply the article. | On denied access, stop authenticated attempts for that connection. On a challenge, request interactive sign-in. |
| 5 | Keep the best available permitted text and the original link. | Explain whether to retry, sign in, grant site permission, or open the publisher. |

Each connector reports full, partial, sign-in required, denied, unsupported, rate limited, or temporary failure, with provenance and applicable storage limits. Prefer explicit provider completeness signals. Detect login pages, consent screens, clipped previews, and unrelated redirects. Treat uncertain text as partial. Never replace a valid full copy with a teaser. Respect refusal, rate limits, and challenges across all methods. Do not bypass publisher controls or infer retrieval rights from a paid account alone.

### Private storage and service boundaries

- **Account ownership.** Keep publisher connections separate from Reader Station sign-in. Scope connection, subscription binding, private source, edition, capture request, and job records to the authenticated account. Validate ownership on creation, read, update, deletion, and worker execution. Use the same boundaries for the single-user identity. Public sources can stay shared. Private feed metadata, URLs, enclosures, and bodies must never enter shared ingestion or deduplication.
- **Article identity.** Associate a private rendition with an account, stable article identity, publisher edition, and connection or grant. Prefer provider IDs and explicit source mappings. Use validated original links conservatively, preserve meaningful query parameters, and never merge by headline. Show one timeline entry for matched public and subscriber copies. Keep independent reading state across accounts.
- **Secrets.** Treat private feed URLs as credentials. Validate them directly in a private worker without public discovery. Use encrypted secret storage with keys outside the database, rotation, and redacted diagnostics. Queue opaque IDs only. Restrict authenticated requests to approved destinations, check redirects, and enforce existing network and size limits. Keep secrets out of browser responses, OPML, logs, analytics, and backups. Follow the [OWASP secrets guidance](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html).
- **OAuth.** Follow [RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html). Use authorization code with PKCE, exact registered callbacks, short-lived single-use state bound to the initiating user and provider, and minimal read scopes. Handle token refresh under a per-connection lock, rotation, revocation, and reconnect. Keep publisher tokens server-side and separate from app login and extension credentials.
- **Private cache.** After any successful full retrieval, sanitize and store structured Reader content for the owner where permitted. Track source, revision, retrieval time, expiry, and retention rules. Apply private access checks to media and search as well as text. Serve through authenticated endpoints with no shared HTTP or service worker caching. Exclude private content from global search, catalog suggestions, MCP, and ordinary exports. Where storage is prohibited, provide permitted live viewing or the publisher link and explain the limitation.
- **Lifecycle.** Bound storage by account and honor publisher expiry. Refresh atomically and retain a valid prior copy on temporary errors. On disconnect or revocation, invalidate the connection generation, cancel pending work, revoke credentials, and remove dependent copies by default. Reject late uploads. Offer user-initiated clearing and include deletion in account cleanup. Clear local data on sign-out. Design offline expiry and Read Later retention explicitly before allowing private downloads or copies.
- **Scale.** Keep web processes stateless. Use durable workers, idempotent writes, and a single in-flight fetch per account, edition, and connection. Prioritize interactive reads over opt-in background work. Enforce per-user quotas, per-publisher limits, bounded retries with backoff, and fairness across tenants. Track latency, cache hits, queue depth, and failure categories without recording content or secret URLs.

### Delivery order and acceptance gates

1. **Connection model and private feeds.** Inventory publisher capabilities, retention rights, and test subscriptions. Build settings, private polling, cache, and Automatic together. Verify two users following the same public story see their own editions and unread state. Test identical URLs, mismatched accounts, deletion, replayed jobs, redirects, and export redaction. Preserve existing subscriptions through upgrade and rollback.
2. **Authorized APIs and OAuth.** Pilot one documented provider that grants subscriber article access. Support interactive lookup and permitted background updates. Verify callback binding, expired tokens, concurrent refresh, revoked grants, partial results, and rate limits. Document which providers support discovery only, full content, and background access.
3. **Web extension fallback.** Extend Safari first and share the capture protocol with Chromium. Keep existing browser-only mode available. Obtain explicit approval for each publisher and for syncing newly captured text to the account. Issue a short-lived, single-use request bound to the account, article, and approved origin. Validate the final page and bounded content again on the server. Never upload cookies, passwords, form data, scripts, or raw pages. Minimize tab disruption and close only extension-created tabs. Test cancellation, navigation, missing permissions, and expired sessions. Capture on desktop, close that browser, and reopen on an iPhone PWA. Verify a second user cannot retrieve the copy or its media.
4. **Multi-user release gate.** Exercise parallel readers, worker restarts, cache evictions, backups, restore, and account removal with synthetic publishers. Confirm no private data leaks through shared feeds, APIs, logs, or offline caches. Ship behind per-connector switches with observable errors, a rollback path, and documented reconnect instructions.
5. **Optional remote browser pilot.** Evaluate only publishers that allow this use. Run separately from web and public ingestion, disabled by default, with isolated per-user profiles, encrypted persistent state, restricted network access, resource limits, and idle shutdown. Require a short-lived authenticated interactive session for login and MFA. Never copy personal browser cookies. Start on demand, then test opt-in automatic retrieval of new items within provider rules. Measure success, latency, per-user cost, and isolation under load. Stop on challenges or revoked access. Keep the feature optional if reliability or isolation falls short.
6. **Native clients later.** Reuse the same connection, resolution, and private cache APIs on iOS and macOS. Evaluate device-local publisher sessions and Share extensions after the web extension workflow is proven. Keep the PWA independently usable.

## Phase 1 foundation

Phase 1 implements the responsive workspace, OIDC and single-user modes, and the standalone and Helm runtimes. RSS and Atom intake includes conditional background polling, a chronological Feeds view with a new-items indicator, and an article Reader with original links and per-account read status. Nested folders and tags organize Bookmarks and Feeds. Bookmark HTML and Safari ZIP import and OPML interchange preserve folder hierarchies, preview imports, and report duplicates. Reader includes adjustable type size, Light, Dark, and Sepia themes, synced reading position, and per-subscription defaults for RSS content, extracted public publisher text, signed-in Safari extraction, and direct publisher links. Settings issues revocable MCP credentials for reading, management, and virtual-feed publishing. Agents can publish and revise attributed, cited articles that appear in Feeds and Reader.

## Phase 1 product and interface

- Use a top header with the logo and **Reader Station** on the left and the signed-in user icon and menu on the right. Put Feeds, Bookmarks, and Read Later in the header. Dedicate the sidebar to the active section and keep it accessible on narrow screens. Let readers expand feed folders to open subscriptions and edit them from the timeline. Show optional unread totals beside subscriptions and folders, including nested feeds. Use the timeline’s unread count as its unread filter. Keep the toolbar visible on scroll and load further articles automatically. Support Mark All as Read with age options and Undo for the filtered timeline. Keep subscription management in All Feeds and tag filters in the toolbar.
- Use a restrained visual design, readable typography, clear selection and focus states, and a generous reading column. Provide Light, Dark, and System with sun, moon, and monitor icons, respectively. Default to System and follow changes in the operating system preference. Sync display and Reader preferences by account with separate mobile and desktop profiles. Give icon controls accessible labels and keyboard operation.
- Support manual bookmark saves, HTML import and export, and import from Safari browsing-data ZIP archives. Extract only recognized bookmark entries locally in the browser and send only bookmark records to the service. Test Chrome HTML, Safari HTML, and Safari ZIP with nested folders, empty folders, escaped titles, and non-ASCII names. Preview imports, report skipped entries, and verify exported HTML can be reimported. [Chrome bookmark export](https://support.google.com/chrome/answer/96816?hl=en) · [Safari browsing-data export](https://support.apple.com/guide/safari/export-browsing-data-ibrwebf10132/mac)
- Offer a shared, searchable feed catalog in Add Feed and Explore. Suggest additional feeds from bookmarked sites and subscribed publishers. Protect global updates with a dedicated API token.
- Support RSS and Atom subscription intake and OPML import and export with folders. Give RSS, Atom, and AI-created virtual feeds the same navigation and organization. Bookmarks and feeds can each have zero or more arbitrary, user-created tags independent of their folder placement. Expose tag filters in both sections.
- Open feed items in Reader with readable text and a link to open the original in a new tab. Offer extracted publisher text for public pages and a source-first preference for excerpt-only feeds. Allow bookmarks to open their saved URL. Phase 2 adds the separate read-it-later queue and saved-page reading workflow.

### Phase 1 MCP and API capabilities

| Resource | Read | Manage |
| --- | --- | --- |
| RSS and Atom | List subscriptions and read their settings and ingested articles. Filter by folder or tag. | Subscribe by feed URL, edit subscription settings, move subscriptions between folders, and assign or remove tags. |
| Bookmarks | List and read saved links and their metadata. Filter by folder or tag. | Save a URL, edit its URL and metadata, move it between folders, and assign or remove tags. |
| Virtual feeds | List and read virtual feeds and their entries alongside subscriptions. | Create a feed, update its metadata or organization, and publish or revise entries. |
| Folders and tags | List the existing bookmark and feed folders and user-created tags. | Create and rename folders or tags used to organize the agent's authorized resources. |

Use the same account and resource permissions for the web UI, API, and MCP. Grant read, management, and virtual-feed publishing access independently. An agent can organize an RSS subscription in Reader Station while article content comes from the publisher. Preserve authorship and source references on virtual entries, audit writes, and make retried publishes idempotent. Verify a read-only agent and an agent limited to a designated virtual feed alongside the management workflow.

## Authentication and deployment

- Support OIDC with configurable issuer, client, public URL, and credentials supplied at runtime. Also support an explicit no-authentication mode for one shared local user. Use a private endpoint or trusted access layer for single-user deployments. Remote MCP requires its own authorized credentials in both modes.
- Keep the source checkout self-contained and suitable for public release. It owns app code, image definitions, portable configuration, and a reusable Helm chart. Put site-specific identity, DNS, ingress, and storage values in a separate deployment repository. Keep credentials in runtime secret stores.
- Ship standalone Docker and Helm installs in Phase 1. Standalone runs the UI, API, MCP, and ingestion worker in one app container. Compose supplies PostgreSQL with persistent storage by default. A plain `docker run` install can use an existing PostgreSQL server. Helm runs the web and worker separately from the same image.
- Verify a fresh standalone install, feed polling without a separate worker container, data persistence after replacing the app container, and a documented upgrade and restore. Persist documents and private feed images on the standalone volume. Helm requires a private S3-compatible bucket or an existing shared writable claim for web and worker.

## Technology stack

| Layer | Choice | Role |
| --- | --- | --- |
| Web | React 19, TypeScript, Vite, React Router, TanStack Query, and CSS custom properties | Build the feed and bookmark workspace as a single-page app. Use the query cache for server state and CSS tokens for light and dark themes. [Vite features](https://vite.dev/guide/features.html) · [TanStack Query](https://tanstack.com/query/latest/docs/framework/react/overview) |
| API | Python 3.14, FastAPI, Pydantic, and Uvicorn | Serve the built web app and `/api` from one origin. Generate TypeScript API types from OpenAPI so clients and request schemas stay in sync. [Python support](https://devguide.python.org/versions/) · [FastAPI features](https://fastapi.tiangolo.com/features/) |
| Data | PostgreSQL 18, SQLAlchemy, psycopg 3, and Alembic | Store accounts, subscriptions, items, bookmarks, folders, tags, and search indexes. Manage schema changes explicitly. Use PostgreSQL full-text search for the first release. [SQLAlchemy PostgreSQL dialect](https://docs.sqlalchemy.org/en/20/dialects/postgresql.html) · [PostgreSQL full-text search](https://www.postgresql.org/docs/18/textsearch.html) |
| Ingestion | Python worker with Procrastinate, HTTPX, and feedparser | Schedule feed fetches, retry failures, and deduplicate work through PostgreSQL. Fetch feeds through the app's bounded HTTP client and pass response bytes to the parser. [Procrastinate](https://github.com/procrastinate-org/procrastinate) |
| Sign-in and MCP | Authlib for OIDC and the official MCP Python SDK for authenticated Streamable HTTP | Keep browser sessions server-side. Mount `/mcp` in the web process and share feed, bookmark, and organization operations with `/api`. Grant agents separate credentials and permissions. [Authlib OIDC client](https://docs.authlib.org/en/latest/oauth2/client/web/) · [MCP ASGI integration](https://py.sdk.modelcontextprotocol.io/run/asgi/) |

Build one release image with `standalone`, `web`, and `worker` modes. Use Docker Compose with PostgreSQL for standalone installation and local development. Publish Linux ARM64 and AMD64 builds when the release pipeline is ready. Use PDF.js and epub.js for documents and reuse the feed Reader’s server-side extraction for Read Later. See [AGENTS.md](AGENTS.md) for implementation guidance.

## Phase 3 newsletter intake

Use a dedicated inbound address on a mail subdomain. Configure provider MX records on that subdomain and preserve the root domain’s existing mail routing. Keep addresses and installation details in deployment configuration.

### Delivery and provider choices

Support direct subscription and selective forwarding first. Evaluate manual forwarding or explicit `.eml` import for backfill before considering opt-in IMAP access, which requires credential storage, polling, and revocation. Compare an authenticated inbound webhook with a dedicated SMTP relay. Review costs, retry behavior, receipt size limits, and regional availability when implementation begins. Keep provider selection, DNS instructions, and addresses in deployment configuration.

### App integration and pilot

- Resolve account ownership from the envelope recipient. Store and queue each accepted message before acknowledging it, and deduplicate retries.
- Group issues by `List-Id` with editable sender mapping for forwarded mail. Sanitize HTML, block tracking images by default, and put unknown senders and confirmations in a review view.
- Test a direct subscription with confirmation, a forwarded issue, temporary delivery failure, and redelivery before moving more subscriptions.
