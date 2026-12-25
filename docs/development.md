# Building and testing Reader Station

Use Python 3.14, uv, and Node.js 24 with npm. Work from the repository root. The [Docker build](../Dockerfile) performs the production build without a local language toolchain.

```sh
uv sync --locked
uv run python -m reader_station.openapi > frontend/openapi.json
npm --prefix frontend ci
npm --prefix frontend run api:generate
npm --prefix frontend run build
npm --prefix safari-extension ci --ignore-scripts
npm --prefix safari-extension run bundle
```

The generated API schema, types, and bundles are local artifacts. Regenerate the types after backend schema changes. FastAPI serves `frontend/dist`. Download the extension from the running app so it targets the configured browser origin.

## Local development

Use a dedicated disposable PostgreSQL 18 database. Set `DATABASE_URL` in the process environment to its libpq URI and supply credentials through libpq. Choose an empty, private directory outside the repository for `DOCUMENT_DIRECTORY`. Avoid production data and credentials. Use the same settings in each terminal.

```sh
export BIND_HOST=127.0.0.1 AUTH_MODE=single-user
export PUBLIC_URL=http://127.0.0.1:5173
export DOCUMENT_DIRECTORY="$(mktemp -d)"
uv run python -m reader_station standalone
```

In another terminal run `npm --prefix frontend run dev -- --host 127.0.0.1`. Open `http://127.0.0.1:5173`. Vite proxies API, authentication, and extension requests to port 8080. Use the built app on port 8080 with `PUBLIC_URL=http://127.0.0.1:8080` to test the offline shell and MCP. See the [installation guide](../README.md) for runtime configuration.

## Verification

```sh
uv run pytest -q
node --test safari-extension/*.test.cjs tests/offline-worker.test.cjs
sh tests/helm.sh
docker build -t reader-station:local .
```

The database tests skip unless `READER_TEST_DATABASE_URL` points at an **empty test database**. They run migrations and write synthetic data. Use a new database for each full run. The Helm checks require the Helm CLI and render both shared volume and object store configurations locally.

Follow the [Compose quick start](../README.md#quick-start-with-docker-compose). Check the UI, a feed update, duplicate bookmark handling, a document download, an unauthorized API request, and recovery after replacing the app container. Restore a coordinated backup to an isolated test project. For Helm, check that web and worker share storage, test authentication, and verify data survives a rollout.

## Preparing a release

- Update `pyproject.toml` and the chart’s `appVersion` together for an application release. Run `uv lock` after changing the Python project version. Increment the chart version when changing its contract.
- Keep deployment values, environment files, private hostnames, account identifiers, registry paths, keys, dumps, and user content outside this repository. Check staged files, all history intended for publication, the packaged chart, image metadata, and the Safari ZIP. Run a secret scanner such as `gitleaks git --redact --log-opts=--all .` before publishing. Review findings without pasting sensitive values into reports.
- Build from a clean checkout. Verify each advertised target platform and use an immutable image reference. Keep signing and registry credentials in the publishing environment.
