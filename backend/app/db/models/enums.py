from __future__ import annotations

import enum

from sqlalchemy import Enum as SAEnum


class Role(str, enum.Enum):
    admin = "admin"
    reviewer = "reviewer"
    viewer = "viewer"


class DocType(str, enum.Enum):
    invoice = "invoice"
    receipt = "receipt"
    purchase_order = "purchase_order"
    unknown = "unknown"


class DocStatus(str, enum.Enum):
    uploaded = "uploaded"
    processing = "processing"
    needs_review = "needs_review"
    approved = "approved"
    failed = "failed"


class DataType(str, enum.Enum):
    string = "string"
    number = "number"
    date = "date"
    currency = "currency"


def pg_enum(enum_cls: type[enum.Enum], name: str) -> SAEnum:
    """Store the *value*, not the Python member name, so the column reads the
    same as the API contract."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=True,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )
