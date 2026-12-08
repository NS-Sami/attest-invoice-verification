"""Declarative base and the portable column types used across all models.

The production database is Postgres. The types below are declared portably and
then *specialised* to Postgres via ``with_variant``, which buys two things:
``JSONB`` and native ``uuid`` in production, and a test-suite that can run
against in-memory SQLite in milliseconds without a container.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON as SAJSON
from sqlalchemy import DateTime, MetaData, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Explicit naming convention so Alembic autogenerate produces stable, diffable
# constraint names instead of database-assigned ones.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

JSONType = SAJSON().with_variant(JSONB(), "postgresql")
UUIDType = Uuid(as_uuid=True)
TZDateTime = DateTime(timezone=True)


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        dict[str, Any]: JSONType,
        list[Any]: JSONType,
        uuid.UUID: UUIDType,
        datetime: TZDateTime,
    }


class UUIDPrimaryKey:
    """Client-side UUID generation: a document's id is known before its row is
    flushed, which lets the storage path be computed in the same unit of work."""

    id: Mapped[uuid.UUID] = mapped_column(UUIDType, primary_key=True, default=uuid.uuid4)


class TimestampCreated:
    created_at: Mapped[datetime] = mapped_column(
        TZDateTime, nullable=False, server_default=func.now(), default=utcnow, index=True
    )
