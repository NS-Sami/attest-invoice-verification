from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TZDateTime, UUIDPrimaryKey, UUIDType

if TYPE_CHECKING:
    from app.db.models.document import Document


class LineItem(Base, UUIDPrimaryKey):
    __tablename__ = "line_items"

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    row_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)

    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False, default=0)
    source_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    bbox: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    grounded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    validation_errors: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)

    # True when a reviewer typed this row in themselves, rather than the model
    # extracting it. Distinguishing the two matters for the eval harness.
    added_by_reviewer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    corrected_by: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    corrected_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)

    document: Mapped[Document] = relationship(back_populates="line_items")

    @property
    def was_corrected(self) -> bool:
        return self.corrected_at is not None
