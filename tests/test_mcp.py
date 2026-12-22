from base64 import b64encode
from contextlib import contextmanager
from io import BytesIO
from uuid import uuid4

from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from reader_station.agent_models import AgentCredential, AgentWrite
from reader_station.config import settings
from reader_station.db import engine


def issue(client, name, scopes, **kwargs):
    response = client.post("/api/mcp-credentials", json={"name": name, "scopes": scopes, **kwargs})
    assert response.status_code == 201, response.text
    return response.json()


def call(client, credential, name, *, error=None, **arguments):
    response = client.post("/mcp", headers={
        "Authorization": f"Bearer {credential['token']}", "Accept": "application/json, text/event-stream",
    }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    if error is not None:
        assert result["isError"] and error in result["content"][0]["text"], result
        return
    assert not result.get("isError"), result
    return result["structuredContent"]


def test_mcp_bookmarks_subscriptions_and_organization(account_client):
    client = account_client
    manager = issue(client, "Organizer", ["manage", "read"])
    reader = issue(client, "Reader", ["read"])
    bookmark = {"url": "https://example.org/dispatch", "title": "Dispatch"}
    call(client, reader, "add_bookmark", error="manage scope", bookmark=bookmark)
    created = call(client, manager, "add_bookmark", bookmark=bookmark)
    bookmark_id = created["bookmark"]["id"]
    assert created["created"]
    assert not call(client, manager, "add_bookmark", bookmark=bookmark)["created"]
    call(client, manager, "edit_bookmark", bookmark_id=bookmark_id, bookmark={**bookmark, "title": "Renamed"})
    rss = {"url": f"https://example.invalid/{uuid4().hex}/rss"}
    subscription = call(client, manager, "add_subscription", subscription=rss)
    assert subscription["created"]
    assert not call(client, manager, "add_subscription", subscription=rss)["created"]
    call(client, manager, "update_subscription", subscription_id=subscription["id"], open_original=True)
    for kind, item_id, tool, path in [
        ("bookmarks", bookmark_id, "read_bookmarks", "/api/bookmarks"),
        ("feeds", subscription["id"], "list_subscriptions", "/api/subscriptions"),
    ]:
        parent = call(client, manager, "save_folder", kind=kind, folder={"name": "Parent"})
        child = call(client, manager, "save_folder", kind=kind, folder={"name": "Child", "parent_id": parent["id"]})
        call(client, manager, "save_folder", kind=kind, folder_id=child["id"],
             folder={"name": "Renamed folder", "parent_id": parent["id"]})
        tag = call(client, manager, "save_tag", kind=kind, tag={"name": "Research"})
        call(client, manager, "save_tag", kind=kind, tag_id=tag["id"], tag={"name": "Reading"})
        assignment = {"folder_id": child["id"], "tag_ids": [tag["id"]]}
        call(client, reader, "organize_item", error="manage scope", kind=kind, item_id=item_id, assignment=assignment)
        call(client, manager, "organize_item", kind=kind, item_id=item_id, assignment=assignment)
        filters = {"folder_id": parent["id"], "tag_id": tag["id"]}
        mcp_items = call(client, reader, tool, **filters)["result"]
        web_items = client.get(path, params=filters).json()
        assert mcp_items == web_items
        assert [item["id"] for item in web_items] == [item_id]
        organization = call(client, reader, "list_folders_and_tags", kind=kind)
        assert {"id": child["id"], "parent_id": parent["id"], "name": "Renamed folder"} in organization["folders"]
        assert organization["tags"] == [{"id": tag["id"], "name": "Reading"}]
    assert client.get("/api/bookmarks").json()[0]["title"] == "Renamed"
    assert client.get("/api/subscriptions").json()[0]["open_original"]


def test_virtual_publish_permissions_retries_and_audit(account_client):
    client = account_client
    account = client.headers["x-test-account"]
    manager = issue(client, "Organizer", ["manage", "read"])
    digest = call(client, manager, "create_virtual_feed", feed={"name": "Daily digest"})
    target = digest["id"]
    assert not call(client, manager, "create_virtual_feed", feed={"name": "Daily digest"})["created"]
    other = call(client, manager, "create_virtual_feed", feed={"name": "Other digest"})["id"]
    regular = call(client, manager, "add_subscription",
                   subscription={"url": f"https://example.invalid/{uuid4().hex}/atom"})["id"]
    reader = issue(client, "Reader", ["read"], feed_id=target)
    publisher = issue(client, "Digest agent", ["publish"], feed_id=target)
    wide_publisher = issue(client, "Publisher", ["publish"])
    discovery = client.post("/mcp", headers={
        "Authorization": f"Bearer {publisher['token']}", "Accept": "application/json, text/event-stream",
    }, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    assert discovery.status_code == 200
    tools = {tool["name"]: tool for tool in discovery.json()["result"]["tools"]}
    for name in ("publish_entry", "revise_entry"):
        assert "KaTeX" in tools[name]["description"]
        assert "$$x^2$$" in tools[name]["description"]
        assert "$$x^2$$" in str(tools[name]["inputSchema"])
    assert "token" not in client.get("/api/mcp-credentials").json()[0]
    assert client.post("/api/mcp-credentials", json={"name": "Invalid", "scopes": ["manage"], "feed_id": target}).status_code == 422
    assert client.post("/api/mcp-credentials", json={"name": "Invalid", "scopes": ["read"], "feed_id": regular}).status_code == 404
    assert client.post("/mcp").status_code == 401
    assert [row["id"] for row in call(client, reader, "list_subscriptions")["result"]] == [target]
    call(client, reader, "read_bookmarks", error="limited")
    call(client, reader, "list_folders_and_tags", error="limited", kind="feeds")
    call(client, publisher, "list_subscriptions", error="read scope")
    images = [
        {"url": "https://example.org/cover.png", "alt": "Cover image", "after_paragraph": 0},
        {"url": "https://example.org/chart.png", "alt": "Results chart", "after_paragraph": 1},
    ]
    article = {"title": "Today", "body": "Verified news.\n\nMore details.", "images": images,
               "references": [{"url": "https://example.org/story", "title": "Story"}]}
    args = {"subscription_id": target, "idempotency_key": "digest:2026-12-08", "article": article}
    call(client, reader, "publish_entry", error="publish scope", **args)
    call(client, publisher, "publish_entry", error="limited", **{**args, "subscription_id": other})
    call(client, wide_publisher, "publish_entry", error="Virtual feed not found", **{**args, "subscription_id": regular})
    call(client, publisher, "publish_entry", error="body_format", **{
        **args, "article": {**article, "body_format": "html"},
    })
    for url in ("/cover.png", "http://example.org/cover.png", "https://localhost/cover.png", "https://user@example.org/cover.png"):
        call(client, publisher, "publish_entry", error="absolute public HTTPS", **{
            **args, "article": {**article, "images": [{"url": url}]},
        })
    created = call(client, publisher, "publish_entry", **args)
    assert created["created"]
    entry = created["article"]
    item_id = entry["id"]
    assert entry["ai_generated"] and entry["agent_id"] == publisher["id"] and entry["author"] == "Digest agent"
    assert entry["source_references"] == article["references"]
    assert entry["images"] == images
    assert entry["body_format"] == "plain"
    listed = call(client, reader, "list_feed_entries")["items"][0]
    assert listed["id"] == item_id and listed["thumbnail_url"] == images[0]["url"]
    call(client, reader, "list_feed_entries", error="limited", subscription_id=other)
    assert call(client, reader, "list_feed_entries", until=entry["received_at"])["items"] == []
    revision = {"title": article["title"],
                "body": "# Revised\n\nMore **details**: $$x^2$$ costs $4.40.\n\n$$\np^N\n$$\n", "body_format": "markdown",
                "references": article["references"]}
    revise_args = {"subscription_id": target, "item_id": item_id}
    revised = call(client, publisher, "revise_entry", **revise_args, article=revision)
    assert revised["id"] == item_id and revised["published_at"] == entry["published_at"]
    assert revised["images"] == images
    assert revised["body_format"] == "markdown" and revised["body"] == revision["body"]
    replacement = [{"url": "https://example.org/revised.png", "alt": "Updated cover", "after_paragraph": 0}]
    call(client, publisher, "revise_entry", **revise_args, article={**revision, "images": replacement})
    retried = call(client, publisher, "publish_entry", **args)
    assert not retried["created"] and retried["article"]["images"] == replacement
    assert retried["article"]["body_format"] == "markdown"
    read = call(client, reader, "read_entry", item_id=item_id)
    assert read["body"] == revision["body"] and read["body_format"] == "markdown"
    api_reader = issue(client, "API reader", ["read"], kind="api")
    api_headers = {"Authorization": f"Bearer {api_reader['token']}"}
    for response in (client.get(f"/api/feed-items/{item_id}"), client.get(f"/api/v1/feed-items/{item_id}", headers=api_headers)):
        detail = response.raise_for_status().json()
        assert detail["body"] == revision["body"] and detail["body_format"] == "markdown"
        assert detail["images"] == replacement and detail["thumbnail_url"] == replacement[0]["url"]
    api_list = client.get("/api/v1/feed-items", headers=api_headers, params={"subscription_id": target}).raise_for_status().json()
    assert api_list["items"][0]["thumbnail_url"] == replacement[0]["url"]
    saved = client.post("/api/library/feed", json={"item_id": item_id}).raise_for_status().json()
    plain_revision = {**article, "images": []}
    cleared = call(client, publisher, "revise_entry", **revise_args, article=plain_revision)
    assert cleared["images"] == [] and cleared["thumbnail_url"] is None
    assert cleared["body_format"] == "plain"
    saved_detail = client.get(f"/api/v1/library/{saved['id']}", headers=api_headers).raise_for_status().json()
    assert saved_detail["body_format"] == "markdown" and saved_detail["body"] == revision["body"]
    with Session(engine()) as db:
        row = db.scalar(select(AgentCredential).where(AgentCredential.account == account, AgentCredential.name == "Digest agent"))
        assert row.token_hash != publisher["token"]
        writes = db.scalars(select(AgentWrite).where(AgentWrite.account == account, AgentWrite.target_id == row.feed_id)).all()
        assert [write.action for write in writes] == ["virtual.create"]
        events = db.scalars(select(AgentWrite).where(AgentWrite.account == account, AgentWrite.credential_id == row.id)).all()
        actions = [write.action for write in events]
        assert len(actions) == 4 and actions.count("virtual.publish") == 1 and actions.count("virtual.revise") == 3
        assert all(str(write.target_id) == item_id for write in events)
    outsider = uuid4().hex
    with outsider_headers(client, outsider):
        stranger = issue(client, "Outsider", ["manage", "publish", "read"])
        assert call(client, stranger, "list_subscriptions")["result"] == []
        call(client, stranger, "read_entry", error="not found", item_id=item_id)
        call(client, stranger, "publish_entry", error="not found", **args)
        assert client.post("/api/mcp-credentials", json={"name": "Forbidden", "scopes": ["read"], "feed_id": target}).status_code == 404
        assert client.delete(f"/api/mcp-credentials/{publisher['id']}").status_code == 404
    assert client.delete(f"/api/mcp-credentials/{publisher['id']}").status_code == 204
    response = client.post("/mcp", headers={"Authorization": f"Bearer {publisher['token']}"})
    assert response.status_code == 401




def test_private_virtual_images(account_client, tmp_path, monkeypatch):
    client = account_client
    monkeypatch.setattr(settings(), "document_directory", str(tmp_path))
    monkeypatch.setattr(settings(), "document_s3_bucket", "")
    manager = issue(client, "Manager", ["manage"])
    feed = call(client, manager, "create_virtual_feed", feed={"name": "Private illustrations"})["id"]
    other = call(client, manager, "create_virtual_feed", feed={"name": "Another feed"})["id"]
    publisher = issue(client, "Publisher", ["publish"], feed_id=feed)
    other_publisher = issue(client, "Other publisher", ["publish"], feed_id=other)
    reader = issue(client, "Reader", ["read"], feed_id=feed)
    api_reader = issue(client, "API reader", ["read"], kind="api")
    api_headers = {"Authorization": f"Bearer {api_reader['token']}"}

    raw = BytesIO()
    with Image.new("RGBA", (3, 2), (33, 132, 93, 127)) as fixture:
        fixture.save(raw, format="PNG")
    args = {"subscription_id": feed, "data_base64": b64encode(raw.getvalue()).decode()}
    call(client, reader, "upload_feed_image", error="publish scope", **args)
    call(client, publisher, "upload_feed_image", error="limited", **{**args, "subscription_id": other})
    call(client, publisher, "upload_feed_image", error="standard base64", **{**args, "data_base64": "!!"})
    call(client, publisher, "upload_feed_image", error="valid PNG", **{
        **args, "data_base64": b64encode(b'<svg xmlns="http://www.w3.org/2000/svg"/>').decode(),
    })
    uploaded = call(client, publisher, "upload_feed_image", **args)
    assert uploaded["created"]
    image_id = uploaded["image_id"]
    assert call(client, publisher, "upload_feed_image", **args) == {"image_id": image_id, "created": False}

    article = {"title": "Illustrated digest", "body": "First paragraph.\n\nSecond paragraph.", "images": [
        {"image_id": image_id, "alt": "Private chart", "after_paragraph": 1},
    ]}
    call(client, other_publisher, "publish_entry", error="not found in this virtual feed",
         subscription_id=other, idempotency_key="cross-feed", article=article)
    published = call(client, publisher, "publish_entry", subscription_id=feed,
                     idempotency_key="illustrated", article=article)["article"]
    item_id = published["id"]
    path = f"/api/feed-items/{item_id}/images/{image_id}"
    assert published["thumbnail_url"] == path
    assert published["images"] == [{"url": path, "alt": "Private chart", "after_paragraph": 1}]
    response = client.get(path).raise_for_status()
    assert response.headers["content-type"] == "image/png"
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["cross-origin-resource-policy"] == "same-origin"
    with Image.open(BytesIO(response.content)) as image:
        assert image.getpixel((0, 0)) == (33, 132, 93, 127)
    api_path = client.get(f"/api/v1/feed-items/{item_id}", headers=api_headers).raise_for_status().json()["images"][0]["url"]
    assert client.get(api_path, headers=api_headers).raise_for_status().content == response.content
    assert client.get(api_path).status_code == 401

    unillustrated = call(client, publisher, "publish_entry", subscription_id=feed, idempotency_key="plain",
                         article={**article, "images": []})["article"]
    assert client.get(path.replace(item_id, unillustrated["id"])).status_code == 404
    backup = client.get("/api/account/data/feeds/backup").raise_for_status().content
    with outsider_headers(client, uuid4().hex):
        outsider_api = issue(client, "Other account reader", ["read"], kind="api")
        assert client.get(path).status_code == 404
        assert client.get(api_path, headers={"Authorization": f"Bearer {outsider_api['token']}"}).status_code == 404
        restored = client.post("/api/account/data/feeds/restore", content=backup).raise_for_status().json()
        assert restored["restored"] == 2
        restored_items = client.get("/api/feed-items").raise_for_status().json()["items"]
        restored_path = next(item["thumbnail_url"] for item in restored_items if item["thumbnail_url"])
        assert restored_path != path
        assert client.get(restored_path).raise_for_status().content == response.content

    call(client, publisher, "revise_entry", subscription_id=feed, item_id=item_id, article={**article, "images": []})
    assert client.get(path).status_code == 404
    assert client.delete(f"/api/subscriptions/{feed}").status_code == 204
    with Session(engine()) as db:
        assert db.scalar(select(AgentWrite.action).where(AgentWrite.target_id == image_id)) == "virtual.upload_image"
        assert db.scalar(text("SELECT count(*) FROM procrastinate_jobs WHERE queueing_lock = :lock"),
                         {"lock": f"delete-document:{image_id}"}) == 1


@contextmanager
def outsider_headers(client, outsider):
    previous = client.headers["x-test-account"]
    client.headers["x-test-account"] = outsider
    try:
        yield
    finally:
        client.headers["x-test-account"] = previous
