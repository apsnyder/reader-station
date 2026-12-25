import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.routing import Route

from . import __version__
from .account_data import router as account_data_router
from .account_admin import router as account_admin_router
from .account_restore import router as restore_router
from .agent_credentials import router as credentials_router
from .auth import Viewer, router as auth_router, viewer_session
from .bookmarks import (BookmarkDetail, BookmarkInput, BookmarkView, SavedBookmark, get_bookmark,
                        list_bookmarks, remove_bookmark, save_bookmark, update_bookmark)
from .client_api import router as client_api_router
from .config import settings
from .db import Bookmark, engine, get_db
from .feeds import router as feed_router
from .feed_catalog import router as catalog_router
from .extension import router as extension_router
from .interchange import router as interchange_router
from .library import BookmarkRow, bookmark_rows, router as library_router

from .mcp_server import protected_mcp, server
from .organization import Assignment, ItemMove, ItemNotes, add_organization, reorder_item, router as organization_router
from .reader import Device, DisplayPreferences, router as reader_router
from .reader_models import ReaderSettings

# FastMCP's own localhost protection can be replaced by the fixed origin guard below.
server.settings.transport_security.enable_dns_rebinding_protection = False
mcp_app = server.streamable_http_app()


@asynccontextmanager
async def lifespan(_app):
    settings()
    async with server.session_manager.run():
        yield


app = FastAPI(title="Reader Station", version=__version__, lifespan=lifespan,
              openapi_url="/api/openapi.json", docs_url=None, redoc_url=None,
              max_body_size=6 * 1024**2)
app.include_router(auth_router)
app.include_router(account_data_router)
app.include_router(account_admin_router)
app.include_router(restore_router)
app.include_router(feed_router)
app.include_router(catalog_router)
app.include_router(extension_router)
app.include_router(interchange_router)
app.include_router(reader_router)
app.include_router(library_router)
app.include_router(credentials_router)
app.include_router(client_api_router)

app.include_router(organization_router)


@app.middleware("http")
async def request_guards(request: Request, call_next):
    path = request.url.path
    origin = request.headers.get("origin")
    public_url = settings().public_url
    unsafe = request.method not in {"GET", "HEAD", "OPTIONS"}
    mcp_request = path in {"/mcp", "/mcp/"}
    catalog_maintenance = path == "/api/feed-catalog" and request.method == "PUT" and origin is None
    if ((mcp_request and origin and origin != public_url)
        or (unsafe and (path.startswith("/api/") or path == "/auth/logout") and origin != public_url and not catalog_maintenance)):
        return JSONResponse({"detail": "Origin is not allowed"}, status_code=403)
    response = await call_next(request)
    if path.startswith(("/api/", "/auth/")) or mcp_request:
        response.headers.setdefault("Cache-Control", "no-store")
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers.setdefault("Content-Security-Policy", (
        "default-src 'self'; img-src 'self' https: blob: data:; frame-src 'self' blob:; style-src 'self' 'unsafe-inline' blob: data:; font-src 'self' blob: data:; script-src 'self' 'wasm-unsafe-eval'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ))
    return response


@app.get("/healthz", include_in_schema=False)
def health():
    return {"status": "ok"}


@app.get("/readyz", include_in_schema=False)
def ready():
    try:
        with engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "Database unavailable") from None
    return {"status": "ready"}


class ViewerInfo(Viewer):
    version: str
    account_scope: str
    display: dict[Device, DisplayPreferences]


@app.get("/api/viewer")
def current_viewer(viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> ViewerInfo:
    display = db.execute(select(ReaderSettings.device, ReaderSettings.display)
                         .where(ReaderSettings.account == viewer[0])).all()
    return ViewerInfo(**viewer[1].model_dump(), version=__version__, account_scope=viewer[0], display=dict(display))


@app.get("/api/bookmarks", response_model_exclude_unset=True)
def bookmarks(limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0),
              folder_id: UUID | None = None, tag_id: list[UUID] | None = Query(None),
              include_descendants: bool = True, unfiled: bool = False,
              viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> list[BookmarkRow]:
    rows = list_bookmarks(db, viewer[0], limit, offset, folder_id, tag_id,
                          include_descendants=include_descendants, unfiled=unfiled)
    return bookmark_rows(db, viewer[0], rows)


class OrganizedBookmarkInput(BookmarkInput):
    organization: Assignment | None = None
    organize_if_new: bool | None = None
    notes: ItemNotes | None = None


@app.post("/api/bookmarks", status_code=201, responses={200: {"model": SavedBookmark}})
def create_bookmark(data: OrganizedBookmarkInput, response: Response, viewer=Depends(viewer_session),
                    db: Session = Depends(get_db)) -> SavedBookmark:
    result = save_bookmark(db, viewer[0], data)
    if result.created and data.notes:
        db.get(Bookmark, result.bookmark.id).notes = data.notes
    if data.organization is not None and (result.created or not data.organize_if_new):
        assignment = add_organization(db, viewer[0], "bookmarks", result.bookmark.id, data.organization)
        result.bookmark = result.bookmark.model_copy(update=assignment.model_dump())
    db.commit()
    if not result.created:
        response.status_code = 200
    return result


class BookmarkInfo(BookmarkDetail):
    library_id: UUID | None


@app.get("/api/bookmarks/{bookmark_id}")
def bookmark_detail(bookmark_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> BookmarkInfo:
    bookmark = get_bookmark(db, viewer[0], bookmark_id)
    linked = bookmark_rows(db, viewer[0], [bookmark])[0]
    return BookmarkInfo(**bookmark.model_dump(), library_id=linked.library_id)


@app.put("/api/bookmarks/{bookmark_id}/position", status_code=204)
def move_bookmark(bookmark_id: UUID, data: ItemMove, viewer=Depends(viewer_session),
                  db: Session = Depends(get_db)) -> Response:
    reorder_item(db, viewer[0], "bookmarks", bookmark_id, data)
    db.commit()
    return Response(status_code=204)


@app.put("/api/bookmarks/{bookmark_id}")
def edit_bookmark(bookmark_id: UUID, data: BookmarkInput, viewer=Depends(viewer_session),
                  db: Session = Depends(get_db)) -> BookmarkView:
    result = update_bookmark(db, viewer[0], bookmark_id, data)
    db.commit()
    return result


@app.delete("/api/bookmarks/{bookmark_id}", status_code=204)
def delete_bookmark(bookmark_id: UUID, viewer=Depends(viewer_session),
                    db: Session = Depends(get_db)) -> Response:
    if not remove_bookmark(db, viewer[0], bookmark_id):
        raise HTTPException(404, "Bookmark not found")
    return Response(status_code=204)


class MCPRoute:
    async def __call__(self, scope, receive, send):
        await self.endpoint(scope, receive, send)

    def __init__(self):
        self.endpoint = protected_mcp(server.session_manager.handle_request)


app.routes.append(Route("/mcp", MCPRoute(), include_in_schema=False))

web_root = Path(os.environ.get("READER_WEB_ROOT", "frontend/dist"))
if (web_root / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=web_root / "assets"), name="assets")


@app.get("/", include_in_schema=False)
@app.get("/bookmarks", include_in_schema=False)
@app.get("/feeds", include_in_schema=False)
@app.get("/feeds/explore", include_in_schema=False)
@app.get("/read-later", include_in_schema=False)
@app.get("/read-later/{item_id:uuid}", include_in_schema=False)
@app.get("/settings", include_in_schema=False)
@app.get("/settings/keys", include_in_schema=False)
@app.get("/settings/user", include_in_schema=False)
@app.get("/account/access", include_in_schema=False)
@app.get("/account/admin", include_in_schema=False)
@app.get("/account/browser-extension", include_in_schema=False)
def web_app():
    index = web_root / "index.html"
    if not index.is_file():
        raise HTTPException(503, "Frontend build is unavailable")
    return FileResponse(index, headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    manifest = web_root / "manifest.webmanifest"
    if not manifest.is_file():
        raise HTTPException(404, "Installation requires a production build.")
    return FileResponse(manifest, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@app.get("/reader-offline.js", include_in_schema=False)
def offline_worker():
    script = web_root / "reader-offline.js"
    if not script.is_file():
        raise HTTPException(404, "Offline support requires a production build.")
    return FileResponse(script, media_type="text/javascript", headers={"Cache-Control": "no-cache"})
