from uuid import uuid4


def test_api_tokens_are_account_scoped_read_only_and_revocable(account_client):
    client = account_client
    bookmark = client.post("/api/bookmarks", json={
        "url": "https://example.test/api-token", "title": "Private bookmark",
    }).raise_for_status().json()["bookmark"]
    saved = client.post("/api/library/url", json={
        "url": "https://example.test/api-reader",
    }).raise_for_status().json()
    assert client.post("/api/mcp-credentials", json={
        "kind": "api", "name": "Invalid", "scopes": ["manage"],
    }).status_code == 422
    api_token = client.post("/api/mcp-credentials", json={
        "kind": "api", "name": "Test API", "scopes": ["read"],
    }).raise_for_status().json()
    mcp_token = client.post("/api/mcp-credentials", json={
        "name": "Test MCP", "scopes": ["read"],
    }).raise_for_status().json()
    assert mcp_token["kind"] == "mcp"
    metadata = client.get("/api/mcp-credentials").raise_for_status().json()
    assert {entry["kind"] for entry in metadata} == {"mcp", "api"}
    assert all("token" not in entry for entry in metadata)

    headers = {"Authorization": f"Bearer {api_token['token']}", "x-test-account": uuid4().hex}
    assert client.get("/api/v1/bookmarks", headers=headers).raise_for_status().json() == [bookmark]
    assert client.get(f"/api/v1/library/{saved['id']}", headers=headers).raise_for_status().json()["id"] == saved["id"]
    assert client.get("/api/v1/organization/bookmarks", headers=headers).raise_for_status().json() == {"folders": [], "tags": []}
    assert client.post("/api/v1/bookmarks", headers=headers, json=bookmark).status_code == 405
    assert client.post("/mcp", headers=headers, json={}).status_code == 401
    assert client.get("/api/v1/bookmarks", headers={"Authorization": f"Bearer {mcp_token['token']}"}).status_code == 401
    assert client.get("/api/v1/bookmarks").status_code == 401

    path = f"/api/mcp-credentials/{api_token['id']}"
    assert client.delete(path, headers=headers).status_code == 404
    assert client.delete(path).status_code == 204
    assert client.get("/api/v1/bookmarks", headers=headers).status_code == 401
