from datetime import UTC, datetime, timedelta
from functools import lru_cache
from hashlib import sha256
from hmac import digest
from secrets import token_urlsafe

import httpx
from authlib.integrations.base_client import OAuthError
from authlib.integrations.starlette_client import OAuth
from joserfc.errors import JoseError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .config import settings
from .db import BrowserSession, get_db
from .reader_accounts import ReaderAccount, ReaderAdminAudit, active_account

router = APIRouter(prefix="/auth", include_in_schema=False)
LOCAL_ACCOUNT = "single-user"
LOGIN_COOKIE = "reader_station_login"
SESSION_COOKIE = "reader_station_session"


class Viewer(BaseModel):
    name: str
    mode: str
    reader_admin: bool = False


def oidc_account(subject: str) -> str:
    value = f"{settings().oidc_issuer}\0{subject}"
    return sha256(value.encode()).hexdigest()


def admin_accounts() -> set[str]:
    config = settings()
    if config.auth_mode != "oidc":
        return set()
    return {oidc_account(subject.strip()) for subject in config.reader_admin_subjects.split(",") if subject.strip()}


def session_key(token: str) -> str:
    # Keyed hashing also invalidates all existing cookies when the secret rotates.
    return digest(settings().session_secret.get_secret_value().encode(), token.encode(), "sha256").hex()


def start_session(db: Session, ttl: int, *, data=None, account=None, name=None) -> str:
    token = token_urlsafe(32)
    now = datetime.now(UTC)
    if account is not None and account != LOCAL_ACCOUNT:
        statement = insert(ReaderAccount).values(key=account, name=name, last_signed_in_at=now)
        active_key = db.scalar(statement.on_conflict_do_update(
            index_elements=[ReaderAccount.key],
            set_={"name": statement.excluded.name, "last_signed_in_at": now},
            where=ReaderAccount.disabled_at.is_(None),
        ).returning(ReaderAccount.key))
        if active_key is None:
            record_sign_in_failure(db, "account_suspended", account=account)
            raise HTTPException(403, "This Reader account is suspended.")
        db.add(ReaderAdminAudit(actor=account, target=account, action="sign_in"))
    db.execute(delete(BrowserSession).where(BrowserSession.expires_at <= now))
    db.add(BrowserSession(
        key=session_key(token), expires_at=now + timedelta(seconds=ttl),
        data=data or {}, account=account, name=name,
    ))
    db.commit()
    return token


def viewer_session(request: Request, db: Session = Depends(get_db)) -> tuple[str, Viewer]:
    if settings().auth_mode == "single-user":
        return LOCAL_ACCOUNT, Viewer(name="Local reader", mode="single-user")
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        session = db.scalar(select(BrowserSession).where(
            BrowserSession.key == session_key(token), BrowserSession.expires_at > datetime.now(UTC),
            active_account(BrowserSession.account),
        ))
        if session and session.account:
            return session.account, Viewer(name=session.name or "Reader", mode="oidc",
                                           reader_admin=session.account in admin_accounts())
    raise HTTPException(401, "Sign in to continue")


@lru_cache
def identity():
    config = settings()
    oauth = OAuth()
    return oauth.register(
        name="identity", client_id=config.oidc_client_id,
        client_secret=config.oidc_client_secret.get_secret_value(),
        server_metadata_url=config.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration",
        client_kwargs={"scope": "openid", "code_challenge_method": "S256",
                       "token_endpoint_auth_method": "client_secret_basic", "timeout": 10},
    )


def set_cookie(response: Response, name: str, token: str, ttl: int):
    response.set_cookie(name, token, max_age=ttl, secure=True, httponly=True, samesite="lax")


@router.get("/login")
async def login(request: Request, db: Session = Depends(get_db)):
    config = settings()
    if config.auth_mode != "oidc":
        raise HTTPException(404)
    request.scope["session"] = {}
    try:
        client = identity()
        metadata = await client.load_server_metadata()
        if metadata.get("issuer") != config.oidc_issuer:
            raise HTTPException(502, "Unexpected identity issuer")
        response = await client.authorize_redirect(request, config.public_url + "/auth/callback")
    except httpx.HTTPError:
        raise HTTPException(502, "Identity provider is unavailable") from None
    token = await run_in_threadpool(start_session, db, 600, data=request.session)
    set_cookie(response, LOGIN_COOKIE, token, 600)
    return response


def record_sign_in_failure(db: Session, reason: str, *, account: str | None = None):
    db.add(ReaderAdminAudit(actor=account, target=account, action="sign_in_failed", reason=reason))
    db.commit()


def consume_login(db: Session, token: str) -> dict | None:
    state = db.execute(delete(BrowserSession).where(
        BrowserSession.key == session_key(token), BrowserSession.account.is_(None),
        BrowserSession.expires_at > datetime.now(UTC),
    ).returning(BrowserSession.data)).scalar_one_or_none()
    db.commit()
    return state


@router.get("/callback")
async def callback(request: Request, db: Session = Depends(get_db)):
    if settings().auth_mode != "oidc":
        raise HTTPException(404)
    token = request.cookies.get(LOGIN_COOKIE)
    state = await run_in_threadpool(consume_login, db, token) if token else None
    if not state:
        raise HTTPException(400, "Sign-in attempt expired. Open Reader Station and try again.")
    request.scope["session"] = state
    try:
        result = await identity().authorize_access_token(
            request, claims_options={"iss": {"essential": True, "value": settings().oidc_issuer}},
        )
        claims = result.get("userinfo") or {}
        subject = claims.get("sub")
    except (OAuthError, JoseError, httpx.HTTPError, ValueError) as error:
        reason = ("authorization_denied" if isinstance(error, OAuthError) and error.error == "access_denied"
                  else "identity_unavailable" if isinstance(error, httpx.RequestError) else "invalid_response")
        # Only audit failures tied to a consumed Reader login session. An
        # unauthenticated hit to the callback cannot create a database row.
        await run_in_threadpool(record_sign_in_failure, db, reason)
        raise HTTPException(403, "Sign-in could not be completed. Open Reader Station and try again.") from None
    if not isinstance(subject, str) or not subject:
        await run_in_threadpool(record_sign_in_failure, db, "invalid_response")
        raise HTTPException(403, "Identity response is missing a subject")
    name = claims.get("name") or claims.get("preferred_username") or "Reader"
    ttl = 12 * 60 * 60
    session = await run_in_threadpool(start_session, db, ttl, account=oidc_account(subject), name=str(name)[:300])
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(LOGIN_COOKIE, secure=True, httponly=True, samesite="lax")
    set_cookie(response, SESSION_COOKIE, session, ttl)
    return response


@router.post("/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE)
    if settings().auth_mode == "oidc" and token:
        account = db.scalar(delete(BrowserSession).where(
            BrowserSession.key == session_key(token), BrowserSession.account.is_not(None),
            BrowserSession.expires_at > datetime.now(UTC),
        ).returning(BrowserSession.account))
        if account:
            db.add(ReaderAdminAudit(actor=account, target=account, action="sign_out"))
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax")
    return response
