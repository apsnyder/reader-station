import json
from io import BytesIO
from pathlib import Path
from shutil import copyfile
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from reader_station.app import app
from reader_station.config import settings


@pytest.mark.parametrize(("origin", "pattern"), [
    ("https://reader.example.org:8443", "https://reader.example.org/*"),
    ("http://127.0.0.1:18088", "http://127.0.0.1/*"),
])
def test_download_targets_only_the_configured_reader_origin(monkeypatch, tmp_path, origin, pattern):
    monkeypatch.setenv("PUBLIC_URL", origin)
    copyfile(Path("safari-extension/manifest.json"), tmp_path / "manifest.json")
    for name in ("background.js", "bridge.js", "extract.js", "permission.html", "permission.js",
                 "Readability.js", "LICENSE.md", ".env", "local.js"):
        (tmp_path / name).touch()
    monkeypatch.setenv("READER_SAFARI_EXTENSION", str(tmp_path))
    settings.cache_clear()
    try:
        result = TestClient(app).get("/safari-extension.zip")
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            manifest = json.loads(archive.read("Reader Station/manifest.json"))
            assert manifest["content_scripts"][0]["matches"] == [pattern]
            assert manifest["content_scripts"][0]["js"] == ["origin.js", "bridge.js"]
            assert "Reader Station/.env" not in archive.namelist()
            assert "Reader Station/local.js" not in archive.namelist()
            assert "Reader Station/LICENSE.md" in archive.namelist()
            assert "cookies" not in manifest["permissions"]
            assert origin.encode() in archive.read("Reader Station/origin.js")
        (tmp_path / "Readability.js").unlink()
        assert TestClient(app).get("/safari-extension.zip").status_code == 404
    finally:
        settings.cache_clear()
