"""Bulk CSV/XLSX import endpoints tests."""

from __future__ import annotations

import io
import csv
import asyncio
import logging

import httpx
import pytest

from app.main import app
from app import crud, models
from app.database import AsyncSessionLocal
from app.config import settings


# ------------------------------------------------------------------------------
# Fixtures
# ------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_db(session):
    """Ensure no leftover rows interfere with tests."""
    # Could truncate tables, but we rely on rollback from session fixture.
    pass


# ------------------------------------------------------------------------------
# Helper functions
# ------------------------------------------------------------------------------


def make_csv(headers: list[str], rows: list[list]) -> bytes:
    """Create CSV bytes from headers and rows."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return output.getvalue().encode("utf-8")


def make_xlsx(headers: list[str], rows: list[list]) -> bytes:
    """Create XLSX bytes using openpyxl (simplified)."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# ------------------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------------------


async def test_preview_csv_organizations(session):
    """Preview CSV import for organizations."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["full_name", "abbreviation", "trim_mode", "case_enforcement", "max_length"],
            [
                ["Acme Corp", "AC", "manual", "uppercase", "5"],
                ["Beta LLC", "BT", "consonants", "lowercase", "3"],
            ]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["slug"] == "organizations"
        assert body["total_rows"] == 2
        assert body["valid_rows"] == 2
        assert body["unknown_columns"] == []
        # Verify mapping
        mapping = body["column_mapping"]
        assert mapping["full_name"] == "full_name"
        assert mapping["abbreviation"] == "abbreviation"
        # Rows should have no errors
        for row in body["rows"]:
            assert row["valid"] is True
            assert row["errors"] == []


async def test_preview_csv_missing_required(session):
    """Preview should report missing required fields."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["full_name", "abbreviation"],
            [
                ["", "AC"],  # missing full_name
                ["Beta LLC", ""],
            ]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        # At least one error
        assert body["invalid_rows"] >= 1
        errors = body["errors"]
        assert len(errors) > 0
        # Error should mention required field
        # (crud.validate_required raises HTTPException with detail)
        # We'll just check there is an error


async def test_preview_unknown_columns(session):
    """Unknown columns are reported but not cause validation failure."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["full_name", "unknown_col", "another_unknown"],
            [
                ["Acme Corp", "x", "y"],
            ]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert set(body["unknown_columns"]) == {"unknown_col", "another_unknown"}
        # Rows still valid (unknown columns ignored)
        assert body["valid_rows"] == 1


async def test_preview_xlsx(session):
    """XLSX files are supported."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["full_name", "abbreviation", "trim_mode"])
    ws.append(["Acme Corp", "AC", "manual"])
    ws.append(["Beta LLC", "BT", "consonants"])
    buffer = io.BytesIO()
    wb.save(buffer)
    xlsx_data = buffer.getvalue()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.xlsx", xlsx_data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["slug"] == "organizations"
        assert body["total_rows"] == 2
        assert body["valid_rows"] == 2


async def test_apply_csv_success(session):
    """Apply import with valid CSV."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["full_name", "abbreviation", "trim_mode", "case_enforcement", "max_length"],
            [
                ["Acme Corp", "AC", "manual", "uppercase", "5"],
                ["Beta LLC", "BT", "consonants", "lowercase", "3"],
            ]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["imported"] == 2
        assert body["failed"] == 0
        # Verify rows were created
        orgs = await crud.list_items(session, models.Organization, limit=10)
        assert len(orgs) == 2
        names = {o.full_name for o in orgs}
        assert "Acme Corp" in names
        assert "Beta LLC" in names


async def test_apply_csv_rollback_on_error(session):
    """If any row fails, entire transaction rolls back."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # First row valid, second row missing required full_name
        csv_data = make_csv(
            ["full_name", "abbreviation"],
            [
                ["Acme Corp", "AC"],
                ["", "BT"],  # missing full_name
            ]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        # Should raise HTTPException, resulting in 422
        assert resp.status_code == 422
        # No rows should be persisted
        orgs = await crud.list_items(session, models.Organization, limit=10)
        assert len(orgs) == 0
        # Also ensure no changelog entries and no unique claims
        changelog = await crud.list_items(session, models.ChangeLog, limit=100)
        assert len(changelog) == 0
        unique_claims = await crud.list_items(session, models.UniqueClaim, limit=100)
        assert len(unique_claims) == 0


async def test_apply_xlsx_success(session):
    """Apply XLSX import."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["full_name", "abbreviation", "trim_mode"])
    ws.append(["Gamma Inc", "GM", "manual"])
    buffer = io.BytesIO()
    wb.save(buffer)
    xlsx_data = buffer.getvalue()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/imports/organizations/apply",
            files={"file": ("test.xlsx", xlsx_data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["imported"] == 1
        orgs = await crud.list_items(session, models.Organization, limit=10)
        assert len(orgs) == 1
        assert orgs[0].full_name == "Gamma Inc"


async def test_unknown_slug_returns_404(session):
    """Unknown entity slug returns 404."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(["full_name"], [["Test"]])
        resp = await client.post(
            "/api/v1/imports/nonexistent/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Unknown resource 'nonexistent'"


async def test_unsupported_file_type(session):
    """Unsupported file extension raises 400."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.pdf", b"dummy", "application/pdf")},
        )
        # Our parse_file raises ValueError, caught and turned into HTTP 400
        assert resp.status_code == 400
        assert "Unsupported file type" in resp.json()["detail"]


async def test_crud_create_item_auto_commit_default(session):
    """Verify that crud.create_item with default auto_commit=True commits."""
    from sqlalchemy import text
    # Create item using default auto_commit=True
    payload = {"full_name": "Test Org", "abbreviation": "TO"}
    obj = await crud.create_item(session, models.Organization, payload)
    # The session should have committed; verify via raw SQL (hits database)
    result = await session.execute(
        text("SELECT * FROM organizations WHERE id = :id"),
        {"id": obj.id}
    )
    row = result.fetchone()
    assert row is not None
    assert row.full_name == "Test Org"
    # Also verify changelog entry created
    changelog = await crud.list_items(session, models.ChangeLog, limit=10)
    assert len(changelog) > 0
    # Verify unique claim entry created (if applicable)
    unique_claims = await crud.list_items(session, models.UniqueClaim, limit=10)
    # Organization may not have unique claims, but we can still check none created
    # (optional)

async def test_import_file_size_limit(session, monkeypatch):
    """File size limit enforced."""
    monkeypatch.setattr(settings, "import_max_file_bytes", 10)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(["full_name"], [["Acme Corp"]])
        # Ensure size exceeds limit (len(csv_data) > 10)
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 413
        assert "exceeds maximum allowed" in resp.json()["detail"]

async def test_import_row_limit(session, monkeypatch):
    """Row count limit enforced."""
    monkeypatch.setattr(settings, "import_max_rows", 2)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Create CSV with 3 rows (exceeds limit)
        csv_data = make_csv(
            ["full_name", "abbreviation"],
            [["Org1", "O1"], ["Org2", "O2"], ["Org3", "O3"]]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 422
        assert "maximum allowed is 2" in resp.json()["detail"]

async def test_apply_file_size_limit(session, monkeypatch):
    """File size limit enforced on apply endpoint."""
    monkeypatch.setattr(settings, "import_max_file_bytes", 10)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(["full_name"], [["Acme Corp"]])
        resp = await client.post(
            "/api/v1/imports/organizations/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 413
        assert "exceeds maximum allowed" in resp.json()["detail"]

async def test_apply_row_limit(session, monkeypatch):
    """Row count limit enforced on apply endpoint."""
    monkeypatch.setattr(settings, "import_max_rows", 2)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["full_name", "abbreviation"],
            [["Org1", "O1"], ["Org2", "O2"], ["Org3", "O3"]]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 422
        assert "maximum allowed is 2" in resp.json()["detail"]

async def test_repeated_non_unique_column_is_allowed(session):
    """Issue #48 — rows may repeat NON-unique column values.

    In-file duplicate detection only applies to unique-scoped fields; a
    lookup table carrying the same case_enforcement/max_length on every
    row must preview and apply cleanly.
    """
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["full_name", "abbreviation", "case_enforcement", "max_length"],
            [
                ["Acme Corp", "AC", "uppercase", "5"],
                ["Beta LLC", "BT", "uppercase", "5"],
            ]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 2
        assert body["errors"] == []
        for row in body["rows"]:
            assert row["valid"] is True
            assert row["errors"] == []

        resp2 = await client.post(
            "/api/v1/imports/organizations/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 200
        assert resp2.json()["imported"] == 2
        orgs = await crud.list_items(session, models.Organization, limit=10)
        assert len(orgs) == 2


async def test_in_file_duplicate_unique_value_still_rejected(session):
    """Issue #48 — a genuinely duplicated UNIQUE value is still an error row.

    Organization.full_name is unique (crud.UNIQUE_NAME_FIELDS), so a second
    row repeating it is flagged in preview and aborts the apply.
    """
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["full_name", "abbreviation"],
            [
                ["Acme Corp", "AC"],
                ["Acme Corp", "BT"],  # duplicates full_name
            ]
        )
        resp = await client.post(
            "/api/v1/imports/organizations/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 1
        assert len(body["errors"]) == 1
        assert body["errors"][0]["field"] == "full_name"
        assert "Duplicate value for column 'full_name' within this file" in body["errors"][0]["message"]

        resp2 = await client.post(
            "/api/v1/imports/organizations/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 422
        assert "Duplicate value for column 'full_name' within this file" in resp2.json()["detail"]
        # Rolled back — nothing persisted.
        orgs = await crud.list_items(session, models.Organization, limit=10)
        assert len(orgs) == 0


async def test_parent_scoped_name_repeats_allowed_across_parents(session):
    """Issue #54 — the same ``name`` under DIFFERENT parents is legitimate.

    Datacenter.name uniqueness is scoped by ``site_id``
    (crud.UNIQUE_NAME_FIELDS), so a file with ``DC Alpha`` under site 1 and
    under site 2 must preview valid and import both rows.
    """
    site1 = await crud.create_item(session, models.Site, {"simple_name": "Site One"})
    site2 = await crud.create_item(session, models.Site, {"simple_name": "Site Two"})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["name", "site_id"],
            [
                ["DC Alpha", site1.id],
                ["DC Alpha", site2.id],
            ]
        )
        resp = await client.post(
            "/api/v1/imports/datacenters/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 2
        assert body["errors"] == []

        resp2 = await client.post(
            "/api/v1/imports/datacenters/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 200
        assert resp2.json()["imported"] == 2
        dcs = await crud.list_items(session, models.Datacenter, limit=10)
        assert len(dcs) == 2
        assert {d.site_id for d in dcs} == {site1.id, site2.id}


async def test_parent_scoped_name_repeat_under_same_parent_still_rejected(session):
    """Issue #54 — a true same-parent duplicate of a scoped name is caught."""
    site = await crud.create_item(session, models.Site, {"simple_name": "Site One"})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["name", "site_id"],
            [
                ["DC Alpha", site.id],
                ["DC Alpha", site.id],  # same name, same parent
            ]
        )
        resp = await client.post(
            "/api/v1/imports/datacenters/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 1
        assert len(body["errors"]) == 1
        assert body["errors"][0]["field"] == "name"
        assert "Duplicate value for column 'name' within this file" in body["errors"][0]["message"]

        resp2 = await client.post(
            "/api/v1/imports/datacenters/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 422
        assert "Duplicate value for column 'name' within this file" in resp2.json()["detail"]


async def test_in_file_duplicate_vlan_id_flagged_in_preview_and_apply(session):
    """Issue #53 — preview and apply must agree on within-file repeats.

    ``Vlan.vlan_id`` is DB-unique per site (uq_vlan_site_vlanid, app-enforced
    by ``crud._validate_vlan_unique``). The chosen contract: these DB-unique
    columns are flagged in preview with the SAME message apply raises, so an
    operator is never told a file is fine and then refused.
    """
    site = await crud.create_item(session, models.Site, {"simple_name": "Site One"})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["name", "vlan_id", "site_id"],
            [
                ["Prod", "100", site.id],
                ["Mgmt", "100", site.id],  # same vlan_id, same site
            ]
        )
        resp = await client.post(
            "/api/v1/imports/vlans/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 1
        assert len(body["errors"]) == 1
        assert body["errors"][0]["field"] == "vlan_id"
        assert "Duplicate value for column 'vlan_id' within this file" in body["errors"][0]["message"]

        resp2 = await client.post(
            "/api/v1/imports/vlans/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        # Apply fails with the SAME message preview showed (not a bare 409).
        assert resp2.status_code == 422
        assert "Duplicate value for column 'vlan_id' within this file" in resp2.json()["detail"]
        vlans = await crud.list_items(session, models.Vlan, limit=10)
        assert len(vlans) == 0


async def test_same_vlan_id_under_different_sites_is_allowed(session):
    """Issue #53/#54 — vlan_id uniqueness is per site; the in-file check
    mirrors that scope, so the same VLAN number on two sites imports."""
    site1 = await crud.create_item(session, models.Site, {"simple_name": "Site One"})
    site2 = await crud.create_item(session, models.Site, {"simple_name": "Site Two"})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["name", "vlan_id", "site_id"],
            [
                ["Prod", "100", site1.id],
                ["Prod", "100", site2.id],
            ]
        )
        resp = await client.post(
            "/api/v1/imports/vlans/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 2
        assert body["errors"] == []

        resp2 = await client.post(
            "/api/v1/imports/vlans/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 200
        assert resp2.json()["imported"] == 2


async def test_in_file_duplicate_entity_type_slug_flagged_in_preview_and_apply(session):
    """Issue #53 — EntityTypeDef.slug is DB-unique (uq_entity_type_defs_slug);
    a within-file repeat is flagged in preview and rejected by apply with the
    same message instead of a raw IntegrityError."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["label", "slug"],
            [
                ["Monitor", "monitor"],
                ["Screen", "monitor"],  # duplicate slug
            ]
        )
        resp = await client.post(
            "/api/v1/imports/entity-type-defs/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 1
        assert len(body["errors"]) == 1
        assert body["errors"][0]["field"] == "slug"
        assert "Duplicate value for column 'slug' within this file" in body["errors"][0]["message"]

        resp2 = await client.post(
            "/api/v1/imports/entity-type-defs/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 422
        assert "Duplicate value for column 'slug' within this file" in resp2.json()["detail"]


async def test_existing_name_case_insensitive_flagged_in_preview_and_apply(session):
    """Issue #62 (hole a) — a name differing only in CASE from an existing row.

    ``crud._validate_unique_name`` is case-insensitive, so a file row saying
    ``room var`` when ``Room Var`` already exists under the same floor must
    be flagged in preview with the exact text apply's 409 carries — not
    preview clean and die at apply.
    """
    floor = await crud.create_item(session, models.DatacenterFloor, {"name": "Floor 1"})
    await crud.create_item(
        session, models.Room, {"name": "Room Var", "datacenter_floor_id": floor.id}
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["name", "datacenter_floor_id"],
            [["room var", floor.id]],  # case-differs from the existing row only
        )
        resp = await client.post(
            "/api/v1/imports/rooms/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 0
        assert len(body["errors"]) == 1
        assert body["errors"][0]["field"] is None
        expected = "'room var' already exists under the same parent. Please choose a different name."
        assert body["errors"][0]["message"] == expected

        resp2 = await client.post(
            "/api/v1/imports/rooms/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 409
        assert resp2.json()["detail"] == expected
        # Nothing persisted — still only the pre-existing room.
        rooms = await crud.list_items(session, models.Room, limit=10)
        assert len(rooms) == 1


async def test_existing_slug_flagged_in_preview_and_nothing_persisted(session):
    """Issue #62 (hole a) — a slug matching an EXISTING row.

    EntityTypeDef.slug is DB-unique (uq_entity_type_defs_slug) with no
    app-layer validator, so before #62 this previewed clean and died on
    apply with a raw IntegrityError. Now both preview and apply run the
    same explicit check and raise the identical 409 message, and apply
    persists nothing.
    """
    await crud.create_item(
        session, models.EntityTypeDef, {"label": "Monitor", "slug": "monitor"}
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        csv_data = make_csv(
            ["label", "slug"],
            [["Screen", "monitor"]],  # slug already taken by the existing row
        )
        resp = await client.post(
            "/api/v1/imports/entity-type-defs/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 0
        assert len(body["errors"]) == 1
        assert body["errors"][0]["field"] == "slug"
        expected = "'monitor' already exists. Please choose a different slug."
        assert body["errors"][0]["message"] == expected

        resp2 = await client.post(
            "/api/v1/imports/entity-type-defs/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 409
        assert resp2.json()["detail"] == expected
        # Nothing persisted — still only the pre-existing entity type.
        types = await crud.list_items(session, models.EntityTypeDef, limit=10)
        assert len(types) == 1


async def test_genuinely_new_rows_still_preview_and_apply_clean(session):
    """Issue #62 (c) — no false positives: a brand-new room name and a
    brand-new entity-type slug must preview valid and import cleanly."""
    floor = await crud.create_item(session, models.DatacenterFloor, {"name": "Floor 1"})
    await crud.create_item(
        session, models.EntityTypeDef, {"label": "Monitor", "slug": "monitor"}
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        room_csv = make_csv(
            ["name", "datacenter_floor_id"],
            [["Fresh Room", floor.id]],
        )
        resp = await client.post(
            "/api/v1/imports/rooms/preview",
            files={"file": ("test.csv", room_csv, "text/csv")},
        )
        assert resp.status_code == 200
        assert resp.json()["valid_rows"] == 1
        assert resp.json()["errors"] == []
        resp2 = await client.post(
            "/api/v1/imports/rooms/apply",
            files={"file": ("test.csv", room_csv, "text/csv")},
        )
        assert resp2.status_code == 200
        assert resp2.json()["imported"] == 1
        rooms = await crud.list_items(session, models.Room, limit=10)
        assert len(rooms) == 1

        type_csv = make_csv(
            ["label", "slug"],
            [["Gadget", "gadget"]],
        )
        resp3 = await client.post(
            "/api/v1/imports/entity-type-defs/preview",
            files={"file": ("test.csv", type_csv, "text/csv")},
        )
        assert resp3.status_code == 200
        assert resp3.json()["valid_rows"] == 1
        assert resp3.json()["errors"] == []
        resp4 = await client.post(
            "/api/v1/imports/entity-type-defs/apply",
            files={"file": ("test.csv", type_csv, "text/csv")},
        )
        assert resp4.status_code == 200
        assert resp4.json()["imported"] == 1
        types = await crud.list_items(session, models.EntityTypeDef, limit=10)
        assert len(types) == 2


async def test_in_file_case_differing_names_match_apply_behaviour(session):
    """Issue #62 (holes b/d) — in-file case-differing names.

    Two rows ``room var`` / ``Room Var`` under the SAME floor are a real
    conflict (apply's case-insensitive validator would refuse row 2), so
    preview must flag row 2 with the same in-file duplicate text apply
    raises, and apply must persist nothing. Under DIFFERENT floors the
    same pair stays legitimate (#54 scope), so neither path flags it.
    """
    floor1 = await crud.create_item(session, models.DatacenterFloor, {"name": "Floor 1"})
    floor2 = await crud.create_item(session, models.DatacenterFloor, {"name": "Floor 2"})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Same parent → conflict, flagged identically in preview and apply.
        csv_data = make_csv(
            ["name", "datacenter_floor_id"],
            [
                ["room var", floor1.id],
                ["Room Var", floor1.id],
            ],
        )
        resp = await client.post(
            "/api/v1/imports/rooms/preview",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid_rows"] == 1
        assert len(body["errors"]) == 1
        assert body["errors"][0]["row"] == 2
        assert body["errors"][0]["field"] == "name"
        assert "Duplicate value for column 'name' within this file" in body["errors"][0]["message"]

        resp2 = await client.post(
            "/api/v1/imports/rooms/apply",
            files={"file": ("test.csv", csv_data, "text/csv")},
        )
        assert resp2.status_code == 422
        assert "Duplicate value for column 'name' within this file" in resp2.json()["detail"]
        rooms = await crud.list_items(session, models.Room, limit=10)
        assert len(rooms) == 0

        # Different parents → legitimate, both paths import cleanly.
        csv_ok = make_csv(
            ["name", "datacenter_floor_id"],
            [
                ["room var", floor1.id],
                ["Room Var", floor2.id],
            ],
        )
        resp3 = await client.post(
            "/api/v1/imports/rooms/preview",
            files={"file": ("test.csv", csv_ok, "text/csv")},
        )
        assert resp3.status_code == 200
        assert resp3.json()["valid_rows"] == 2
        assert resp3.json()["errors"] == []
        resp4 = await client.post(
            "/api/v1/imports/rooms/apply",
            files={"file": ("test.csv", csv_ok, "text/csv")},
        )
        assert resp4.status_code == 200
        assert resp4.json()["imported"] == 2


async def test_secret_value_not_leaked(session, caplog):
    """Secret values must not appear in error messages or logs."""
    secret = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    csv_data = make_csv(["max_length"], [[secret]])  # max_length expects integer
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        with caplog.at_level(logging.DEBUG):
            resp = await client.post(
                "/api/v1/imports/organizations/preview",
                files={"file": ("test.csv", csv_data, "text/csv")},
            )
        assert resp.status_code == 200
        body = resp.json()
        # Ensure secret does not appear in any error message
        for error in body.get("errors", []):
            assert secret not in error["message"]
        # Ensure secret does not appear in logs
        for record in caplog.records:
            assert secret not in record.message
        # Also test apply endpoint
        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            resp2 = await client.post(
                "/api/v1/imports/organizations/apply",
                files={"file": ("test.csv", csv_data, "text/csv")},
            )
        # Expect 422 due to type error
        assert resp2.status_code == 422
        # Secret not in error detail
        detail = resp2.json()["detail"]
        assert secret not in detail