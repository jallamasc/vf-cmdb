"""Core CRUD contract for the generic registry resources.

Complements the issue-specific suites (test_fk_delete.py etc.): a full
create/list/update/delete round-trip through the generic pipeline, the
changelog the pipeline must keep writing, and the miss paths (404 / None).
"""
from __future__ import annotations

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import crud, models
from app.main import app


# ---------------------------------------------------------------------------
# Full round-trip through create_item / update_item / delete_item
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_update_delete_round_trip_logs_changelog(session):
    brand = await crud.create_item(
        session, models.Brand, {"full_name": "Round Trip Brand"}
    )
    assert brand.id is not None
    # create writes a field-level changelog entry
    rows = list(
        (await session.execute(
            select(models.ChangeLog).where(
                models.ChangeLog.table_name == "brands",
                models.ChangeLog.record_id == brand.id,
            )
        )).scalars()
    )
    created = {r.field_name: r.new_value for r in rows}
    assert created.get("full_name") == "Round Trip Brand"

    updated = await crud.update_item(
        session, models.Brand, brand.id, {"description": "first description"}
    )
    assert updated.description == "first description"
    rows = list(
        (await session.execute(
            select(models.ChangeLog).where(
                models.ChangeLog.table_name == "brands",
                models.ChangeLog.record_id == brand.id,
            )
        )).scalars()
    )
    assert any(r.field_name == "description" for r in rows)

    # Deleting the (now unreferenced) row succeeds and records the delete.
    assert await crud.delete_item(session, models.Brand, brand.id) is True
    rows = list(
        (await session.execute(
            select(models.ChangeLog).where(
                models.ChangeLog.table_name == "brands",
                models.ChangeLog.record_id == brand.id,
            )
        )).scalars()
    )
    assert [r.field_name for r in rows].count("__deleted__") == 1
    assert await session.get(models.Brand, brand.id) is None


@pytest.mark.asyncio
async def test_update_and_delete_missing_rows_are_noops_or_404(session):
    # update of a missing row returns None (router maps to 404)
    assert await crud.update_item(session, models.Brand, 987654, {"description": "x"}) is None
    # delete of a missing row returns False (router maps to 404)
    assert await crud.delete_item(session, models.Brand, 987654) is False


# ---------------------------------------------------------------------------
# HTTP surface of the generic router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_http_round_trip_and_404s(session):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/v1/brands", json={"full_name": "Http Round Trip"}
        )
        assert created.status_code == 201
        brand_id = created.json()["id"]

        listed = await client.get("/api/v1/brands")
        assert listed.status_code == 200
        assert any(r["id"] == brand_id for r in listed.json())

        missing = await client.get("/api/v1/brands/987654")
        assert missing.status_code == 404

        deleted = await client.delete(f"/api/v1/brands/{brand_id}")
        assert deleted.status_code == 204
        again = await client.delete(f"/api/v1/brands/{brand_id}")
        assert again.status_code == 404
