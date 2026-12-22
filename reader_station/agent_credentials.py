from datetime import UTC, datetime
from hashlib import sha256
from secrets import token_urlsafe
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .agent_models import AgentCredential, AgentWrite
from .auth import viewer_session
from .db import get_db
from .feed_models import FeedSource, Subscription
from .organization import NameInput
from .reader_accounts import active_account

router = APIRouter(prefix="/api/mcp-credentials")
Scope = Literal["read", "manage", "publish"]
CredentialKind = Literal["mcp", "api"]
api_bearer = HTTPBearer(auto_error=False, scheme_name="ReaderStationAPIToken")


class CredentialInput(NameInput):
    kind: CredentialKind = "mcp"
    scopes: set[Scope] = Field(min_length=1, max_length=3)
    feed_id: UUID | None = None

    @model_validator(mode="after")
    def check_feed_scope(self):
        if self.kind == "api" and (self.scopes != {"read"} or self.feed_id):
            raise ValueError("API tokens support account-wide read access.")
        if self.feed_id and "manage" in self.scopes:
            raise ValueError("Feed-specific credentials support read and publish scopes.")
        return self


class CredentialView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    kind: CredentialKind
    scopes: list[Scope]
    feed_id: UUID | None
    created_at: datetime
    revoked_at: datetime | None


class NewCredential(CredentialView):
    token: str


def token_hash(token: bytes) -> str:
    return sha256(token).hexdigest()


def active_credentials(digest: str, kind: CredentialKind):
    return select(AgentCredential).where(
        AgentCredential.token_hash == digest, AgentCredential.kind == kind, AgentCredential.revoked_at.is_(None),
        active_account(AgentCredential.account),
    )


def api_read_account(auth: HTTPAuthorizationCredentials | None = Depends(api_bearer),
                     db: Session = Depends(get_db)) -> str:
    credential = None
    if auth and auth.credentials.startswith("rs_api_") and len(auth.credentials) < 256:
        credential = db.scalar(active_credentials(token_hash(auth.credentials.encode()), "api"))
    if credential is None or "read" not in credential.scopes:
        raise HTTPException(401, "An active API token is required.", headers={"WWW-Authenticate": "Bearer"})
    return credential.account


def audit(db: Session, credential: AgentCredential, action: str, target_id: UUID):
    db.add(AgentWrite(account=credential.account, credential_id=credential.id, actor=credential.name,
                      action=action, target_id=target_id))


@router.get("")
def credentials(viewer=Depends(viewer_session), db: Session = Depends(get_db)) -> list[CredentialView]:
    rows = db.scalars(select(AgentCredential).where(AgentCredential.account == viewer[0])
                      .order_by(AgentCredential.created_at.desc(), AgentCredential.id))
    return [CredentialView.model_validate(row) for row in rows]


@router.post("", status_code=201)
def issue_credential(data: CredentialInput, viewer=Depends(viewer_session),
                     db: Session = Depends(get_db)) -> NewCredential:
    account = viewer[0]
    if data.feed_id:
        feed = db.scalar(select(Subscription.id).join(FeedSource).where(
            Subscription.id == data.feed_id, Subscription.account == account, FeedSource.is_virtual,
        ).with_for_update(of=Subscription, read=True))
        if not feed:
            raise HTTPException(404, "Virtual feed not found.")
    token = ("rs_api_" if data.kind == "api" else "rs_") + token_urlsafe(32)
    row = AgentCredential(account=account, name=data.name, token_hash=token_hash(token.encode()),
                          kind=data.kind, scopes=sorted(data.scopes), feed_id=data.feed_id)
    db.add(row)
    db.flush()
    result = NewCredential(**CredentialView.model_validate(row).model_dump(), token=token)
    db.commit()
    return result


@router.delete("/{credential_id}", status_code=204)
def revoke(credential_id: UUID, viewer=Depends(viewer_session), db: Session = Depends(get_db)):
    revoked = db.scalar(update(AgentCredential).where(
        AgentCredential.id == credential_id, AgentCredential.account == viewer[0],
    ).values(revoked_at=datetime.now(UTC)).returning(AgentCredential.id))
    if revoked is None:
        raise HTTPException(404, "Credential not found.")
    db.commit()
    return Response(status_code=204)
