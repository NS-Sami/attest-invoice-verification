from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TZDateTime, UUIDPrimaryKey, UUIDType
from app.db.models.enums import DataType, pg_enum

if TYPE_CHECKING:
    from app.db.models.document import Document


class Field(Base, UUIDPrimaryKey):
    """One extracted value.

    ``value`` is what the model transcribed, verbatim. ``value_normalized`` is
    the machine-comparable form. ``corrected_value`` is what a person put right —
    it never overwrites ``value``, because the difference between the two is the
    training signal and the audit record.
    """

    __tablename__ = "fields"

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_name: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_normalized: Mapped[str | None] = mapped_column(Text, nullable=True)
    data_type: Mapped[DataType] = mapped_column(
        pg_enum(DataType, "data_type"), nullable=False, default=DataType.string
    )
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False, default=0)

    source_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    bbox: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    grounded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    validation_errors: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)

    corrected_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    corrected_by: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    corrected_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)

    document: Mapped[Document] = relationship(back_populates="fields")

    # Named by the metadata naming convention → uq_fields_document_id.
    __table_args__ = (UniqueConstraint("document_id", "field_name"),)

    @property
    def effective_value(self) -> str | None:
        """What downstream code should read. A human correction always wins."""
        return self.corrected_value if self.corrected_value is not None else self.value

    @property
    def was_corrected(self) -> bool:
        return self.corrected_at is not None

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Field {self.field_name}={self.effective_value!r} c={self.confidence}>"
