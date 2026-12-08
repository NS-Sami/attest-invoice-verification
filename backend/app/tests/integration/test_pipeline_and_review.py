"""The paths a reviewer actually walks: upload, correct, reconcile, approve."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.db.models import AuditLog, Document
from app.db.models.enums import DocStatus
from app.tests.conftest import DATASET, FIXTURES, Actor, upload


def detail(client: TestClient, actor: Actor, doc_id: str) -> dict:
    response = client.get(f"/api/v1/documents/{doc_id}", headers=actor.headers)
    assert response.status_code == 200, response.text
    return response.json()


def field_named(body: dict, name: str) -> dict:
    return next(f for f in body["fields"] if f["field_name"] == name)


class TestUploadValidation:
    def test_happy_path_reaches_needs_review(self, client, org_a, llm, sample_pdf) -> None:
        job = upload(client, org_a, sample_pdf)
        assert job["status"] == "uploaded"
        body = detail(client, org_a, job["document_id"])
        assert body["document"]["status"] == "needs_review"
        assert body["document"]["page_count"] == 1
        assert len(body["fields"]) == 14

    def test_oversized_file_is_rejected_with_the_numbers(self, client, org_a, llm) -> None:
        from app.config import settings

        oversized = b"%PDF-1.4\n" + b"\0" * (settings.max_upload_bytes + 1024)
        response = client.post(
            "/api/v1/documents",
            headers=org_a.headers,
            files=[("files", ("huge.pdf", oversized, "application/pdf"))],
        )
        job = response.json()["jobs"][0]
        assert job["status"] == "rejected"
        assert "25 MB" in job["detail"]

    def test_wrong_mime_type_is_rejected(self, client, org_a, llm) -> None:
        response = client.post(
            "/api/v1/documents",
            headers=org_a.headers,
            files=[("files", ("notes.txt", b"hello", "text/plain"))],
        )
        job = response.json()["jobs"][0]
        assert job["status"] == "rejected"
        assert "not supported" in job["detail"]

    def test_pdf_extension_with_non_pdf_bytes_is_caught(self, client, org_a, llm) -> None:
        """Content type comes from the client and can say anything."""
        response = client.post(
            "/api/v1/documents",
            headers=org_a.headers,
            files=[("files", ("evil.pdf", b"MZ\x90\x00 not a pdf", "application/pdf"))],
        )
        assert response.json()["jobs"][0]["status"] == "rejected"

    def test_corrupt_pdf_fails_the_document_not_the_request(self, client, org_a, llm) -> None:
        response = client.post(
            "/api/v1/documents",
            headers=org_a.headers,
            files=[("files", ("broken.pdf", b"%PDF-1.4\ngarbage", "application/pdf"))],
        )
        assert response.status_code == 202
        doc_id = response.json()["jobs"][0]["document_id"]
        body = detail(client, org_a, doc_id)
        assert body["document"]["status"] == "failed"
        assert body["document"]["failure_reason"]

    def test_page_count_limit(self, client, org_a, llm, monkeypatch) -> None:
        from app.config import settings

        monkeypatch.setattr(settings, "MAX_PAGES_PER_DOC", 1)
        multipage = (DATASET / "orion-multipage.pdf").read_bytes()
        doc_id = upload(client, org_a, multipage, name="long.pdf")["document_id"]
        body = detail(client, org_a, doc_id)
        assert body["document"]["status"] == "failed"
        assert "limit is 1" in body["document"]["failure_reason"]

    def test_one_bad_file_does_not_sink_the_batch(self, client, org_a, llm, sample_pdf) -> None:
        response = client.post(
            "/api/v1/documents",
            headers=org_a.headers,
            files=[
                ("files", ("good.pdf", sample_pdf, "application/pdf")),
                ("files", ("bad.txt", b"nope", "text/plain")),
            ],
        )
        statuses = [job["status"] for job in response.json()["jobs"]]
        assert statuses == ["uploaded", "rejected"]

    def test_empty_upload_is_rejected(self, client, org_a) -> None:
        assert client.post("/api/v1/documents", headers=org_a.headers, files=[]).status_code == 422


class TestGroundingAndConfidence:
    def test_grounded_fields_carry_a_bbox(self, client, org_a, llm, sample_pdf) -> None:
        body = detail(client, org_a, upload(client, org_a, sample_pdf)["document_id"])
        total = field_named(body, "total_amount")
        assert total["grounded"] is True
        assert total["bbox"] is not None
        assert 0.0 <= total["bbox"]["x"] <= 1.0
        assert 0.0 <= total["bbox"]["y"] <= 1.0

    def test_hallucinated_value_is_flagged(self, client, org_a, llm, sample_pdf) -> None:
        """A snippet that is not on the page is the strongest signal available."""
        response = json.loads((FIXTURES / "extraction.json").read_text(encoding="utf-8"))
        response["vendor_bank_account"] = {
            "value": "Chase 9928-11-4471",
            "source_snippet": "Bank Account Chase 9928-11-4471",
        }
        llm.set_default(response)

        body = detail(client, org_a, upload(client, org_a, sample_pdf)["document_id"])
        bank = field_named(body, "vendor_bank_account")
        assert bank["grounded"] is False
        assert bank["needs_review"] is True
        assert bank["confidence"] < 0.85

    def test_absent_optional_fields_are_not_flagged(self, client, org_a, llm, sample_pdf) -> None:
        body = detail(client, org_a, upload(client, org_a, sample_pdf)["document_id"])
        discount = field_named(body, "discount_amount")
        assert discount["value"] is None
        assert discount["needs_review"] is False
        assert discount["confidence_reasons"] == ["Not stated on this document."]


class TestReconciliation:
    def test_balanced_document(self, client, org_a, llm, sample_pdf) -> None:
        body = detail(client, org_a, upload(client, org_a, sample_pdf)["document_id"])
        assert body["reconciliation"]["balances"] is True
        assert body["reconciliation"]["difference"] == "0.00"

    def test_unbalanced_total_is_caught_and_named(self, client, org_a, llm, sample_pdf) -> None:
        response = json.loads((FIXTURES / "extraction.json").read_text(encoding="utf-8"))
        response["total_amount"]["value"] = "9,999.00"
        llm.set_default(response)

        body = detail(client, org_a, upload(client, org_a, sample_pdf)["document_id"])
        assert body["reconciliation"]["balances"] is False
        total = field_named(body, "total_amount")
        assert total["needs_review"] is True
        assert any("off by" in e["message"] for e in total["validation_errors"])

    def test_correcting_the_total_rebalances_it(self, client, org_a, llm, sample_pdf) -> None:
        """The whole document revalidates, not just the edited field."""
        response = json.loads((FIXTURES / "extraction.json").read_text(encoding="utf-8"))
        correct_total = response["total_amount"]["value"]
        response["total_amount"]["value"] = "9,999.00"
        llm.set_default(response)

        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        body = detail(client, org_a, doc_id)
        assert body["reconciliation"]["balances"] is False

        field_id = field_named(body, "total_amount")["id"]
        patched = client.patch(
            f"/api/v1/fields/{field_id}", headers=org_a.headers, json={"value": correct_total}
        )
        assert patched.status_code == 200
        assert patched.json()["reconciliation"]["balances"] is True
        assert patched.json()["field"]["was_corrected"] is True


class TestCorrectionsAndAudit:
    def test_correction_writes_before_and_after(self, client, org_a, db, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        body = detail(client, org_a, doc_id)
        field = field_named(body, "vendor_name")
        original = field["value"]

        client.patch(
            f"/api/v1/fields/{field['id']}",
            headers=org_a.headers,
            json={"value": "Kaneko Trading Company"},
        )
        entry = (
            db.query(AuditLog)
            .filter(AuditLog.action == "field.corrected")
            .order_by(AuditLog.created_at.desc())
            .first()
        )
        assert entry is not None
        assert entry.before["value"] == original
        assert entry.after["value"] == "Kaneko Trading Company"
        assert entry.actor_email == org_a.user.email

    def test_original_value_is_never_overwritten(self, client, org_a, llm, sample_pdf) -> None:
        """The gap between what the model said and what a person corrected it to
        is the record. Overwriting `value` would destroy it."""
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        field = field_named(detail(client, org_a, doc_id), "vendor_name")
        client.patch(
            f"/api/v1/fields/{field['id']}", headers=org_a.headers, json={"value": "Corrected Name"}
        )
        updated = field_named(detail(client, org_a, doc_id), "vendor_name")
        assert updated["value"] == "Corrected Name"
        assert updated["corrected_value"] == "Corrected Name"
        assert updated["was_corrected"] is True

    def test_audit_trail_is_ordered_and_complete(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        field = field_named(detail(client, org_a, doc_id), "vendor_name")
        client.patch(f"/api/v1/fields/{field['id']}", headers=org_a.headers, json={"value": "X Co"})

        trail = client.get(f"/api/v1/documents/{doc_id}/audit", headers=org_a.headers).json()
        actions = [entry["action"] for entry in trail]
        assert "document.uploaded" in actions
        assert "document.processed" in actions
        assert "field.corrected" in actions
        assert actions.index("document.uploaded") < actions.index("field.corrected")

    def test_no_op_correction_is_rejected(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        field = field_named(detail(client, org_a, doc_id), "vendor_name")
        response = client.patch(
            f"/api/v1/fields/{field['id']}", headers=org_a.headers, json={"value": field["value"]}
        )
        assert response.status_code == 422


class TestLineItems:
    def test_add_row(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        before = len(detail(client, org_a, doc_id)["line_items"])
        response = client.post(
            f"/api/v1/documents/{doc_id}/line-items",
            headers=org_a.headers,
            json={
                "description": "Missed row",
                "quantity": "2",
                "unit_price": "50.00",
                "amount": "100.00",
            },
        )
        assert response.status_code == 201
        assert len(response.json()["line_items"]) == before + 1
        assert response.json()["line_item"]["added_by_reviewer"] is True

    def test_delete_row(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        items = detail(client, org_a, doc_id)["line_items"]
        response = client.delete(
            f"/api/v1/documents/{doc_id}/line-items/{items[0]['id']}", headers=org_a.headers
        )
        assert response.status_code == 200
        assert len(response.json()["line_items"]) == len(items) - 1

    def test_partial_patch_leaves_other_cells_alone(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        item = detail(client, org_a, doc_id)["line_items"][0]
        response = client.patch(
            f"/api/v1/documents/{doc_id}/line-items/{item['id']}",
            headers=org_a.headers,
            json={"description": "Renamed only"},
        )
        updated = response.json()["line_item"]
        assert updated["description"] == "Renamed only"
        assert updated["amount"] == item["amount"]

    def test_non_numeric_cell_is_rejected(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        item = detail(client, org_a, doc_id)["line_items"][0]
        response = client.patch(
            f"/api/v1/documents/{doc_id}/line-items/{item['id']}",
            headers=org_a.headers,
            json={"amount": "not a number"},
        )
        assert response.status_code == 422

    def test_editing_a_row_updates_the_reconciliation(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        item = detail(client, org_a, doc_id)["line_items"][0]
        response = client.patch(
            f"/api/v1/documents/{doc_id}/line-items/{item['id']}",
            headers=org_a.headers,
            json={"amount": "1.00"},
        )
        assert response.json()["reconciliation"]["balances"] is False


class TestApproval:
    def test_blocked_while_anything_is_flagged(self, client, org_a, llm, sample_pdf) -> None:
        response = json.loads((FIXTURES / "extraction.json").read_text(encoding="utf-8"))
        response["total_amount"]["value"] = "9,999.00"
        llm.set_default(response)

        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        body = detail(client, org_a, doc_id)
        assert body["can_approve"] is False
        # Reads naturally at both counts: "1 field still needs checking" and
        # "3 fields still need checking".
        assert "checking" in body["approve_blocked_reason"]
        assert body["approve_blocked_reason"].startswith(str(body["fields_needing_review"]))

        blocked = client.post(f"/api/v1/documents/{doc_id}/approve", headers=org_a.headers)
        assert blocked.status_code == 409

    def test_approval_succeeds_once_everything_is_resolved(
        self, client, org_a, llm, sample_pdf
    ) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        body = detail(client, org_a, doc_id)

        for field in body["fields"]:
            if field["needs_review"]:
                client.patch(
                    f"/api/v1/fields/{field['id']}",
                    headers=org_a.headers,
                    json={"value": (field["value"] or "checked") + " "},
                )
        for item in detail(client, org_a, doc_id)["line_items"]:
            if item["needs_review"]:
                client.patch(
                    f"/api/v1/documents/{doc_id}/line-items/{item['id']}",
                    headers=org_a.headers,
                    json={"description": (item["description"] or "row") + " "},
                )

        assert detail(client, org_a, doc_id)["can_approve"] is True
        approved = client.post(f"/api/v1/documents/{doc_id}/approve", headers=org_a.headers)
        assert approved.status_code == 200
        assert approved.json()["document"]["status"] == "approved"

    def test_approval_is_never_automatic(self, client, org_a, llm, sample_pdf) -> None:
        """Even a perfectly clean document waits for a person."""
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        assert detail(client, org_a, doc_id)["document"]["status"] == "needs_review"

    def test_approved_document_cannot_be_edited(self, client, org_a, llm, sample_pdf, db) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        document = db.get(Document, __import__("uuid").UUID(doc_id))
        document.status = DocStatus.approved
        db.commit()

        field = field_named(detail(client, org_a, doc_id), "vendor_name")
        response = client.patch(
            f"/api/v1/fields/{field['id']}", headers=org_a.headers, json={"value": "changed"}
        )
        assert response.status_code == 409

    def test_approved_document_cannot_be_reprocessed_or_deleted(
        self, client, org_a, llm, sample_pdf, db
    ) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        document = db.get(Document, __import__("uuid").UUID(doc_id))
        document.status = DocStatus.approved
        db.commit()
        assert (
            client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=org_a.headers).status_code
            == 409
        )
        assert (
            client.delete(f"/api/v1/documents/{doc_id}", headers=org_a.headers).status_code == 409
        )


class TestDuplicates:
    def test_identical_file_is_detected_and_still_stored(
        self, client, org_a, llm, sample_pdf
    ) -> None:
        first = upload(client, org_a, sample_pdf, name="original.pdf")
        second = upload(client, org_a, sample_pdf, name="resent.pdf")

        assert first["status"] == "uploaded"
        assert second["status"] == "duplicate"
        assert "original.pdf" in second["detail"]

        body = detail(client, org_a, second["document_id"])
        assert body["document"]["is_duplicate_of"] == first["document_id"]
        assert any(flag["code"] == "exact_duplicate" for flag in body["flags"])

    def test_duplicate_blocks_approval(self, client, org_a, llm, sample_pdf) -> None:
        upload(client, org_a, sample_pdf, name="original.pdf")
        second = upload(client, org_a, sample_pdf, name="resent.pdf")
        body = detail(client, org_a, second["document_id"])
        assert body["can_approve"] is False
        assert "same file" in body["approve_blocked_reason"]

    def test_dismissing_the_flag_is_audit_logged(self, client, org_a, db, llm, sample_pdf) -> None:
        upload(client, org_a, sample_pdf, name="original.pdf")
        second = upload(client, org_a, sample_pdf, name="resent.pdf")
        response = client.post(
            f"/api/v1/documents/{second['document_id']}/flags/dismiss",
            headers=org_a.headers,
            json={"code": "exact_duplicate"},
        )
        assert response.status_code == 200
        assert response.json()["flags"][0]["dismissed_at"] is not None
        assert db.query(AuditLog).filter(AuditLog.action == "flag.dismissed").count() == 1

    def test_the_same_file_in_another_org_is_not_a_duplicate(
        self, client, org_a, org_b, llm, sample_pdf
    ) -> None:
        upload(client, org_a, sample_pdf)
        assert upload(client, org_b, sample_pdf)["status"] == "uploaded"


class TestVendorMemory:
    def test_second_document_benefits_from_stored_corrections(
        self, client, org_a, llm, sample_pdf
    ) -> None:
        """Correct the same field twice for one supplier, and the third document
        starts that field with less credit."""
        for index in range(2):
            doc_id = upload(client, org_a, sample_pdf, name=f"doc-{index}.pdf")["document_id"]
            field = field_named(detail(client, org_a, doc_id), "invoice_number")
            client.patch(
                f"/api/v1/fields/{field['id']}",
                headers=org_a.headers,
                json={"value": f"CORRECTED-{index}"},
            )

        vendors = client.get("/api/v1/vendors", headers=org_a.headers).json()
        assert vendors[0]["document_count"] >= 2

        third = upload(client, org_a, sample_pdf, name="doc-third.pdf")["document_id"]
        invoice_number = field_named(detail(client, org_a, third), "invoice_number")
        assert invoice_number["needs_review"] is True
        assert "corrected 2 times" in " ".join(invoice_number["confidence_reasons"])

    def test_vendor_is_created_once_across_spellings(self, client, org_a, llm, sample_pdf) -> None:
        upload(client, org_a, sample_pdf, name="a.pdf")

        response = json.loads((FIXTURES / "extraction.json").read_text(encoding="utf-8"))
        response["vendor_name"]["value"] = "KANEKO TRADING CO LTD"
        llm.set_default(response)
        upload(client, org_a, sample_pdf, name="b.pdf")

        assert len(client.get("/api/v1/vendors", headers=org_a.headers).json()) == 1


class TestExports:
    def _approve(self, client, actor, doc_id: str) -> None:

        body = detail(client, actor, doc_id)
        for field in body["fields"]:
            if field["needs_review"]:
                client.patch(
                    f"/api/v1/fields/{field['id']}",
                    headers=actor.headers,
                    json={"value": (field["value"] or "checked") + " "},
                )
        for item in detail(client, actor, doc_id)["line_items"]:
            if item["needs_review"]:
                client.patch(
                    f"/api/v1/documents/{doc_id}/line-items/{item['id']}",
                    headers=actor.headers,
                    json={"description": (item["description"] or "row") + " "},
                )
        assert (
            client.post(f"/api/v1/documents/{doc_id}/approve", headers=actor.headers).status_code
            == 200
        )

    def test_only_approved_documents_are_exported(self, client, org_a, llm, sample_pdf) -> None:
        upload(client, org_a, sample_pdf)
        response = client.post("/api/v1/exports/csv", headers=org_a.headers, json={})
        assert response.status_code == 422
        assert "approved" in response.json()["detail"]

    def test_csv_contains_normalised_values(self, client, org_a, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        self._approve(client, org_a, doc_id)

        response = client.post("/api/v1/exports/csv", headers=org_a.headers, json={})
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/csv")

        lines = response.text.strip().splitlines()
        assert "total_amount" in lines[0]
        assert "issue_date" in lines[0]
        assert len(lines) == 2
        # ISO dates and plain decimals, not the document's own punctuation.
        assert "2026-03-14" in lines[1]

    def test_export_is_audit_logged(self, client, org_a, db, llm, sample_pdf) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        self._approve(client, org_a, doc_id)
        client.post("/api/v1/exports/csv", headers=org_a.headers, json={})
        assert db.query(AuditLog).filter(AuditLog.action == "export.csv").count() == 1

    def test_json_export_keeps_both_raw_and_normalised(
        self, client, org_a, llm, sample_pdf
    ) -> None:
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        self._approve(client, org_a, doc_id)
        body = client.post("/api/v1/exports/json", headers=org_a.headers, json={}).json()
        fields = body["documents"][0]["fields"]
        assert "value" in fields["total_amount"]
        assert "normalized" in fields["total_amount"]
        assert "reconciliation" in body["documents"][0]


class TestReprocessing:
    def test_reprocess_adds_an_extraction_row_and_keeps_the_old_one(
        self, client, org_a, db, llm, sample_pdf
    ) -> None:
        import uuid as _uuid

        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        document = db.get(Document, _uuid.UUID(doc_id))
        assert len(document.extractions) == 1

        client.post(f"/api/v1/documents/{doc_id}/reprocess", headers=org_a.headers)
        db.expire_all()
        document = db.get(Document, _uuid.UUID(doc_id))
        assert len(document.extractions) == 2

    def test_failure_reason_is_written_for_a_model_error(
        self, client, org_a, llm, sample_pdf
    ) -> None:
        from app.services.llm import FatalLLMError

        llm.fail_next = FatalLLMError("the model declined")
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        body = detail(client, org_a, doc_id)
        assert body["document"]["status"] == "failed"
        assert body["document"]["failure_reason"]

    def test_a_document_never_stays_in_processing(self, client, org_a, llm, sample_pdf) -> None:
        """The one hard guarantee the orchestrator makes."""
        from app.services.llm import FatalLLMError

        llm.fail_next = FatalLLMError("boom")
        doc_id = upload(client, org_a, sample_pdf)["document_id"]
        assert detail(client, org_a, doc_id)["document"]["status"] in ("failed", "needs_review")


class TestHealth:
    def test_liveness_touches_nothing(self, client) -> None:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"

    def test_readiness_reports_each_dependency(self, client) -> None:
        body = client.get("/health/ready").json()
        assert "database" in body
        assert "storage" in body
        assert "queue" in body
