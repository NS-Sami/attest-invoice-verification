from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TimestampCreated, UUIDPrimaryKey, UUIDType

if TYPE_CHECKING:
    from app.db.models.document import Document


class Extraction(Base, UUIDPrimaryKey, TimestampCreated):
    """One row per model call. Never updated — reprocessing inserts a new row, so
    the raw response that produced any given set of fields stays recoverable."""

    __tablename__ = "extractions"

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    schema_version: Mapped[str] = mapped_column(String(50), nullable=False)
    raw_response: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    token_usage: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    processing_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    document: Mapped[Document] = relationship(back_populates="extractions")
