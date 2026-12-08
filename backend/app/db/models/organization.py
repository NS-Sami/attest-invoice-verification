from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampCreated, UUIDPrimaryKey

if TYPE_CHECKING:
    from app.db.models.user import User


class Organization(Base, UUIDPrimaryKey, TimestampCreated):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(200), nullable=False)

    users: Mapped[list[User]] = relationship(back_populates="organization")

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Organization {self.name!r}>"
