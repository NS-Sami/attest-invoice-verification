"""Audit writing.

Everything that mutates a document goes through :func:`record`. The table is
append-only, so this module offers no update or delete path — that omission is
the enforcement mechanism.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import AuditLog, User


def _jsonable(value: Any) -> Any:
    """Audit payloads are stored as JSON, so Decimals and UUIDs — both common in
    before/after snapshots — have to be flattened to strings, not floats.
    Rounding a monetary before-value would corrupt the record it exists to
    preserve."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "value") and type(value).__mro__[1].__name__ == "str":  # str-Enum
        return value.value
    return value


def record(
    db: Session,
    *,
    org_id: uuid.UUID,
    action: str,
    target: str,
    actor: User | None = None,
    document_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit row to the session. The caller commits — the audit entry and
    the change it describes must land in the same transaction or neither does."""
    entry = AuditLog(
        org_id=org_id,
        document_id=document_id,
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else None,
        action=action,
        target=target,
        before=_jsonable(before) if before is not None else None,
        after=_jsonable(after) if after is not None else None,
    )
    db.add(entry)
    return entry
