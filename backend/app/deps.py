"""FastAPI dependencies, and the org-scoping primitive everything reads through.

The central security property of this application is that a user cannot reach
another organisation's rows. That is enforced here — at the query layer — not in
route handlers and certainly not in the UI. Route code obtains a
:class:`Scope` and calls ``scope.query(Model)``; there is no supported path to a
bare unscoped ``select()`` for an org-owned table.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated, Any, TypeVar

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.errors import AuthError, ForbiddenError, NotFoundError
from app.core.security import decode_token
from app.db.models import Document, Organization, User
from app.db.models.enums import Role
from app.db.session import get_db

# auto_error=False so a missing header raises our RFC7807 401 rather than
# Starlette's bare {"detail": ...}.
bearer_scheme = HTTPBearer(auto_error=False)

T = TypeVar("T")

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User:
    if credentials is None or not credentials.credentials:
        raise AuthError("Sign in to continue.")

    payload = decode_token(credentials.credentials, expected_type="access")
    try:
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, KeyError) as exc:
        raise AuthError("That sign-in token is not valid.") from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthError("That account is no longer active.")

    # The token carries an org claim; if it disagrees with the row, the token was
    # minted against a state that no longer holds.
    if str(user.org_id) != str(payload.get("org")):
        raise AuthError("Sign in again to continue.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@dataclass(frozen=True)
class Scope:
    """A user's authority, and the only sanctioned way to build a query for an
    org-owned table."""

    user: User
    db: Session

    @property
    def org_id(self) -> uuid.UUID:
        return self.user.org_id

    @property
    def role(self) -> Role:
        return self.user.role

    def query(self, model: type[T]) -> Select[tuple[T]]:
        """``select(model)`` pre-filtered to this user's organisation.

        Raises if the model has no ``org_id`` — that is a programming error, and
        failing loudly here is the point.
        """
        org_col = getattr(model, "org_id", None)
        if org_col is None:
            raise TypeError(
                f"{model.__name__} has no org_id; it cannot be queried through a Scope. "
                "Reach it through its owning document instead."
            )
        return select(model).where(org_col == self.org_id)

    def get_or_404(self, model: type[T], obj_id: uuid.UUID | str, *, what: str = "record") -> T:
        """404 — never 403 — for another org's row. A distinguishable response
        would leak the existence of records the caller must not know about."""
        try:
            parsed = obj_id if isinstance(obj_id, uuid.UUID) else uuid.UUID(str(obj_id))
        except (ValueError, AttributeError, TypeError) as exc:
            raise NotFoundError(f"That {what} does not exist.") from exc

        stmt = self.query(model).where(model.id == parsed)  # type: ignore[attr-defined]
        obj = self.db.execute(stmt).scalar_one_or_none()
        if obj is None:
            raise NotFoundError(f"That {what} does not exist.")
        return obj

    def get_document(self, doc_id: uuid.UUID | str, *, include_deleted: bool = False) -> Document:
        doc = self.get_or_404(Document, doc_id, what="document")
        if doc.deleted_at is not None and not include_deleted:
            raise NotFoundError("That document does not exist.")
        return doc

    def require_write(self) -> None:
        if not self.user.can_write:
            raise ForbiddenError("Viewers can read and export, but not change documents.")

    def require_admin(self) -> None:
        if self.role is not Role.admin:
            raise ForbiddenError("Only an administrator can do that.")

    def organization(self) -> Organization:
        org = self.db.get(Organization, self.org_id)
        if org is None:  # pragma: no cover — FK guarantees this
            raise NotFoundError("That organisation does not exist.")
        return org


def get_scope(user: CurrentUser, db: DbSession) -> Scope:
    return Scope(user=user, db=db)


CurrentScope = Annotated[Scope, Depends(get_scope)]


def get_writer_scope(scope: CurrentScope) -> Scope:
    scope.require_write()
    return scope


WriterScope = Annotated[Scope, Depends(get_writer_scope)]


def get_admin_scope(scope: CurrentScope) -> Scope:
    scope.require_admin()
    return scope


AdminScope = Annotated[Scope, Depends(get_admin_scope)]


def client_context(request: Request) -> dict[str, Any]:
    return {
        "ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
    }


def db_transaction(db: DbSession) -> Iterator[Session]:  # pragma: no cover — convenience
    yield db
    db.commit()
