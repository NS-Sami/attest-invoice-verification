from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, TZDateTime, UUIDPrimaryKey, UUIDType, utcnow


class Vendor(Base, UUIDPrimaryKey):
    """Per-org supplier memory.

    ``layout_hints`` accumulates what reviewers have taught the system about this
    supplier's documents — which fields they habitually have to correct, and what
    the correct values tended to look like. It feeds the confidence score, not
    the prompt: a field this vendor's layout has fooled us on before starts with
    less credit.
    """

    __tablename__ = "vendors"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)

    bank_account_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    layout_hints: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)

    document_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_seen: Mapped[datetime] = mapped_column(TZDateTime, nullable=False, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(TZDateTime, nullable=False, default=utcnow)

    # Named by the metadata naming convention → uq_vendors_org_id.
    __table_args__ = (UniqueConstraint("org_id", "normalized_name"),)

    def correction_count(self, field_name: str) -> int:
        return int(self.layout_hints.get("corrections", {}).get(field_name, 0))

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Vendor {self.name!r} docs={self.document_count}>"
