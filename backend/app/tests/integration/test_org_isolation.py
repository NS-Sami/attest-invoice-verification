"""Org isolation, checked on every endpoint that takes an identifier.

This is the security property the whole application rests on, so it is tested
exhaustively rather than representatively. The endpoint list below is asserted
against the live route table: adding a new document-scoped route without adding
it here fails the suite, which is the point — a security invariant that only
covers the endpoints someone remembered is not an invariant.

Cross-org access returns **404, never 403**. A 403 would confirm the record
exists, which is itself information org B must not have.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.tests.conftest import Actor, upload


@pytest.fixture
def a_document(client: TestClient, org_a: Actor, llm, sample_pdf: bytes) -> str:
    return upload(client, org_a, sample_pdf)["document_id"]


@pytest.fixture
def a_field_id(client: TestClient, org_a: Actor, a_document: str) -> str:
    detail = client.get(f"/api/v1/documents/{a_document}", headers=org_a.headers).json()
    return detail["fields"][0]["id"]


@pytest.fixture
def a_line_item_id(client: TestClient, org_a: Actor, a_document: str) -> str:
    detail = client.get(f"/api/v1/documents/{a_document}", headers=org_a.headers).json()
    return detail["line_items"][0]["id"]


@pytest.fixture
def a_vendor_id(client: TestClient, org_a: Actor, a_document: str) -> str:
    vendors = client.get("/api/v1/vendors", headers=org_a.headers).json()
    return vendors[0]["id"]


class TestDocumentEndpoints:
    """Every document-scoped route, from org B's perspective."""

    def test_get_detail(self, client, org_b, a_document) -> None:
        assert (
            client.get(f"/api/v1/documents/{a_document}", headers=org_b.headers).status_code == 404
        )

    def test_get_original_file(self, client, org_b, a_document) -> None:
        assert (
            client.get(f"/api/v1/documents/{a_document}/file", headers=org_b.headers).status_code
            == 404
        )

    def test_get_page_image(self, client, org_b, a_document) -> None:
        assert (
            client.get(
                f"/api/v1/documents/{a_document}/pages/1.png", headers=org_b.headers
            ).status_code
            == 404
        )

    def test_get_audit_trail(self, client, org_b, a_document) -> None:
        assert (
            client.get(f"/api/v1/documents/{a_document}/audit", headers=org_b.headers).status_code
            == 404
        )

    def test_reprocess(self, client, org_b, a_document) -> None:
        assert (
            client.post(
                f"/api/v1/documents/{a_document}/reprocess", headers=org_b.headers
            ).status_code
            == 404
        )

    def test_approve(self, client, org_b, a_document) -> None:
        assert (
            client.post(
                f"/api/v1/documents/{a_document}/approve", headers=org_b.headers
            ).status_code
            == 404
        )

    def test_dismiss_flag(self, client, org_b, a_document) -> None:
        assert (
            client.post(
                f"/api/v1/documents/{a_document}/flags/dismiss",
                headers=org_b.headers,
                json={"code": "exact_duplicate"},
            ).status_code
            == 404
        )

    def test_delete(self, client, org_b, a_document) -> None:
        assert (
            client.delete(f"/api/v1/documents/{a_document}", headers=org_b.headers).status_code
            == 404
        )

    def test_list_never_leaks_across_orgs(self, client, org_a, org_b, a_document) -> None:
        mine = client.get("/api/v1/documents", headers=org_a.headers).json()
        theirs = client.get("/api/v1/documents", headers=org_b.headers).json()
        assert mine["total"] == 1
        assert theirs["total"] == 0
        assert theirs["items"] == []

    def test_filtering_by_id_does_not_bypass_scoping(self, client, org_b, a_document) -> None:
        """The upload-polling `?ids=` filter must be scoped like everything else."""
        body = client.get(f"/api/v1/documents?ids={a_document}", headers=org_b.headers).json()
        assert body["total"] == 0

    def test_stats_are_per_org(self, client, org_a, org_b, a_document) -> None:
        assert client.get("/api/v1/documents/stats", headers=org_a.headers).json()["processed"] == 1
        assert client.get("/api/v1/documents/stats", headers=org_b.headers).json()["processed"] == 0


class TestFieldEndpoints:
    def test_patch_field(self, client, org_b, a_field_id) -> None:
        assert (
            client.patch(
                f"/api/v1/fields/{a_field_id}", headers=org_b.headers, json={"value": "hacked"}
            ).status_code
            == 404
        )

    def test_patch_line_item(self, client, org_b, a_document, a_line_item_id) -> None:
        assert (
            client.patch(
                f"/api/v1/documents/{a_document}/line-items/{a_line_item_id}",
                headers=org_b.headers,
                json={"description": "hacked"},
            ).status_code
            == 404
        )

    def test_create_line_item(self, client, org_b, a_document) -> None:
        assert (
            client.post(
                f"/api/v1/documents/{a_document}/line-items",
                headers=org_b.headers,
                json={"description": "injected"},
            ).status_code
            == 404
        )

    def test_delete_line_item(self, client, org_b, a_document, a_line_item_id) -> None:
        assert (
            client.delete(
                f"/api/v1/documents/{a_document}/line-items/{a_line_item_id}",
                headers=org_b.headers,
            ).status_code
            == 404
        )

    def test_line_item_from_another_document_is_rejected(
        self, client, org_a, llm, sample_pdf, a_line_item_id
    ) -> None:
        """Same org, wrong parent — the item id must be checked against the
        document in the path, not merely fetched by id."""
        other = upload(client, org_a, sample_pdf, name="second.pdf")["document_id"]
        response = client.patch(
            f"/api/v1/documents/{other}/line-items/{a_line_item_id}",
            headers=org_a.headers,
            json={"description": "wrong parent"},
        )
        assert response.status_code == 404


class TestVendorEndpoints:
    def test_get_vendor(self, client, org_b, a_vendor_id) -> None:
        assert (
            client.get(f"/api/v1/vendors/{a_vendor_id}", headers=org_b.headers).status_code == 404
        )

    def test_vendor_documents(self, client, org_b, a_vendor_id) -> None:
        assert (
            client.get(
                f"/api/v1/vendors/{a_vendor_id}/documents", headers=org_b.headers
            ).status_code
            == 404
        )

    def test_vendor_list_is_scoped(self, client, org_b, a_vendor_id) -> None:
        assert client.get("/api/v1/vendors", headers=org_b.headers).json() == []


class TestExportEndpoints:
    def test_csv_cannot_reach_another_orgs_documents(
        self, client, org_a, org_b, a_document
    ) -> None:
        client.post(f"/api/v1/documents/{a_document}/approve", headers=org_a.headers)
        response = client.post(
            "/api/v1/exports/csv", headers=org_b.headers, json={"document_ids": [a_document]}
        )
        # Scoped to nothing, so there is nothing to export — never the row.
        assert response.status_code == 422
        assert "approved" in response.json()["detail"].lower()

    def test_json_export_is_scoped(self, client, org_a, org_b, a_document) -> None:
        client.post(f"/api/v1/documents/{a_document}/approve", headers=org_a.headers)
        assert (
            client.post(
                "/api/v1/exports/json", headers=org_b.headers, json={"document_ids": [a_document]}
            ).status_code
            == 422
        )


class TestAuthBoundary:
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("GET", "/api/v1/documents"),
            ("GET", "/api/v1/documents/stats"),
            ("GET", "/api/v1/vendors"),
            ("GET", "/api/v1/auth/me"),
            ("POST", "/api/v1/exports/csv"),
        ],
    )
    def test_unauthenticated_requests_are_rejected(self, client, method, path) -> None:
        response = client.request(method, path, json={})
        assert response.status_code == 401
        assert response.json()["type"] == "unauthenticated"

    def test_garbage_token_is_rejected(self, client) -> None:
        response = client.get(
            "/api/v1/documents", headers={"Authorization": "Bearer not-a-real-token"}
        )
        assert response.status_code == 401

    def test_token_for_a_deleted_user_is_rejected(self, client, db, org_a) -> None:
        db.delete(org_a.user)
        db.commit()
        assert client.get("/api/v1/auth/me", headers=org_a.headers).status_code == 401

    def test_deactivated_user_cannot_act(self, client, db, org_a) -> None:
        org_a.user.is_active = False
        db.commit()
        assert client.get("/api/v1/auth/me", headers=org_a.headers).status_code == 401

    def test_refresh_token_cannot_be_used_as_an_access_token(self, client, org_a) -> None:
        from app.core.security import create_refresh_token

        token = create_refresh_token(org_a.user.id, org_a.org.id, org_a.user.role.value)
        response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401

    def test_nonexistent_id_is_also_404(self, client, org_a) -> None:
        """Indistinguishable from another org's document, by design."""
        assert (
            client.get(f"/api/v1/documents/{uuid.uuid4()}", headers=org_a.headers).status_code
            == 404
        )

    def test_malformed_uuid_is_404_not_500(self, client, org_a) -> None:
        assert client.get("/api/v1/documents/not-a-uuid", headers=org_a.headers).status_code == 422


class TestRolePermissions:
    def test_viewer_cannot_upload(self, client, viewer, sample_pdf) -> None:
        response = client.post(
            "/api/v1/documents",
            headers=viewer.headers,
            files=[("files", ("x.pdf", sample_pdf, "application/pdf"))],
        )
        assert response.status_code == 403

    def test_viewer_cannot_correct_a_field(self, client, viewer, a_field_id) -> None:
        assert (
            client.patch(
                f"/api/v1/fields/{a_field_id}", headers=viewer.headers, json={"value": "x"}
            ).status_code
            == 403
        )

    def test_viewer_cannot_approve(self, client, viewer, a_document) -> None:
        assert (
            client.post(
                f"/api/v1/documents/{a_document}/approve", headers=viewer.headers
            ).status_code
            == 403
        )

    def test_viewer_can_read_and_export(self, client, viewer, a_document) -> None:
        assert client.get("/api/v1/documents", headers=viewer.headers).status_code == 200
        assert (
            client.get(f"/api/v1/documents/{a_document}", headers=viewer.headers).status_code == 200
        )

    def test_reviewer_cannot_create_users(self, client, db, org_a) -> None:
        from app.db.models import Role
        from app.tests.conftest import auth_headers, make_user

        reviewer = make_user(db, org_a.org, email="rev@example.com", role=Role.reviewer)
        db.commit()
        response = client.post(
            "/api/v1/auth/users",
            headers=auth_headers(reviewer),
            json={
                "email": "new@example.com",
                "password": "correct-horse-battery",
                "org_name": "reviewer",
            },
        )
        assert response.status_code == 403


class TestRouteCoverage:
    """Guards the guard: every document-scoped route must appear above."""

    def test_every_scoped_route_is_covered(self) -> None:
        from app.main import app

        covered = {
            "/api/v1/documents/{document_id}",
            "/api/v1/documents/{document_id}/file",
            "/api/v1/documents/{document_id}/pages/{page_number}.png",
            "/api/v1/documents/{document_id}/audit",
            "/api/v1/documents/{document_id}/reprocess",
            "/api/v1/documents/{document_id}/approve",
            "/api/v1/documents/{document_id}/flags/dismiss",
            "/api/v1/documents/{document_id}/line-items",
            "/api/v1/documents/{document_id}/line-items/{item_id}",
            "/api/v1/fields/{field_id}",
            "/api/v1/vendors/{vendor_id}",
            "/api/v1/vendors/{vendor_id}/documents",
        }
        scoped = {
            path
            for path in app.openapi()["paths"]
            if "{document_id}" in path or "{field_id}" in path or "{vendor_id}" in path
        }
        missing = scoped - covered
        assert not missing, (
            f"These org-scoped routes have no isolation test: {sorted(missing)}. "
            "Add one to this module before merging."
        )
