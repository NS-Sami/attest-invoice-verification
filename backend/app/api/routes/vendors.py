from __future__ import annotations

import uuid

from fastapi import APIRouter, Query
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api import serializers
from app.db.models import Document, Vendor
from app.deps import CurrentScope, DbSession
from app.schemas.common import Page
from app.schemas.document import DocumentSummary, VendorOut

router = APIRouter(prefix="/vendors", tags=["vendors"])


@router.get("", response_model=list[VendorOut])
def list_vendors(scope: CurrentScope, db: DbSession) -> list[VendorOut]:
    rows = (
        db.execute(scope.query(Vendor).order_by(Vendor.document_count.desc(), Vendor.name))
        .scalars()
        .all()
    )
    return [VendorOut.model_validate(row) for row in rows]


@router.get("/{vendor_id}", response_model=VendorOut)
def get_vendor(vendor_id: uuid.UUID, scope: CurrentScope) -> VendorOut:
    return VendorOut.model_validate(scope.get_or_404(Vendor, vendor_id, what="supplier"))


@router.get("/{vendor_id}/documents", response_model=Page[DocumentSummary])
def list_vendor_documents(
    vendor_id: uuid.UUID,
    scope: CurrentScope,
    db: DbSession,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> Page[DocumentSummary]:
    vendor = scope.get_or_404(Vendor, vendor_id, what="supplier")
    stmt = (
        scope.query(Document)
        .where(Document.vendor_id == vendor.id, Document.deleted_at.is_(None))
        .options(selectinload(Document.fields), selectinload(Document.vendor))
        .order_by(Document.created_at.desc())
    )
    total = (
        db.execute(
            select(Document.id).where(
                Document.org_id == scope.org_id,
                Document.vendor_id == vendor.id,
                Document.deleted_at.is_(None),
            )
        )
        .scalars()
        .all()
    )

    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).unique().scalars().all()
    return Page[DocumentSummary](
        items=[serializers.serialize_summary(d) for d in rows],
        total=len(total),
        page=page,
        page_size=page_size,
    )
