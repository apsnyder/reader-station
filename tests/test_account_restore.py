from io import BytesIO
from datetime import UTC, datetime
from uuid import uuid4
from zipfile import ZipFile

from sqlalchemy.orm import Session

from reader_station.db import engine
from reader_station.feed_models import FeedItem, Subscription
from reader_station.virtual_feeds import create_virtual
from tests.test_library import epub
from tests.test_reader import make_feed

DATA = "/api/account/data"


def backup(client, kind):
    return client.get(f"{DATA}/{kind}/backup").raise_for_status().content


def restore(client, kind, data, **kwargs):
    return client.post(f"{DATA}/{kind}/restore", content=data, **kwargs)


def organization(client, kind):
    root = f"/api/organization/{kind}"
    parent = client.post(f"{root}/folders", json={"name": "Parent"}).raise_for_status().json()
    child = client.post(f"{root}/folders", json={"name": "Child", "parent_id": parent["id"]}).raise_for_status().json()
    tag = client.post(f"{root}/tags", json={"name": "reading"}).raise_for_status().json()
    return {"folder_id": child["id"], "tag_ids": [tag["id"]]}


def test_bookmark_zip_round_trip_merges_without_overwriting(account_client):
    client = account_client
    org = organization(client, "bookmarks")
    original = {"url": "https://example.test/path?query=1#fragment", "title": "Original", "organization": org}
    saved = client.post("/api/bookmarks", json=original).raise_for_status().json()["bookmark"]
    write = "/api/organization/bookmarks/items/" + saved["id"]
    notes = "First line\nRésumé & notes"
    changes = {**org, "notes": notes}
    assert client.put(write, json=changes, headers={"x-test-account": uuid4().hex}).status_code == 404
    assert client.put(write, json={**changes, "archived": True}).status_code == 422
    assert client.put(write, json={**changes, "notes": "x\x00y"}).status_code == 422
    client.put(write, json=changes).raise_for_status()
    assert "notes" not in client.get("/api/bookmarks").json()[0]
    client.post("/api/bookmarks", json={**original, "notes": "Duplicate"}).raise_for_status()
    data = backup(client, "bookmarks")
    assert restore(client, "feeds", data).status_code == 422
    assert restore(client, "bookmarks", data, headers={"origin": "https://unrelated.test"}).status_code == 403
    client.delete(f"{DATA}/bookmarks").raise_for_status()
    assert restore(client, "bookmarks", data).raise_for_status().json() == {"restored": 1, "skipped": 0}
    bookmark, = client.get("/api/bookmarks").json()
    assert client.get("/api/bookmarks/" + bookmark["id"]).json()["notes"] == notes
    assert {k: bookmark[k] for k in ("title", "url", "folder_id", "tag_ids")} == {
        "url": original["url"], "title": original["title"], **org,
    }
    client.put(f"/api/bookmarks/{bookmark['id']}", json={"url": original["url"], "title": "Edited"}).raise_for_status()
    assert restore(client, "bookmarks", data).raise_for_status().json() == {"restored": 0, "skipped": 1}
    assert client.get("/api/bookmarks").json()[0]["title"] == "Edited"

    other = {"x-test-account": uuid4().hex}
    assert restore(client, "bookmarks", data, headers=other).raise_for_status().json()["restored"] == 1
    folders = client.get("/api/organization/bookmarks", headers=other).json()["folders"]
    restored = client.get("/api/bookmarks", headers=other).json()[0]
    child = next(folder for folder in folders if folder["id"] == restored["folder_id"])
    assert child["name"] == "Child" and child["parent_id"] != org["folder_id"]
    assert restored["tag_ids"] != org["tag_ids"]


def test_bookmark_zip_preserves_custom_folder_order(account_client):
    client = account_client
    org = organization(client, "bookmarks")
    a, b, c = [client.post("/api/bookmarks", json={
        "url": f"https://example.test/{x}", "title": x, "organization": org,
    }).raise_for_status().json()["bookmark"]["id"] for x in "abc"]
    client.put(f"/api/bookmarks/{a}/position", json={
        "folder_id": org["folder_id"], "target_id": c, "after": True,
    }).raise_for_status()
    data = backup(client, "bookmarks")
    client.delete(f"{DATA}/bookmarks").raise_for_status()
    restore(client, "bookmarks", data).raise_for_status()
    rows = client.get("/api/bookmarks", params={"folder_id": org["folder_id"], "include_descendants": False})
    assert [row["title"] for row in rows.raise_for_status().json()] == ["c", "a", "b"]


def test_feed_zip_restores_entries_and_reading_state_without_exposing_private_copies(account_client):
    client = account_client
    org = organization(client, "feeds")
    subscription, items = make_feed(client)
    client.put(f"/api/organization/feeds/items/{subscription['id']}", json={
        **org, "title": "Fixture feed", "opening_mode": "reader",
    }).raise_for_status()
    before = f"/api/feed-items/{items['Article 0']['id']}"
    client.put(before + "/viewed").raise_for_status()
    client.put(before + "/read", json={"read": True}).raise_for_status()
    client.put(before + "/progress", json={
        "anchor": "p-a-0", "character_offset": 6, "fraction": 0.4, "revision": 0,
    }).raise_for_status()
    data = backup(client, "feeds")
    client.delete(f"{DATA}/feeds").raise_for_status()
    assert restore(client, "feeds", data).raise_for_status().json() == {"restored": 1, "skipped": 0}
    assert restore(client, "feeds", data).raise_for_status().json() == {"restored": 0, "skipped": 1}
    (restored,) = client.get("/api/subscriptions").json()
    assert {k: restored[k] for k in ("title", "opening_mode", "folder_id", "tag_ids")} == {
        **org, "title": "Fixture feed", "opening_mode": "reader",
    }
    restored_items = client.get("/api/feed-items").json()["items"]
    assert len(restored_items) == len(items)
    entry = next(item for item in restored_items if item["title"] == "Article 0")
    after = f"/api/feed-items/{entry['id']}"
    assert client.get("/api/feed-items?recent=true").json()["items"] == [entry]
    assert entry["read"] and client.get(after).json()["body"] == "A readable paragraph.\n\nAnother paragraph."
    assert client.get(after + "/progress").json()["character_offset"] == 6
    other = {"x-test-account": uuid4().hex}
    client.post("/api/subscriptions", headers=other, json={"url": restored["url"]}).raise_for_status()
    assert client.get(after, headers=other).status_code == 404
    assert client.get("/api/feed-items", headers=other).json()["items"] == []
    with ZipFile(BytesIO(client.get(f"{DATA}/feeds/backup", headers=other).raise_for_status().content)) as exported:
        assert exported.read("entries.json") == b"[]\n"


def test_feed_zip_restores_virtual_articles_with_their_attribution(account_client):
    client = account_client
    with Session(engine()) as db, db.begin():
        view, _ = create_virtual(db, client.headers["x-test-account"], "Private digest")
        source = db.get(Subscription, view.id).source_id
        db.add(FeedItem(source_id=source, external_id="digest", title="Digest entry", author="Fixture agent",
                        body="**Fixture text**", body_format="markdown", sort_at=datetime.now(UTC),
                        source_references=[{"title": "Citation", "url": "https://example.test/citation"}]))
    data = backup(client, "feeds")
    client.delete(f"{DATA}/feeds").raise_for_status()
    assert restore(client, "feeds", data).raise_for_status().json()["restored"] == 1
    assert restore(client, "feeds", data).raise_for_status().json()["skipped"] == 1
    (feed,) = client.get("/api/subscriptions").json()
    entry, = client.get("/api/feed-items").json()["items"]
    restored = client.get(f"/api/feed-items/{entry['id']}").json()
    assert feed["kind"] == "virtual" and restored["author"] == "Fixture agent"
    assert restored["body_format"] == "markdown" and restored["body"] == "**Fixture text**"
    assert restored["source_references"][0]["title"] == "Citation"


def test_read_later_zip_restores_text_originals_and_document_progress(account_client, monkeypatch, tmp_path):
    from reader_station.config import settings
    from reader_station.feed_jobs import delete_document_object

    client = account_client
    monkeypatch.setenv("DOCUMENT_DIRECTORY", str(tmp_path))
    settings.cache_clear()
    try:
        subscription, entries = make_feed(client)
        saved = client.post("/api/library/feed", json={
            "item_id": entries["Article 3"]["id"], "subscription_id": subscription["id"],
        }).raise_for_status().json()
        org = organization(client, "read-later")
        changes = {**org, "title": "Reading list", "notes": "Follow up\nNext week"}
        client.put(f"/api/organization/read-later/items/{saved['id']}", json=changes).raise_for_status()
        pdf = b"%PDF-1.7\nOriginal synthetic document"
        document = client.post("/api/library/upload", content=pdf,
                               headers={"x-reader-filename": "Original.pdf"}).raise_for_status().json()
        epub_bytes = epub(("book/chapter.xhtml", "Original chapter")).read()
        book = client.post("/api/library/upload", content=epub_bytes,
                           headers={"x-reader-filename": "Original.epub"}).raise_for_status().json()
        for entry in (document, book):
            client.patch(f"/api/organization/read-later/items/{entry['id']}",
                         json={"folder_id": org["folder_id"]}).raise_for_status()
        client.put(f"/api/library/{saved['id']}/folder-position", json={
            "folder_id": org["folder_id"], "target_id": book["id"], "after": False,
        }).raise_for_status()
        old = f"/api/library/{document['id']}"
        location = {"kind": "pdf", "page": 3, "offset": 0.2}
        client.put(old + "/position", json={"location": location, "revision": 0}).raise_for_status()
        client.post(old + "/bookmarks", json={"location": location, "label": "Chapter"}).raise_for_status()
        client.put(f"/api/library/{book['id']}/viewed").raise_for_status()
        client.put(old + "/viewed").raise_for_status()
        client.put(f"/api/library/{saved['id']}/viewed").raise_for_status()
        client.put(old + "/state", json={"action": "archive"}).raise_for_status()
        data = backup(client, "read-later")
        client.delete(f"{DATA}/read-later").raise_for_status()
        delete_document_object.func(document["id"])
        delete_document_object.func(book["id"])
        assert restore(client, "read-later", data).raise_for_status().json() == {"restored": 3, "skipped": 0}
        assert restore(client, "read-later", data).raise_for_status().json() == {"restored": 0, "skipped": 3}
        assert restore(client, "read-later", backup(client, "read-later")).raise_for_status().json() == {
            "restored": 0, "skipped": 3,
        }
        archived, = client.get("/api/library?archived=true").raise_for_status().json()
        assert archived["kind"] == "pdf" and archived["reading_state"] == "in_progress"
        client.put(f"/api/library/{archived['id']}/state", json={"action": "restore"}).raise_for_status()
        items = {item["kind"]: item for item in client.get("/api/library").json()}
        scoped = client.get("/api/library", params={"folder_id": org["folder_id"], "include_descendants": False})
        assert [item["kind"] for item in scoped.raise_for_status().json()] == ["article", "epub", "pdf"]
        recent = client.get("/api/library?recent=true").raise_for_status().json()
        assert [item["kind"] for item in recent] == ["article", "pdf", "epub"]
        tagged = client.get("/api/library", params={"recent": True, "tag_id": org["tag_ids"]}).raise_for_status()
        assert tagged.json() == [items["article"]]
        restored = items["pdf"]
        assert restored["id"] != document["id"]
        path = f"/api/library/{restored['id']}"
        file = client.get(path + "/file").raise_for_status()
        assert file.content == pdf and "Original.pdf" in file.headers["content-disposition"]
        ebook = client.get(f"/api/library/{items['epub']['id']}/file").raise_for_status()
        assert ebook.content == epub_bytes and "Original.epub" in ebook.headers["content-disposition"]
        assert client.get(path).json()["position"]["location"] == location
        assert client.get(path + "/bookmarks").json()[0]["label"] == "Chapter"
        article = client.get(f"/api/library/{items['article']['id']}").json()
        assert article["body"] == "An excerpt without a publisher URL."
        edited = client.get(f"/api/library/{items['article']['id']}/edit").raise_for_status().json()
        assert edited["title_edited"] and edited["notes"] == changes["notes"] and edited["title"] == changes["title"]
        assert {k: article[k] for k in org} == org
    finally:
        settings.cache_clear()


def test_corrupt_document_archive_has_no_partial_restore(account_client, monkeypatch, tmp_path):
    from reader_station.config import settings

    client = account_client
    monkeypatch.setenv("DOCUMENT_DIRECTORY", str(tmp_path))
    settings.cache_clear()
    try:
        original = client.post("/api/library/upload", content=b"%PDF-1.7\nSynthetic").raise_for_status().json()
        data = backup(client, "read-later")
        edited = BytesIO()
        with ZipFile(BytesIO(data)) as source, ZipFile(edited, "w") as target:
            for name in source.namelist():
                if name.startswith("documents/"):
                    target.writestr(name, b"wrong")
                else:
                    target.writestr(name, source.read(name))
        other = {"x-test-account": uuid4().hex}
        assert restore(client, "read-later", edited.getvalue(), headers=other).status_code == 422
        assert client.get("/api/library", headers=other).json() == []
        assert {file.name for file in tmp_path.iterdir()} == {original["id"]}
    finally:
        settings.cache_clear()
