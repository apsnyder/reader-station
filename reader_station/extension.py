import json
import os
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, HTTPException, Response

from .config import settings

router = APIRouter()

# Only distribute bundle assets, even when a development build has extra files.
BUNDLE_FILES = (
    "background.js", "bridge.js", "extract.js", "permission.html", "permission.js",
    "Readability.js", "LICENSE.md",
)


@router.get("/safari-extension.zip", include_in_schema=False)
def safari_extension() -> Response:
    root = Path(os.environ.get("READER_SAFARI_EXTENSION", "safari-extension/dist"))
    if not all((root / name).is_file() for name in ("manifest.json", *BUNDLE_FILES)):
        raise HTTPException(404, "The Safari extension is unavailable in this build.")
    origin = settings().public_url
    url = urlsplit(origin)
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["content_scripts"][0]["matches"] = [f"{url.scheme}://{url.hostname}/*"]
    manifest["content_scripts"][0]["js"].insert(0, "origin.js")
    manifest["background"]["scripts"].insert(0, "origin.js")
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("Reader Station/manifest.json", json.dumps(manifest, indent=2))
        archive.writestr("Reader Station/origin.js", f"globalThis.READER_STATION_ORIGIN = {json.dumps(origin)};\n")
        for name in BUNDLE_FILES:
            archive.write(root / name, f"Reader Station/{name}")
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="reader-station-safari.zip"'})
