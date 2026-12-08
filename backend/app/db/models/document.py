from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TimestampCreated, TZDateTime, UUIDPrimaryKey, UUIDType
from app.db.models.enums import DocStatus, DocType, pg_enum

if TYPE_CHECKING:
    from app.db.models.extraction import Extraction
    from app.db.models.field import Field
    from app.db.models.line_item import LineItem
    from app.db.models.vendor import Vendor


class Document(Base, UUIDPrimaryKey, TimestampCreated):
    __tablename__ = "documents"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    doc_type: Mapped[DocType] = mapped_column(
        pg_enum(DocType, "doc_type"), nullable=False, default=DocType.unknown
    )
    status: Mapped[DocStatus] = mapped_column(
        pg_enum(DocStatus, "doc_status"), nullable=False, default=DocStatus.uploaded
    )
    failure_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    vendor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("vendors.id", ondelete="SET NULL"), nullable=True
    )
    is_duplicate_of: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )

    # Document-level findings (duplicate, bank-detail change, anomalous amount).
    # Stored as a list of {code, severity, message, dismissed_by, dismissed_at}.
    flags: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)

    processing_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Per-stage timings, surfaced by the eval harness.
    stage_timings: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)

    processed_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)

    fields: Mapped[list[Field]] = relationship(
        back_populates="document", cascade="all, delete-orphan", lazy="selectin"
    )
    line_items: Mapped[list[LineItem]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="LineItem.row_index",
    )
    extractions: Mapped[list[Extraction]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    vendor: Mapped[Vendor | None] = relationship(lazy="joined")

    __table_args__ = (
        Index("ix_documents_org_status", "org_id", "status"),
        Index("ix_documents_org_created", "org_id", "created_at"),
        Index("ix_documents_org_hash", "org_id", "file_hash"),
        Index("ix_documents_vendor", "vendor_id"),
    )

    @property
    def is_terminal(self) -> bool:
        return self.status in (DocStatus.needs_review, DocStatus.approved, DocStatus.failed)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Document {self.original_filename!r} {self.status.value}>"
