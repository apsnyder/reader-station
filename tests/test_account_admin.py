from datetime import UTC, datetime
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from reader_station.app import app
from reader_station.auth import LOGIN_COOKIE, SESSION_COOKIE, oidc_account, start_session, viewer_session
from reader_station.config import settings
from reader_station.db import engine
from reader_station.feed_jobs import active_source, discover_feeds, extract_article, library_job_allowed
from reader_station.feed_models import FeedDiscovery, FeedItem, FeedSource, PublisherArticle, Subscription
from reader_station.library_models import LibraryItem
from reader_station.reader_accounts import ReaderAdminAudit

PATH = "/api/admin/reader-accounts"
ISSUER = "https://identity.test.invalid"
ORIGIN = "https://reader.test.invalid"


@pytest.fixture
def oidc_preview(database_client, monkeypatch):
    subjects = [f"test-{uuid4()}" for _ in range(3)]
    values = {
        "AUTH_MODE": "oidc", "OIDC_ISSUER": ISSUER, "PUBLIC_URL": ORIGIN,
        "OIDC_CLIENT_ID": "reader-tests", "OIDC_CLIENT_SECRET": "test-client-secret",
        "SESSION_SECRET": "s" * 40, "READER_ADMIN_SUBJECTS": subjects[0],
        "MCP_BOOTSTRAP_TOKEN": "t" * 40, "MCP_ACCOUNT_SUBJECT": subjects[1],
    }
    with monkeypatch.context() as patch:
        for name, value in values.items():
            patch.setenv(name, value)
        patch.delitem(app.dependency_overrides, viewer_session)
        settings.cache_clear()
        try:
            accounts = [oidc_account(subject) for subject in subjects]
            with Session(engine()) as db:
                cookies = [start_session(db, 600, account=account, name=name)
                           for account, name in zip(accounts, ("Admin", "Reader One", "Reader Two"))]
            headers = [{"cookie": f"{SESSION_COOKIE}={cookie}", "Origin": ORIGIN} for cookie in cookies]
            yield database_client, accounts, headers
        finally:
            settings.cache_clear()


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}


def mcp_list(client, token: str):
    return client.post("/mcp", headers=bearer(token),
                       json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})


def test_admin_scope_suspends_existing_sessions_and_agent_keys(oidc_preview):
    client, (admin, target, other), (admin_headers, target_headers, other_headers) = oidc_preview
    assert client.get(PATH).status_code == 401
    assert client.get(PATH, headers=target_headers).status_code == 403
    assert client.get("/api/viewer", headers=admin_headers).json()["reader_admin"] is True
    assert client.get("/api/viewer", headers=target_headers).json()["reader_admin"] is False
    rows = {row["account"]: row for row in client.get(PATH, headers=admin_headers).json()}
    assert rows[target]["name"] == "Reader One"
    assert rows[other]["stored_bytes"] == 0

    for headers, title in ((target_headers, "Reader One bookmark"), (other_headers, "Reader Two bookmark")):
        response = client.post("/api/bookmarks", headers=headers, json={
            "title": title, "url": "https://example.test/" + uuid4().hex,
        })
        assert response.status_code == 201, response.text
    api_key = client.post("/api/mcp-credentials", headers=target_headers, json={
        "name": "API test", "kind": "api", "scopes": ["read"],
    }).json()["token"]
    mcp_key = client.post("/api/mcp-credentials", headers=target_headers, json={
        "name": "MCP test", "scopes": ["read", "publish"],
    }).json()["token"]
    assert client.get("/api/v1/bookmarks", headers=bearer(api_key)).status_code == 200
    assert mcp_list(client, mcp_key).status_code == 200
    assert mcp_list(client, "t" * 40).status_code == 200

    assert client.put(f"{PATH}/{admin}/suspension", headers=admin_headers,
                      json={"disabled": True}).status_code == 409
    suspend_path = f"{PATH}/{target}/suspension"
    result = client.put(suspend_path, headers=admin_headers, json={"disabled": True})
    assert result.status_code == 200, result.text
    assert result.json()["disabled_at"] and result.json()["bookmarks"] == 1
    assert client.get("/api/viewer", headers=target_headers).status_code == 401
    assert client.get("/api/bookmarks", headers=target_headers).status_code == 401
    assert client.get("/api/bookmarks", headers=other_headers).status_code == 200
    assert client.get("/api/v1/bookmarks", headers=bearer(api_key)).status_code == 401
    assert mcp_list(client, mcp_key).status_code == 401
    assert mcp_list(client, "t" * 40).status_code == 401
    with Session(engine()) as db, pytest.raises(HTTPException) as failure:
        start_session(db, 600, account=target, name="Reader One")
    assert failure.value.status_code == 403

    export_path = f"{PATH}/{target}/data/bookmarks/backup"
    assert client.get(export_path, headers=other_headers).status_code == 403
    backup = client.get(export_path, headers=admin_headers)
    assert backup.status_code == 200
    with ZipFile(BytesIO(backup.content)) as archive:
        bookmarks = archive.read("bookmarks.json")
        assert b"Reader One bookmark" in bookmarks
        assert b"Reader Two bookmark" not in bookmarks
        assert all("credential" not in name for name in archive.namelist())

    enabled = client.put(suspend_path, headers=admin_headers, json={"disabled": False})
    assert enabled.status_code == 200 and enabled.json()["disabled_at"] is None
    assert client.get("/api/viewer", headers=target_headers).status_code == 401
    assert client.get("/api/v1/bookmarks", headers=bearer(api_key)).status_code == 200
    assert mcp_list(client, mcp_key).status_code == 200
    with Session(engine()) as db:
        cookie = start_session(db, 600, account=target, name="Reader One")
        actions = list(db.scalars(select(ReaderAdminAudit.action).where(ReaderAdminAudit.target == target)
                                  .order_by(ReaderAdminAudit.id)))
    assert actions == ["sign_in", "suspend", "sign_in_failed", "export:bookmarks", "reactivate", "sign_in"]
    assert client.get("/api/bookmarks", headers={"cookie": f"{SESSION_COOKIE}={cookie}"}).json()[0]["title"] == "Reader One bookmark"


def test_suspended_worker_jobs_do_not_fetch_and_shared_feeds_keep_polling(oidc_preview, monkeypatch):
    client, (_, target, other), (admin_headers, _, _) = oidc_preview
    with Session(engine()) as db, db.begin():
        url = "https://example.test/" + uuid4().hex
        source = FeedSource(requested_url=url)
        discovery = FeedDiscovery(account=target, url=url, requested_at=datetime.now(UTC))
        item = LibraryItem(account=target, identity=uuid4().hex, original_url=url,
                           title="Saved article", status="ready", body="Existing copy", refresh_status="pending")
        db.add_all([source, discovery, item])
        db.flush()
        db.add(Subscription(account=target, source_id=source.id))
        source_id, discovery_id, item_id = source.id, discovery.id, item.id
    assert client.put(f"{PATH}/{target}/suspension", headers=admin_headers,
                      json={"disabled": True}).status_code == 200

    def no_fetch(*args, **kwargs):
        pytest.fail("A suspended account was about to fetch a URL")

    monkeypatch.setattr("reader_station.feed_jobs.discover_feed_urls", no_fetch)
    discover_feeds.func(str(discovery_id))
    assert not library_job_allowed(item_id, refresh=True)
    with Session(engine()) as db, db.begin():
        assert db.get(FeedDiscovery, discovery_id).error == "This Reader account is suspended."
        saved = db.get(LibraryItem, item_id)
        assert saved.refresh_status == "failed" and saved.body == "Existing copy"
        active = select(FeedSource.id).where(FeedSource.id == source_id, active_source())
        assert db.scalar(active) is None
        db.add(Subscription(account=other, source_id=source_id))
        db.flush()
        assert db.scalar(active) == source_id
        now = datetime.now(UTC)
        restored = FeedItem(source_id=source_id, external_id="restored-private", restore_account=target,
                            title="Private restored item", author="", original_url=url, body="", sort_at=now)
        db.add(restored)
        db.flush()
        publisher = PublisherArticle(item_id=restored.id, original_url=url, requested_at=now)
        db.add(publisher)
        restored_id = restored.id
    monkeypatch.setattr("reader_station.feed_jobs.fetch_page", no_fetch)
    extract_article.func(str(restored_id))
    with Session(engine()) as db:
        assert db.get(PublisherArticle, restored_id).finished_at is not None


def test_admin_deletion_requires_suspension_exact_confirmation_and_preserves_shared_feed(oidc_preview):
    client, (_, target, other), (admin_headers, target_headers, other_headers) = oidc_preview
    url = "https://example.test/" + uuid4().hex
    with Session(engine()) as db, db.begin():
        source = FeedSource(requested_url=url)
        db.add(source)
        db.flush()
        sub_target = Subscription(account=target, source_id=source.id)
        sub_other = Subscription(account=other, source_id=source.id)
        db.add_all([sub_target, sub_other])
        db.flush()
        source_id, target_id, other_id = source.id, sub_target.id, sub_other.id
    bookmark = client.post("/api/bookmarks", headers=target_headers, json={"title": "Keep", "url": url})
    assert bookmark.status_code == 201
    path = f"{PATH}/{target}/data/feeds"
    confirm = {"confirmation": "DELETE feeds"}
    assert client.request("DELETE", path, headers=other_headers, json=confirm).status_code == 403
    assert client.request("DELETE", path, headers=admin_headers, json=confirm).status_code == 409
    assert client.put(f"{PATH}/{target}/suspension", headers=admin_headers,
                      json={"disabled": True}).status_code == 200
    assert client.request("DELETE", path, headers=admin_headers, json={"confirmation": "DELETE bookmarks"}).status_code == 400
    with Session(engine()) as db:
        assert db.get(Subscription, target_id) is not None
    removed = client.request("DELETE", path, headers=admin_headers, json=confirm)
    assert removed.status_code == 204, removed.text
    with Session(engine()) as db:
        assert db.get(Subscription, target_id) is None
        assert db.get(Subscription, other_id) is not None
        assert db.get(FeedSource, source_id) is not None
        actions = list(db.scalars(select(ReaderAdminAudit.action).where(ReaderAdminAudit.target == target)
                                  .order_by(ReaderAdminAudit.id)))
        assert actions == ["sign_in", "suspend", "delete:feeds"]
    backup = client.get(f"{PATH}/{target}/data/bookmarks/backup", headers=admin_headers)
    with ZipFile(BytesIO(backup.content)) as archive:
        assert b'"title": "Keep"' in archive.read("bookmarks.json")


def test_audit_visibility_sign_in_callback_and_pagination(oidc_preview, monkeypatch):
    from authlib.integrations.base_client import OAuthError

    client, (admin, target, other), (admin_headers, target_headers, _) = oidc_preview
    subject = f"test-{uuid4()}"
    signed_in_account = oidc_account(subject)

    class Identity:
        async def authorize_access_token(self, request, **_options):
            if request.query_params.get("error"):
                raise OAuthError(error="access_denied", description="sensitive-provider-detail")
            return {"userinfo": {"sub": subject, "name": "New demo reader"}}

    monkeypatch.setattr("reader_station.auth.identity", Identity)
    audit_path = PATH + "/audit-log"
    assert client.get(audit_path).status_code == 401
    assert client.get(audit_path, headers=target_headers).status_code == 403

    def pending():
        with Session(engine()) as db:
            return {"Cookie": f"{LOGIN_COOKIE}={start_session(db, 600, data={'test-state': True})}" }

    result = client.get("/auth/callback?code=synthetic-code", headers=pending(), follow_redirects=False)
    assert result.status_code == 303
    session = result.cookies[SESSION_COOKIE]
    client.cookies.clear()
    assert client.post("/auth/logout", headers={"Origin": ORIGIN,
                        "Cookie": f"{SESSION_COOKIE}={session}"}).status_code == 204
    assert client.get("/auth/callback?error=access_denied", headers=pending()).status_code == 403
    before_direct = client.get(audit_path, headers=admin_headers).json()
    assert client.get("/auth/callback?error=access_denied").status_code == 400
    assert client.get(audit_path, headers=admin_headers).json() == before_direct
    assert client.put(f"{PATH}/{other}/suspension", headers=admin_headers, json={"disabled": True}).status_code == 200

    first = client.get(audit_path, headers=admin_headers, params={"limit": 2}).json()
    second = client.get(audit_path, headers=admin_headers,
                        params={"limit": 2, "before_id": first["next_before_id"]}).json()
    assert [row["action"] for row in first["events"] + second["events"]] == [
        "suspend", "sign_in_failed", "sign_out", "sign_in",
    ]
    failed = first["events"][1]
    assert failed["reason"] == "authorization_denied" and failed["actor"] is None and failed["target"] is None
    assert "sensitive-provider-detail" not in str(first)
    assert second["events"][1]["actor"] == signed_in_account
    assert second["events"][1]["actor_name"] == "New demo reader"
    actions = client.get(audit_path, headers=admin_headers, params={"category": "account_change"}).json()["events"]
    assert actions[0]["actor"] == admin and actions[0]["target"] == other
    auth = client.get(audit_path, headers=admin_headers, params={"category": "sign_in"}).json()["events"]
    assert auth[0]["id"] == failed["id"]


def test_per_account_quotas_apply_to_feeds_and_private_storage(oidc_preview, monkeypatch, tmp_path):
    from reader_station import library

    client, (admin, target, other), (admin_headers, target_headers, other_headers) = oidc_preview
    route = f"{PATH}/{target}/quotas"
    edit = {"feed_limit": 1, "storage_limit_mib": 1}
    assert client.put(route, headers=target_headers, json=edit).status_code == 403
    assert client.put(route, headers=admin_headers, json={"feed_limit": -1, "storage_limit_mib": 0}).status_code == 422
    assert client.put(route, headers=admin_headers, json={"feed_limit": False, "storage_limit_mib": 0}).status_code == 422
    first = client.put(route, headers=admin_headers, json=edit).raise_for_status().json()
    assert first["feed_limit"] == 1 and first["storage_limit_mib"] == 1
    assert first["default_feed_limit"] == settings().feed_subscription_limit
    assert first["default_storage_limit_mib"] == settings().account_storage_mib
    assert client.put(route, headers=admin_headers, json=edit).status_code == 200  # no duplicate audit
    assert client.put(f"{PATH}/{admin}/quotas", headers=admin_headers, json=edit).status_code == 200

    subscribe = "/api/subscriptions"
    url = lambda: {"url": f"https://example.invalid/{uuid4().hex}/feed"}
    a = url()
    assert client.post(subscribe, headers=target_headers, json=a).status_code == 201
    assert client.post(subscribe, headers=target_headers, json=a).status_code == 200
    assert client.post(subscribe, headers=target_headers, json=url()).status_code == 409
    assert client.post(subscribe, headers=other_headers, json=url()).status_code == 201
    opml = {"folders": [], "entries": [url()]}
    preview = client.post("/api/interchange/feeds/preview", headers=target_headers, json=opml).raise_for_status().json()
    assert preview["added"] == 0 and preview["invalid"] == 1

    monkeypatch.setattr(library, "store_document",
                        lambda item, file, _size: (tmp_path / str(item)).write_bytes(file.read()))
    def pdf(byte):
        return b"%PDF-1.7\n" + byte * (600 * 1024)

    def upload(document):
        return client.post("/api/library/upload", headers=target_headers, content=document)

    assert upload(pdf(b'a')).status_code == 200
    assert upload(pdf(b'b')).status_code == 409

    # Unlimited is independent for each resource, not another spelling of default.
    assert client.put(route, headers=admin_headers, json={"feed_limit": 0, "storage_limit_mib": 1}).status_code == 200
    assert client.post("/api/interchange/feeds/import", headers=target_headers, json=opml).json()["added"] == 1
    assert upload(pdf(b'b')).status_code == 409
    assert client.put(route, headers=admin_headers, json={"feed_limit": 1, "storage_limit_mib": 0}).status_code == 200
    assert upload(pdf(b'b')).status_code == 200
    assert len(client.get(subscribe, headers=target_headers).json()) == 2
    assert client.post(subscribe, headers=target_headers, json=url()).status_code == 409

    lowered = client.put(route, headers=admin_headers, json=edit).raise_for_status().json()
    assert lowered["stored_bytes"] > 1048576 and lowered["subscriptions"] == 2
    assert upload(pdf(b'c')).status_code == 409
    reset = client.put(route, headers=admin_headers, json={"feed_limit": None, "storage_limit_mib": None}).raise_for_status().json()
    assert reset["feed_limit"] is None and reset["storage_limit_mib"] is None
    assert upload(pdf(b'c')).status_code == 200
    rows = client.get(PATH + "/audit-log", headers=admin_headers, params={"category": "account_change"}).json()["events"]
    assert len([r for r in rows if r["action"] == "quotas_changed" and r["target"] == target]) == 5
