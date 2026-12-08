from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, TimestampCreated, UUIDPrimaryKey, UUIDType


class AuditLog(Base, UUIDPrimaryKey, TimestampCreated):
    """Append-only. Nothing in the codebase updates or deletes a row here, and
    an integration test asserts that after a full correction/approval cycle the
    only statements issued against this table were inserts."""

    __tablename__ = "audit_log"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("documents.id", ondelete="CASCADE"), nullable=True, index=True
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Denormalised so the timeline still names the actor after a user is removed.
    actor_email: Mapped[str | None] = mapped_column(String(320), nullable=True)

    action: Mapped[str] = mapped_column(String(100), nullable=False)
    target: Mapped[str] = mapped_column(String(200), nullable=False)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)

    __table_args__ = (Index("ix_audit_org_created", "org_id", "created_at"),)


class Action:
    """Stable action strings. The document-detail timeline renders these, so they
    are treated as part of the API surface."""

    DOCUMENT_UPLOADED = "document.uploaded"
    DOCUMENT_PROCESSED = "document.processed"
    DOCUMENT_FAILED = "document.failed"
    DOCUMENT_REPROCESSED = "document.reprocessed"
    DOCUMENT_APPROVED = "document.approved"
    DOCUMENT_DELETED = "document.deleted"
    FIELD_CORRECTED = "field.corrected"
    LINE_ITEM_CORRECTED = "line_item.corrected"
    LINE_ITEM_ADDED = "line_item.added"
    LINE_ITEM_DELETED = "line_item.deleted"
    FLAG_DISMISSED = "flag.dismissed"
    EXPORT_CSV = "export.csv"
    EXPORT_JSON = "export.json"
    USER_REGISTERED = "user.registered"
