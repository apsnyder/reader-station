<img src="frontend/src/signal-book.svg" width="72" height="72" alt="">

# Reader Station

Reader Station is a self-hosted web app for following RSS and Atom feeds, organizing bookmarks, and reading saved articles, PDFs, and DRM-free EPUBs. Follow a publisher, bookmark a useful link, or save a copy to read offline. Your library and reading positions sync through your own server.

Install the app from **Account → Install Reader Station** on HTTPS or a local loopback address. See [installation and offline use](docs/guide.md#install-reader-station) for device instructions and update behavior.

<p align="center">
  <a href="docs/reader-station.png"><img src="docs/reader-station.png" width="640" alt="Reader Station demo showing feed folders and tags, a list of articles, and an illustrated article open in the Reader pane"></a>
</p>

- **Feeds** includes a searchable catalog, website discovery, OPML import and export, and a reader with adjustable type and themes.
- **Bookmarks** organizes links with nested folders, tags, and private notes. Import browser bookmarks from HTML or a Safari export.
- **Read Later** keeps articles and documents independently of subscriptions. Track progress, bookmark pages, archive finished items, and download copies to your browser.
- **Integrations** include a read-only HTTP API, scoped Model Context Protocol (MCP) tools, virtual feeds for publishing articles, and a temporary Safari extension for Mac.

[Quick start](#quick-start-with-docker-compose) · [Existing PostgreSQL](#standalone-with-an-existing-database) · [Kubernetes](#kubernetes-with-helm) · [User guide](docs/guide.md) · [Backup and restore](#backup-and-restore)

## System requirements

| Install | What you need |
| --- | --- |
| Docker Compose | Docker with Linux containers, the Compose plugin with `up --wait` support, and persistent space for two named volumes. Compose provides PostgreSQL 18. |
| Standalone container | Docker, a reachable PostgreSQL 18 database, and a persistent document volume or private S3-compatible bucket. |
| Kubernetes | A cluster supporting `apps/v1` Deployments and the chart’s pod security settings, Helm 3, kubectl, an image accessible to your nodes, PostgreSQL 18, and a private S3-compatible bucket or shared ReadWriteMany volume. |

For a first install, use Docker Compose. Leave enough memory for the TypeScript and Vite build as well as any running containers. If memory is tight, build on a separate host.

Use a recent desktop or mobile browser. Offline reading requires HTTPS or loopback. Allow outbound DNS and public HTTP/HTTPS for feed discovery, polling, and page extraction. Size storage for the database, documents, uploaded images, temporary files, and backups. [Account limits](deploy/runbooks/reader-guardrails.md) are configurable.

Download the source ZIP from GitHub and extract it, or clone the repository. Open a POSIX shell in the directory containing `compose.yaml` and `Dockerfile`. The build downloads dependencies and compiles the app inside Docker. You need OpenSSL to generate random secrets and curl for the optional checks. Build on the same architecture as your target or select its Linux platform with Buildx.

## Quick start with Docker Compose

Use this for a personal install on your computer. **Single-user mode has no login. Anyone who can connect shares the same account.** The default listener is `127.0.0.1:8080`. Keep it private.

1. Build the image and create a private configuration file. Run the configuration step once. Keep this file when upgrading.

   ```sh
   docker build -t reader-station:local .
   config="$HOME/.config/reader-station/compose.env"
   mkdir -p "$(dirname "$config")"
   (
     set -euC
     umask 077
     password=$(openssl rand -hex 32)
     printf 'READER_IMAGE=reader-station:local\nREADER_POSTGRES_PASSWORD=%s\n' "$password" > "$config"
   )
   ```

2. Start Reader Station and check that it can reach PostgreSQL. In a new terminal, set `config` again as above.

   ```sh
   docker compose --env-file "$config" up -d --wait
   curl -fsS http://127.0.0.1:8080/readyz
   ```

3. Open **[Reader Station](http://127.0.0.1:8080)**. Select **Feeds → Explore**, subscribe to a feed, and open it. Save a bookmark and upload a small PDF in **Read Later** to check both storage locations. See the [user guide](docs/guide.md) for imports, filters, offline reading, and Safari setup.

Use `docker compose --env-file "$config" stop` to pause the app and database. Repeat step 2 to restart. Keep the same Compose project name and directory. Removing the volumes with `down -v` deletes the database and documents.

[.env.example](.env.example) lists optional settings. To change the port, set both `READER_HOST_PORT=8090` and `READER_PUBLIC_URL=http://127.0.0.1:8090` in the private file and repeat step 2. Changing the password in this file alone does not update an initialized database.

## Standalone with an existing database

The same image runs the web app, API, MCP, and worker together. Create a dedicated database owned by the application role. Allow direct connections for migrations, advisory locks, and job notifications. Within the container, `localhost` refers to the container itself.

Create `$HOME/.config/reader-station/container.env` with permissions `0600`. Substitute your database host and password. Direct container settings use the application variable names shown below.

```dotenv
DATABASE_URL=postgresql://reader@db.example.org:5432/reader
PGPASSWORD=replace-with-the-database-password
PUBLIC_URL=http://127.0.0.1:8080
AUTH_MODE=single-user
```

```sh
docker run -d --name reader-station --init --restart unless-stopped \
  --stop-timeout 12 -p 127.0.0.1:8080:8080 \
  --env-file "$HOME/.config/reader-station/container.env" \
  --mount source=reader-documents,target=/var/lib/reader-station/documents \
  reader-station:local standalone
curl --retry 8 --retry-all-errors -fsS http://127.0.0.1:8080/readyz
```

A bind mount must allow UID/GID 10001 to read and write. For object storage, omit the document mount and set `DOCUMENT_S3_BUCKET`, plus `DOCUMENT_S3_ENDPOINT` and `DOCUMENT_S3_REGION` as needed. Provide credentials through the runtime’s AWS credential chain. Grant access to read, write, and delete objects under `reader-station/documents/`. Keep the bucket private. Move existing objects before switching storage backends.

## Kubernetes with Helm

The [chart](deploy/helm/reader-station/) installs separate web and worker Deployments and a ClusterIP Service. It uses an existing database and shared storage. It leaves registry, ingress, TLS, storage provisioning, and identity provider choices to you.

1. Build the image for your nodes and push it to a registry they can pull from. Replace the example registry and choose a new tag for each build.

   ```sh
   image=registry.example.org/reader-station:0.15.0
   docker build -t "$image" .
   docker push "$image"
   ```

2. Select the intended kubectl context and create a namespace. Prepare a private file containing only the PostgreSQL connection URI, including credentials, with no trailing newline. Percent-encode special characters in URI credentials. Use a database owner as described above. You can substitute a Secret provisioned by your database operator.

   ```sh
   kubectl config current-context
   kubectl create namespace reader-station
   kubectl -n reader-station create secret generic reader-db \
     --from-file=uri="$HOME/.config/reader-station/database-uri"
   ```

3. Create `$HOME/.config/reader-station/values.yaml` outside the source tree. For a trusted cluster with port forwarding, start with an existing **ReadWriteMany** PVC named `reader-documents` in that namespace. Both pods must be able to write as UID/GID 10001. Use a dedicated claim.

   ```yaml
   database:
     existingSecret: reader-db
   documents:
     existingClaim: reader-documents
   ```

   For **S3**, replace the entire `documents` block with the following. Use the same object permissions as standalone. For static credentials, create the named Secret with keys `access-key-id` and `secret-access-key`. For workload identity, omit `documents.existingSecret` and set the top-level `serviceAccountName` to a preconfigured account if needed.

   ```yaml
   documents:
     s3Bucket: your-private-bucket
     s3Region: us-east-1
     s3Endpoint: https://objects.example.org
     existingSecret: reader-storage
   ```

   Omit `s3Endpoint` for the standard AWS endpoint. Set `imagePullSecrets: [{name: reader-registry}]` for an existing registry Secret if needed. The [chart defaults](deploy/helm/reader-station/values.yaml) list Secret keys, resource overrides, and limits. Choose exactly one storage backend. Chart 0.3.0 requires this even on upgrades.

4. Review and install. **ClusterIP can be reached from within the cluster.** Configure OIDC before use on a shared cluster, or restrict access to trusted clients with network policy.

   ```sh
   chart=deploy/helm/reader-station
   values="$HOME/.config/reader-station/values.yaml"
   helm lint "$chart" -f "$values" --set-string image="$image"
   helm template reader-station "$chart" -n reader-station -f "$values" --set-string image="$image"
   helm upgrade --install reader-station "$chart" -n reader-station \
     -f "$values" --set-string image="$image" --wait --timeout 10m
   kubectl -n reader-station get pods
   kubectl -n reader-station port-forward service/reader-station-web 8080:8080
   ```

   For the default single-user example, open [the local app](http://127.0.0.1:8080) while forwarding. For HTTPS, route the entire origin to `reader-station-web:8080` and use the configured browser address. Check both pods, subscribe to a feed, and upload and reopen a document. Keep site values in a separate private repository and credentials in runtime secret stores.

## Authentication and exposure

Use an HTTPS origin such as `https://reader.example.org`, with no path or trailing slash. Preserve the browser’s `Origin` header. Allow request sizes and timeouts for document uploads and account restores. Register the exact callback `https://reader.example.org/auth/callback` at your OIDC provider. Use a confidential client supporting discovery, the `openid` scope, PKCE S256, and `client_secret_basic`. Restrict sign-in to intended users at the provider.

| Setting | Compose | Direct container | Helm |
| --- | --- | --- | --- |
| Browser origin | `READER_PUBLIC_URL` | `PUBLIC_URL` | `publicUrl` |
| Mode | `READER_AUTH_MODE=oidc` | `AUTH_MODE=oidc` | `auth.mode: oidc` |
| HTTPS issuer | `READER_OIDC_ISSUER` | `OIDC_ISSUER` | `auth.issuer` |
| Client ID | `READER_OIDC_CLIENT_ID` | `OIDC_CLIENT_ID` | `auth.clientId` |
| Client secret | `READER_OIDC_CLIENT_SECRET` | `OIDC_CLIENT_SECRET` | `auth.existingSecret` key `client-secret` |
| Session secret | `READER_SESSION_SECRET` | `SESSION_SECRET` | same Secret, key `session-secret` |

Generate a separate session secret with `openssl rand -hex 32`. Keep it stable across restarts. OIDC accounts are identified by issuer and subject. Switching modes does not transfer single-user data. Use section ZIPs to transfer saved content. [Account administration](docs/reader-account-admin.md) is opt-in.

For [MCP, the API, and catalog maintenance](docs/integrations.md), use separate bearer credentials. **Settings → Application Keys** creates revocable keys in either mode. Configure an external agent only if you want one.

## Backup and restore

For individual accounts, use **Settings → User → Save Backups**. Restore a section ZIP there to add missing records. A full recovery requires both PostgreSQL and the private files. Keep backups encrypted and outside the checkout.

For the default Compose install, choose a new destination. Stop the writer during both captures. Check that each command succeeds before proceeding. Restart the reader even if a capture fails.

```sh
config="$HOME/.config/reader-station/compose.env"
umask 077
backup=$(mktemp -d "$HOME/reader-backup.XXXXXXXX")
docker compose --env-file "$config" stop reader
docker compose --env-file "$config" exec -T postgres pg_dump -U reader -Fc reader > "$backup/reader.dump"
docker compose --env-file "$config" run --rm -T --no-deps --entrypoint tar reader \
  -C /var/lib/reader-station/documents -cf - . > "$backup/documents.tar"
docker compose --env-file "$config" start reader
```

Restore only trusted archives into a **fresh, isolated** project with empty volumes. The following example assumes the default loopback, single-user configuration. Use the matching image, a different port, and an unused project name. For a drill with real subscriptions, isolate outbound traffic before starting the restored worker.

```sh
restore_reader() {
  READER_HOST_PORT=8090 READER_PUBLIC_URL=http://127.0.0.1:8090 \
    docker compose -p reader-restore --env-file "$config" "$@"
}
restore_reader up -d --wait postgres
restore_reader exec -T postgres pg_restore -U reader --exit-on-error --no-owner --no-acl \
  -d reader < "$backup/reader.dump"
restore_reader run --rm -T --no-deps --entrypoint tar reader \
  -C /var/lib/reader-station/documents -xf - < "$backup/documents.tar"
restore_reader up -d --wait
```

Open [the restored instance](http://127.0.0.1:8090), check a bookmark, and reopen a document. For Kubernetes, S3, or multi-user recovery, follow the [coordinated recovery procedure](deploy/runbooks/reader-guardrails.md#coordinated-recovery-point).

## Upgrades and troubleshooting

- Back up first. Build or pull the new image, update `READER_IMAGE`, and repeat the Compose startup command. With Helm, repeat the install command with the new image reference and the same private values. Migrations run automatically under a PostgreSQL advisory lock. Upgrade PostgreSQL major versions separately. Restore both data stores if you need to revert an incompatible schema change.
- **Startup fails** — Check `docker compose --env-file "$config" logs --tail 50 reader` or `kubectl -n reader-station logs deployment/reader-station-web`. Check database connectivity, Secret keys, and migration permissions. Roll out affected pods after changing Secret values.
- **Browser writes return 403** — Compare the address bar’s scheme, hostname, and port with the configured browser origin. `localhost` and `127.0.0.1` are different origins.
- **Feeds stay pending or uploads fail** — `/healthz` checks the web process. `/readyz` also checks PostgreSQL. Inspect worker logs, outbound DNS, storage permissions, and proxy limits separately.

## Development

See [building and testing](docs/development.md), the [roadmap](PLANS.md), and [contributor guidance](AGENTS.md). Newsletter intake, Chrome capture, and native sharing are planned.

## Credits

Thanks to the maintainers of [FastAPI](https://fastapi.tiangolo.com/), [PostgreSQL](https://www.postgresql.org/), [SQLAlchemy](https://www.sqlalchemy.org/), [Procrastinate](https://github.com/procrastinate-org/procrastinate), [feedparser](https://github.com/kurtmckee/feedparser), [Trafilatura](https://github.com/adbar/trafilatura), and the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).

The interface uses [React](https://react.dev/), [Vite](https://vite.dev/), [TanStack Query](https://tanstack.com/query/), [Lucide](https://lucide.dev/), [PDF.js](https://mozilla.github.io/pdf.js/), [epub.js](https://github.com/futurepress/epub.js), and [KaTeX](https://katex.org/). The Safari extension bundles [Mozilla Readability](https://github.com/mozilla/readability) with its license. The starter catalog includes selections from [Plenary’s CC0 recommended RSS feeds](https://github.com/plenaryapp/awesome-rss-feeds).

See the [Python](pyproject.toml), [frontend](frontend/package.json), and [extension](safari-extension/package.json) manifests for dependencies. Publishers retain rights to their content.

## License

Reader Station is available under the [MIT License](LICENSE). Third-party dependencies keep their own licenses. The production build includes frontend notices at `/assets/third-party-licenses.md`.
