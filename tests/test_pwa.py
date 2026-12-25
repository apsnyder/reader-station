import json
from pathlib import Path
from struct import unpack

from reader_station import app as application

frontend = Path(__file__).resolve().parents[1] / "frontend"


def test_install_manifest_icons_and_shortcuts(account_client, monkeypatch, tmp_path):
    monkeypatch.setattr(application, "web_root", tmp_path)
    assert account_client.get("/manifest.webmanifest").status_code == 404
    assert account_client.get("/reader-offline.js").status_code == 404
    index = (frontend / "index.html").read_text()
    (tmp_path / "index.html").write_text(index)
    assert 'rel="manifest" href="/manifest.webmanifest"' in index
    raw = (frontend / "public/manifest.webmanifest").read_text()
    (tmp_path / "manifest.webmanifest").write_text(raw)
    response = account_client.get("/manifest.webmanifest").raise_for_status()
    assert response.headers["content-type"] == "application/manifest+json"
    assert response.headers["cache-control"] == "no-cache"
    manifest = response.json()
    assert manifest == json.loads(raw)
    assert manifest["id"] == manifest["scope"] == manifest["start_url"] == "/"
    assert manifest["display"] == "standalone"
    assert [link["url"] for link in manifest["shortcuts"]] == ["/feeds", "/bookmarks", "/read-later"]
    for link in manifest["shortcuts"]:
        assert account_client.get(link["url"]).raise_for_status().text == index
    icons = manifest["icons"]
    assert {"192x192", "512x512"} <= {icon["sizes"] for icon in icons if "purpose" not in icon}
    assert any(icon.get("purpose") == "maskable" for icon in icons)
    assert 'rel="apple-touch-icon" sizes="180x180" href="/assets/pwa/signal-apple.png"' in index
    for icon in icons + [{"src": "/assets/pwa/signal-apple.png", "sizes": "180x180"}]:
        image = (frontend / "public" / icon["src"].lstrip("/")).read_bytes()
        assert image.startswith(b"\x89PNG\r\n\x1a\n")
        width, height = unpack(">II", image[16:24])
        assert icon["sizes"] == f"{width}x{height}"


def test_worker_served_at_root_with_revalidation(account_client, monkeypatch, tmp_path):
    monkeypatch.setattr(application, "web_root", tmp_path)
    (tmp_path / "reader-offline.js").write_text("// offline worker")
    response = account_client.get("/reader-offline.js").raise_for_status()
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["cache-control"] == "no-cache"
    assert response.text == "// offline worker"
