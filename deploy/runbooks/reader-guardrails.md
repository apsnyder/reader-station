# Resource limits and recovery

Use a disposable database and private object destination for tests. Keep production credentials and backups outside the checkout.

## Limits and account administration

The defaults below apply to standalone and Helm. Compose exposes the matching
`READER_`-prefixed overrides; set Helm values under `guardrails`. Change limits
for both the web and worker, then roll them together. Measure existing usage
before lowering a cap: existing data is retained, and growth above the cap is
blocked until usage drops. Reader administrators can override the default feed
and private storage limits independently per account, including choosing
Unlimited. Per-request and rate limits still apply.

| Setting (app environment) | Default |
| --- | ---: |
| ACCOUNT_STORAGE_MIB (private documents and uploaded feed images combined) | 1024 |
| FEED_SUBSCRIPTION_LIMIT | 100 |
| LIBRARY_ITEMS_LIMIT | 1000 |
| PRIVATE_FEED_ENTRIES_LIMIT | 2500 |
| MAX_UPLOAD_MIB (direct documents) | 64 |
| MAX_RESTORE_MIB (compressed account restore) | 256 |
| UPLOAD_TIMEOUT_SECONDS | 120 |
| MANUAL_REFRESH_SOURCES_PER_15_MINUTES | 30 |
| WORKER_CONCURRENCY | 2 |
| FEED_FETCH_BLOCKED_DOMAINS | unset |

Set `FEED_FETCH_BLOCKED_DOMAINS` to exclude your own services even when
they resolve to public addresses. Supply
comma-separated hostname suffixes (each also blocks the exact hostname). This
governs server-side URL fetching, not browser navigation or outbound OIDC.

Set `READER_ADMIN_SUBJECTS` (Helm `auth.adminSubjects`) to the exact OIDC
subject values of trusted operators. Do not use email addresses or usernames.
An empty list or single-user mode disables account administration. Open
`/account/admin` only on the private Reader origin. Keep that route and
`/api/admin/` outside every public allowlist. A browser that used Reader
offline may still hold copies previously saved on its device; suspension
blocks new server access and does not remotely erase offline copies. Work
already admitted before suspension may finish. Old browser sessions remain
invalid after reactivation; unrevoked agent credentials become usable again.
Revoke individual credentials if that is not desired.

Do not rely on these per-account limits as an aggregate disk budget. Watch
PostgreSQL volume usage, ingestion backlog and retry state, object store size,
and HTTP 413/429/503 counts. Shared RSS history is not billed as private object
bytes. Before enabling a public route, bound CPU/memory/scratch at the workload
level using measured limits, apply edge request/rate limits, and restrict
network egress to the actual DNS/DB/object-store dependencies plus intended
public feed traffic. Restrict administrative routes to trusted networks.
Use HTTPS at your reverse proxy and preserve the browser’s Origin header.

## Coordinated recovery point

Back up both PostgreSQL and the private file objects: a DB dump alone cannot
restore documents or uploaded feed images. Work in a new restricted directory
(`umask 077`) outside the checkout. Archive with an approved encryption
recipient; keep the private key and offsite read access independently
recoverable. Do not store production keys or account data in source control.

1. Quiesce **all** Reader web and worker writers for the entire capture, including
   any task that writes to Reader. Confirm the correct database and object store.
2. Produce a PostgreSQL custom-format dump (`pg_dump -Fc`), then run
   `python -m reader_station.recovery_objects capture BACKUP/objects` with
   the same DB/object-store configuration as the application. The target
   directory must not exist. The object manifest is created only after all
   referenced objects are copied and fingerprinted. Include the application
   image digest and schema version in the recovery notes.
3. Bundle the dump, object directory, and recovery notes, encrypt the bundle,
   then record the encrypted checksum and upload offsite. Verify readback and
   ciphertext checksum before declaring success. Treat local staging as sensitive
   plaintext and use an encrypted restricted work volume.
4. Restore to a **new isolated database and empty object destination**, with no
   worker or web process running. Use `pg_restore --exit-on-error --no-owner
   --no-acl`, then run
   `python -m reader_station.recovery_objects restore-empty BACKUP/objects`
   with the **target** credentials. This verifies exact inventory, size, and
   hashes and refuses overwriting referenced keys. If it fails midway, use a
   fresh target for the retry. It intentionally ignores objects not referenced
   by the dump.
5. Start the isolated web process. Sign in with a test account, open a restored
   document, verify a virtual article and its image, and check that a different
   account cannot read them. Never start the restored worker against live feed
   subscriptions or publish schedules during a drill.

In the application image, run the recovery tool by overriding the entrypoint
with `/app/.venv/bin/python` and passing `-m reader_station.recovery_objects`
plus the action and directory. Mount a private backup directory writable by
UID 10001. Use `check-archive` to validate the archive against a restored
database and `verify-storage` to compare the restored objects. See the
[Compose backup example](../../README.md#backup-and-restore) for local volumes.
