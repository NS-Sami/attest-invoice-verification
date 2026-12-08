from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampCreated, UUIDPrimaryKey, UUIDType
from app.db.models.enums import Role, pg_enum

if TYPE_CHECKING:
    from app.db.models.organization import Organization


class User(Base, UUIDPrimaryKey, TimestampCreated):
    __tablename__ = "users"

    org_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(pg_enum(Role, "role"), nullable=False, default=Role.reviewer)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    organization: Mapped[Organization] = relationship(back_populates="users")

    @property
    def can_write(self) -> bool:
        return self.role in (Role.admin, Role.reviewer)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<User {self.email!r} {self.role.value}>"
