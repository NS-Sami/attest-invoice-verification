"""Per-supplier memory.

Every correction a reviewer makes is evidence about a supplier's document
layout. When the same field is corrected twice for the same vendor, the system
stops trusting that field for that vendor — not by changing the prompt, but by
starting it with less confidence, so it lands in front of a person instead of
quietly entering the ledger.

Deliberately not fed back into the prompt: a hint like "this vendor's total is
usually bottom-right" invites the model to look there and report what it hoped
to find. Spending the signal on confidence keeps the model's job honest —
transcribe what is there — and puts the accumulated knowledge where it can only
ever cause more human review, never less.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models import Vendor
from app.pipeline.normalize import normalize_vendor_name

log = get_logger(__name__)

# Two corrections is the threshold: one is an accident, two is a pattern.
CORRECTION_THRESHOLD = 2
MAX_REMEMBERED_CORRECTIONS = 50


def bank_fingerprint(account: str | None) -> str | None:
    """A hash, not the account number.

    The system needs to notice that a supplier's bank details changed. It does
    not need to store the details to do that, and storing them would make this
    table worth stealing.
    """
    if not account:
        return None
    digits = re.sub(r"[^A-Za-z0-9]", "", str(account)).upper()
    if len(digits) < 4:
        return None
    return hashlib.sha256(digits.encode("utf-8")).hexdigest()


def find_vendor(db: Session, org_id: uuid.UUID, name: str | None) -> Vendor | None:
    normalized = normalize_vendor_name(name)
    if not normalized:
        return None
    return db.execute(
        select(Vendor).where(Vendor.org_id == org_id, Vendor.normalized_name == normalized)
    ).scalar_one_or_none()


def upsert_vendor(
    db: Session,
    *,
    org_id: uuid.UUID,
    name: str | None,
    address: str | None = None,
    bank_account: str | None = None,
    count_document: bool = True,
) -> tuple[Vendor | None, bool]:
    """Returns the vendor and whether its bank details changed.

    The bank-change signal is returned rather than raised so the caller decides
    what it means — on a first sighting there is nothing to compare against.
    """
    normalized = normalize_vendor_name(name)
    if not normalized:
        return None, False

    now = datetime.now(UTC)
    fingerprint = bank_fingerprint(bank_account)
    vendor = find_vendor(db, org_id, name)

    if vendor is None:
        vendor = Vendor(
            org_id=org_id,
            name=(name or "").strip()[:500],
            normalized_name=normalized,
            address=address,
            bank_account_fingerprint=fingerprint,
            layout_hints={"corrections": {}, "totals": []},
            document_count=1 if count_document else 0,
            first_seen=now,
            last_seen=now,
        )
        db.add(vendor)
        db.flush()
        return vendor, False

    bank_changed = bool(
        fingerprint
        and vendor.bank_account_fingerprint
        and fingerprint != vendor.bank_account_fingerprint
    )

    vendor.last_seen = now
    if count_document:
        vendor.document_count += 1
    if address and not vendor.address:
        vendor.address = address
    if fingerprint and not vendor.bank_account_fingerprint:
        vendor.bank_account_fingerprint = fingerprint
    db.flush()
    return vendor, bank_changed


def record_correction(db: Session, vendor: Vendor | None, field_name: str) -> int:
    """Count one correction against a vendor's field. Returns the new count."""
    if vendor is None:
        return 0

    # Reassign rather than mutate: SQLAlchemy does not track in-place changes to
    # a JSON column, and a silently-unsaved correction defeats the whole point.
    hints: dict[str, Any] = dict(vendor.layout_hints or {})
    corrections: dict[str, int] = dict(hints.get("corrections") or {})
    corrections[field_name] = int(corrections.get(field_name, 0)) + 1

    if len(corrections) > MAX_REMEMBERED_CORRECTIONS:
        corrections = dict(
            sorted(corrections.items(), key=lambda kv: kv[1], reverse=True)[
                :MAX_REMEMBERED_CORRECTIONS
            ]
        )

    hints["corrections"] = corrections
    vendor.layout_hints = hints
    db.flush()

    count = corrections[field_name]
    if count == CORRECTION_THRESHOLD:
        log.info(
            "vendor_hint_learned",
            vendor_id=str(vendor.id),
            field=field_name,
            corrections=count,
        )
    return count


def correction_count(vendor: Vendor | None, field_name: str) -> int:
    if vendor is None:
        return 0
    return int((vendor.layout_hints or {}).get("corrections", {}).get(field_name, 0))


def record_total(db: Session, vendor: Vendor | None, total: Any) -> None:
    """Keep a rolling window of approved totals, for the amount-anomaly check."""
    if vendor is None or total is None:
        return
    hints: dict[str, Any] = dict(vendor.layout_hints or {})
    totals = list(hints.get("totals") or [])
    totals.append(str(total))
    hints["totals"] = totals[-100:]
    vendor.layout_hints = hints
    db.flush()


def historical_totals(vendor: Vendor | None) -> list[str]:
    if vendor is None:
        return []
    return list((vendor.layout_hints or {}).get("totals") or [])
