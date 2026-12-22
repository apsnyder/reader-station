from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from io import BytesIO
from random import Random
from uuid import UUID, uuid4

from PIL import Image
from sqlalchemy import text
from sqlalchemy.orm import Session

from reader_station import feed_images, library
from reader_station.config import settings
from reader_station.db import engine
from reader_station.feed_models import FeedSource, Subscription
from reader_station.guardrails import OPERATION_LIMITS, blob_usage, mcp_request_slot, upload_slot
from tests.test_account_restore import backup, restore
from tests.test_mcp import call, issue


def test_manual_refresh_budget_shared_between_single_and_bulk(account_client, monkeypatch):
    client = account_client
    owner = client.headers["x-test-account"]
    other = uuid4().hex
    monkeypatch.setattr(settings(), "manual_refresh_sources_per_15_minutes", 1)
    ids = []
    with Session(engine()) as db, db.begin():
        for account in (owner, owner, other):
            source = FeedSource(requested_url=f"https://example.test/{uuid4()}",
                                next_poll_at=datetime.now(UTC) + timedelta(hours=1))
            db.add(source)
            db.flush()
            subscription = Subscription(account=account, source_id=source.id)
            db.add(subscription)
            db.flush()
            ids.append((subscription.id, source.id))
    assert client.post(f"/api/subscriptions/{ids[0][0]}/refresh").status_code == 202
    blocked = client.post(f"/api/subscriptions/{ids[1][0]}/refresh")
    assert blocked.status_code == 429 and 1 <= int(blocked.headers["retry-after"]) <= 900
    # A bulk request also cannot admit any further distinct job this window.
    bulk = client.post("/api/subscriptions/refresh")
    assert bulk.status_code in (202, 429)
    if bulk.status_code == 202:
        assert bulk.json() == {"queued": 0}
    assert client.post(f"/api/subscriptions/{ids[2][0]}/refresh",
                       headers={"x-test-account": other}).status_code == 202
    with Session(engine()) as db:
        assert db.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE args->>'source_id' = :id"),
                         {"id": str(ids[1][1])}) == 0
        assert db.get(FeedSource, ids[1][1]).next_poll_at > datetime.now(UTC)


def test_library_and_subscription_limits_preserve_duplicate_operations(account_client, monkeypatch):
    client = account_client
    config = settings()
    monkeypatch.setattr(config, "library_items_limit", 1)
    monkeypatch.setattr(config, "feed_subscription_limit", 1)
    first = {"url": f"https://example.test/{uuid4()}"}
    second = {"url": f"https://example.test/{uuid4()}"}
    saved = client.post("/api/library/url", json=first).raise_for_status().json()
    assert client.post("/api/library/url", json=first).raise_for_status().json()["id"] == saved["id"]
    assert client.post("/api/library/url", json=second).status_code == 409
    assert client.post("/api/subscriptions", json=first).status_code == 201
    assert client.post("/api/subscriptions", json=first).status_code == 200
    assert client.post("/api/subscriptions", json=second).status_code == 409


def test_account_binary_quota_shared_by_browser_documents_and_mcp_images(account_client, monkeypatch):
    client = account_client
    account = client.headers["x-test-account"]
    monkeypatch.setattr(settings(), "account_storage_mib", 1)
    stored = {}
    monkeypatch.setattr(library, "store_document", lambda item, file, size: stored.update({item: file.read()}))
    monkeypatch.setattr(feed_images, "store_document", lambda item, file, size: stored.update({item: file.read()}))
    document = b"%PDF-1.7\n" + b"a" * (700 * 1024)
    original = client.post("/api/library/upload", content=document).raise_for_status().json()
    assert client.post("/api/library/upload", content=document).raise_for_status().json()["id"] == original["id"]

    manager = issue(client, "Quota fixture manager", ["manage", "read"])
    target = call(client, manager, "create_virtual_feed", feed={"name": "Quota fixture"})["id"]
    publisher = issue(client, "Quota fixture publisher", ["publish"], feed_id=target)
    image = BytesIO()
    Image.frombytes("RGB", (400, 400), Random(1).randbytes(400 * 400 * 3)).save(image, "PNG")
    call(client, publisher, "upload_feed_image", subscription_id=target,
         data_base64=b64encode(image.getvalue()).decode("ascii"), error="document and image storage limit")
    with Session(engine()) as db:
        assert blob_usage(db, account) == len(document)
    assert set(stored) == {UUID(original["id"])}


def test_raw_upload_admission_caps_size_attempts_and_concurrency(account_client, monkeypatch):
    client = account_client
    monkeypatch.setattr(settings(), "max_upload_mib", 1)
    monkeypatch.setattr(settings(), "max_restore_mib", 1)
    monkeypatch.setitem(OPERATION_LIMITS, "document_upload", (3600, 1))
    too_big = b"%PDF-1.7\n" + b"x" * 1024**2
    assert client.post("/api/library/upload", content=too_big).status_code == 413
    assert client.post("/api/account/data/bookmarks/restore", content=too_big).status_code == 413
    with upload_slot(), upload_slot():
        assert client.post("/api/library/upload", content=b"ordinary invalid document").status_code == 429
    assert client.post("/api/library/upload", content=b"ordinary invalid document").status_code == 415
    response = client.post("/api/library/upload", content=b"another invalid document")
    assert response.status_code == 429 and "retry-after" in response.headers


def test_virtual_entry_count_does_not_break_idempotency(account_client, monkeypatch):
    client = account_client
    monkeypatch.setattr(settings(), "private_feed_entries_limit", 1)
    manager = issue(client, "Entry quota manager", ["manage", "read"])
    target = call(client, manager, "create_virtual_feed", feed={"name": "Entry quota fixture"})["id"]
    publisher = issue(client, "Entry quota publisher", ["publish"], feed_id=target)
    article = {"title": "Synthetic briefing", "body": "Public fixture"}
    args = {"subscription_id": target, "idempotency_key": "fixed", "article": article}
    first = call(client, publisher, "publish_entry", **args)
    repeat = call(client, publisher, "publish_entry", **args)
    assert first["article"]["id"] == repeat["article"]["id"] and not repeat["created"]
    call(client, publisher, "publish_entry", error="private feed limit", **{**args, "idempotency_key": "new"})

def test_concurrent_uploads_cannot_both_pass_the_account_quota(account_client, monkeypatch, tmp_path):
    client = account_client
    monkeypatch.setattr(settings(), "document_directory", str(tmp_path))
    monkeypatch.setattr(settings(), "account_storage_mib", 1)
    documents = [b"%PDF-1.7\n" + marker * (700 * 1024) for marker in (b"a", b"b")]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda doc: client.post("/api/library/upload", content=doc), documents))
    assert sorted(row.status_code for row in results) == [200, 409]
    assert len(client.get("/api/library").raise_for_status().json()) == 1


def test_restore_cannot_bypass_account_storage_limit(account_client, monkeypatch, tmp_path):
    client = account_client
    monkeypatch.setattr(settings(), "document_directory", str(tmp_path))
    monkeypatch.setattr(settings(), "account_storage_mib", 1)
    raw = b"%PDF-1.7\n" + b"a" * (700 * 1024)
    client.post("/api/library/upload", content=raw).raise_for_status()
    data = backup(client, "read-later")
    other = {"x-test-account": uuid4().hex}
    client.post("/api/library/upload", content=raw[:-1] + b"b", headers=other).raise_for_status()
    assert restore(client, "read-later", data, headers=other).status_code == 409
    assert len(client.get("/api/library", headers=other).raise_for_status().json()) == 1


def test_mcp_request_buffer_has_independent_admission_limit(account_client):
    client = account_client
    credential = issue(client, "MCP buffer fixture", ["read"])
    kwargs = {"headers": {"Authorization": f"Bearer {credential['token']}",
                          "Accept": "application/json, text/event-stream"},
              "json": {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}}
    with ExitStack() as stack:
        for _ in range(4):
            stack.enter_context(mcp_request_slot())
        response = client.post("/mcp", **kwargs)
        assert response.status_code == 429 and response.headers["retry-after"] == "15"
    assert client.post("/mcp", **kwargs).status_code == 200

def test_subscription_churn_does_not_reset_fetch_admission(account_client, monkeypatch):
    client = account_client
    monkeypatch.setitem(OPERATION_LIMITS, "subscribe", (3600, 1))
    first = {"url": f"https://example.test/{uuid4()}"}
    second = {"url": f"https://example.test/{uuid4()}"}
    created = client.post("/api/subscriptions", json=first).raise_for_status().json()
    assert client.delete(f"/api/subscriptions/{created['id']}").status_code == 204
    assert client.post("/api/subscriptions", json=second).status_code == 429
