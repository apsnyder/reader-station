import json
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import ZipFile

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from reader_station.config import settings
from reader_station import app as application
from reader_station.db import engine
from reader_station.feed_jobs import delete_document_object
from reader_station.feed_models import FeedItem, FeedRead, FeedSource, Subscription
from reader_station.reader_models import ReadingProgress
from reader_station.virtual_feeds import create_virtual
from tests.test_reader import make_feed

DATA = "/api/account/data"


def test_settings_tabs_load_directly(account_client, monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<title>Settings fixture</title>")
    monkeypatch.setattr(application, "web_root", tmp_path)
    for path in ("/settings", "/settings/keys", "/settings/user"):
        assert account_client.get(path).raise_for_status().text == "<title>Settings fixture</title>"


def archive(client, section, **kwargs):
    response = client.get(f"{DATA}/{section}/backup", **kwargs).raise_for_status()
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"].startswith("attachment;")
    return ZipFile(BytesIO(response.content))


def test_feed_backup_and_deletion_preserve_shared_feeds_and_saved_copies(account_client):
    client = account_client
    account = client.headers["x-test-account"]
    other = {"x-test-account": uuid4().hex}
    shared, items = make_feed(client)
    own, _ = make_feed(client)
    with Session(engine()) as db, db.begin():
        virtual = create_virtual(db, account, "Private digest")[0]
        source_id = db.get(Subscription, virtual.id).source_id
        digest = FeedItem(source_id=source_id, external_id="digest", title="Private digest",
                          author="Fixture agent", body="A virtual feed entry.", sort_at=datetime.now(UTC))
        db.add(digest)
        db.flush()
        digest_id = digest.id
    other_subscription = client.post("/api/subscriptions", headers=other, json={
        "url": shared["url"],
    }).raise_for_status().json()
    private_items = client.get("/api/feed-items", params={"subscription_id": own["id"]}).raise_for_status().json()["items"]
    shared_id = items["Article 0"]["id"]
    own_id = next(item["id"] for item in private_items if item["title"] == "Article 0")
    for headers in ({}, other):
        client.put(f"/api/feed-items/{shared_id}/read", headers=headers, json={"read": True}).raise_for_status()
        client.put(f"/api/feed-items/{shared_id}/progress", headers=headers, json={
            "revision": 0, "anchor": None, "character_offset": 0, "fraction": 0.5,
        }).raise_for_status()
    saved = client.post("/api/library/feed", json={"item_id": own_id}).raise_for_status().json()
    assert client.get(DATA).json() == {"feed_subscriptions": 3, "bookmarks": 0, "read_later_items": 1}
    assert client.get(DATA, headers=other).json() == {"feed_subscriptions": 1, "bookmarks": 0, "read_later_items": 0}
    with archive(client, "feeds") as backup:
        assert {item["id"] for item in json.loads(backup.read("entries.json"))} >= {shared_id, own_id, str(digest_id)}
        assert {sub["id"] for sub in json.loads(backup.read("subscriptions.json"))} == {own["id"], shared["id"], str(virtual.id)}
        assert len(json.loads(backup.read("reading-progress.json"))) == 1
        assert shared["url"].encode() in backup.read("reader-station-feeds.opml")
    assert client.delete(f"{DATA}/feeds", headers={"origin": "https://example.test"}).status_code == 403
    client.delete(f"{DATA}/feeds").raise_for_status()
    client.delete(f"{DATA}/feeds").raise_for_status()
    assert client.get("/api/subscriptions").json() == []
    assert client.get(f"/api/feed-items/{shared_id}").status_code == 404
    assert client.get(f"/api/feed-items/{shared_id}/progress", headers=other).json()["fraction"] == 0.5
    assert client.get(f"/api/feed-items/{shared_id}", headers=other).json()["read"] is True
    assert client.get("/api/subscriptions", headers=other).json()[0]["id"] == other_subscription["id"]
    assert client.get(f"/api/library/{saved['id']}").json()["body"] == "A readable paragraph.\n\nAnother paragraph."
    with Session(engine()) as db:
        assert db.get(FeedItem, UUID(own_id)) is None
        assert db.get(FeedItem, digest_id) is None
        assert db.scalar(select(FeedSource).where(FeedSource.requested_url == own["url"])) is None
        assert db.get(FeedRead, (account, UUID(shared_id))) is None
        assert db.get(ReadingProgress, (account, UUID(shared_id))) is None


def test_bookmark_and_read_later_backups_and_deletion_are_independent(account_client, monkeypatch, tmp_path):
    client = account_client
    other = {"x-test-account": uuid4().hex}
    monkeypatch.setenv("DOCUMENT_DIRECTORY", str(tmp_path))
    settings.cache_clear()
    try:
        bookmark = client.post("/api/bookmarks", json={"url": "https://example.test/owned"}).raise_for_status().json()["bookmark"]
        client.post("/api/bookmarks", headers=other, json={"url": "https://example.test/other"}).raise_for_status()
        folder = client.post("/api/organization/bookmarks/folders", json={"name": "Keep folder"}).raise_for_status().json()
        pdf = b"%PDF-1.7\nSynthetic backup test"
        document = client.post("/api/library/upload", content=pdf,
                               headers={"x-reader-filename": "test.pdf"}).raise_for_status().json()
        client.post("/api/library/url", headers=other, json={"url": "https://example.test/other-save"}).raise_for_status()
        with archive(client, "bookmarks") as backup:
            assert [row["id"] for row in json.loads(backup.read("bookmarks.json"))] == [bookmark["id"]]
            assert b"https://example.test/owned" in backup.read("reader-station-bookmarks.html")
        with archive(client, "read-later") as backup:
            assert [row["id"] for row in json.loads(backup.read("saved-items.json"))] == [document["id"]]
            assert backup.read(f"documents/{document['id']}.pdf") == pdf
        with archive(client, "read-later", headers=other) as backup:
            assert all(not name.startswith("documents/") for name in backup.namelist())
        client.delete(f"{DATA}/bookmarks").raise_for_status()
        assert client.get("/api/bookmarks").json() == []
        assert len(client.get("/api/bookmarks", headers=other).json()) == 1
        assert client.get("/api/organization/bookmarks").json()["folders"][0]["id"] == folder["id"]
        assert client.get(DATA).json()["read_later_items"] == 1
        client.delete(f"{DATA}/read-later").raise_for_status()
        assert client.get(f"/api/library/{document['id']}/file").status_code == 404
        assert client.get(DATA).json()["read_later_items"] == 0
        assert client.get(DATA, headers=other).json()["read_later_items"] == 1
        with Session(engine()) as db:
            assert db.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE queueing_lock = :lock"),
                             {"lock": f"delete-document:{document['id']}"}) == 1
        delete_document_object.func(document["id"])
        assert not (tmp_path / document["id"]).exists()
    finally:
        settings.cache_clear()
