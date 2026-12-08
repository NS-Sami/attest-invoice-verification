"""Importing this package registers every mapper on ``Base.metadata``.

Alembic's env.py and the test fixtures both rely on that, so the star of models
below is deliberate rather than accidental.
"""

from app.db.base import Base
from app.db.models.audit import Action, AuditLog
from app.db.models.document import Document
from app.db.models.enums import DataType, DocStatus, DocType, Role
from app.db.models.extraction import Extraction
from app.db.models.field import Field
from app.db.models.line_item import LineItem
from app.db.models.organization import Organization
from app.db.models.user import User
from app.db.models.vendor import Vendor

__all__ = [
    "Base",
    "Action",
    "AuditLog",
    "DataType",
    "DocStatus",
    "DocType",
    "Document",
    "Extraction",
    "Field",
    "LineItem",
    "Organization",
    "Role",
    "User",
    "Vendor",
]
