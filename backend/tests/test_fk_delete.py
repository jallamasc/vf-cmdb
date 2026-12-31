"""Issue #81 — deleting a FK-referenced row answers an actionable 409.

* deleting a referenced brand → HTTP 409 whose message names the referencing
  table/column (resolved from the SQLAlchemy metadata, not a hand-written map);
* deleting an unreferenced row still succeeds (204) and the changelog still
  records the delete;
* a second parent type (site) proves the resolution is generic, not a brands
  special case;
* the refused delete leaves NO changelog row behind (the rollback removes the
  ``__deleted__`` entry written before the commit failed).
"""
from __future__ import annotations

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import crud, models
from app.main import app


async def _changelog_rows(session, table: str, record_id: int) -> list[models.ChangeLog]:
    stmt = select(models.ChangeLog).where(
        models.ChangeLog.table_name == table,
        models.ChangeLog.record_id == record_id,
    )
    return list((await session.execute(stmt)).scalars().all())


# ---------------------------------------------------------------------------
# (a) referenced brand → 409 naming the referencing table/column
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_referenced_brand_delete_returns_409_naming_blockers(session):
    brand = await crud.create_item(session, models.Brand, {"full_name": "Blocker Brand"})
    brand_id = brand.id  # captured: the refused delete's rollback expires the object
    device = await crud.create_item(
        session, models.NetworkDevice, {"brand_id": brand.id, "model": "SW-1"}
    )
    assert device.brand_id == brand_id

    with pytest.raises(HTTPException) as exc:
        await crud.delete_item(session, models.Brand, brand.id)
    assert exc.value.status_code == 409
    # Names where the blocker lives, with a count — actionable, not a bare 500.
    assert "network_devices.brand_id" in exc.value.detail
    assert "1 row" in exc.value.detail
    # Tells the operator what to do instead.
    assert "Remove those references" in exc.value.detail
    # The brand row itself must still exist.
    assert await session.get(models.Brand, brand_id) is not None


# ---------------------------------------------------------------------------
# (b) unreferenced row → still deleted, changelog still written
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unreferenced_row_still_deletes_and_logs(session):
    brand = await crud.create_item(session, models.Brand, {"full_name": "Free Brand"})
    ok = await crud.delete_item(session, models.Brand, brand.id)
    assert ok is True
    assert await session.get(models.Brand, brand.id) is None
    rows = await _changelog_rows(session, "brands", brand.id)
    deleted = [r for r in rows if r.field_name == "__deleted__"]
    assert len(deleted) == 1
    assert deleted[0].old_value == "exists"


@pytest.mark.asyncio
async def test_unreferenced_delete_via_http_returns_204(session):
    brand = await crud.create_item(session, models.Brand, {"full_name": "Http Free Brand"})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.delete(f"/api/v1/brands/{brand.id}")
    assert resp.status_code == 204


# ---------------------------------------------------------------------------
# (c) a second parent type — the helper is generic, not a brands special case
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_referenced_site_delete_returns_409_generic(session):
    org = await crud.create_item(
        session, models.Organization, {"full_name": "Org For Site Refusal"}
    )
    region = await crud.create_item(
        session, models.Region, {"full_name": "Region For Site Refusal"}
    )
    site = await crud.create_item(
        session,
        models.Site,
        {"organization_id": org.id, "region_id": region.id},
    )
    await crud.create_item(
        session, models.Vlan, {"vlan_id": 77, "site_id": site.id}
    )
    with pytest.raises(HTTPException) as exc:
        await crud.delete_item(session, models.Site, site.id)
    assert exc.value.status_code == 409
    assert "vlans.site_id" in exc.value.detail
    assert "1 row" in exc.value.detail


# ---------------------------------------------------------------------------
# (d) the refused delete leaves no changelog row behind
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_refused_delete_leaves_no_changelog_row(session):
    brand = await crud.create_item(session, models.Brand, {"full_name": "Ghost Check"})
    brand_id = brand.id  # captured: the refused delete's rollback expires the object
    await crud.create_item(session, models.NetworkDevice, {"brand_id": brand.id})
    with pytest.raises(HTTPException):
        await crud.delete_item(session, models.Brand, brand.id)
    # The create-time entries legitimately remain; what must NOT remain is the
    # `__deleted__` entry the refused delete had already written before its
    # commit failed.
    rows = await _changelog_rows(session, "brands", brand_id)
    assert [r for r in rows if r.field_name == "__deleted__"] == []


# ---------------------------------------------------------------------------
# HTTP surface: the 409 detail reaches the client verbatim
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_referenced_delete_via_http_returns_409_with_detail(session):
    brand = await crud.create_item(session, models.Brand, {"full_name": "Http Blocker"})
    await crud.create_item(session, models.NetworkDevice, {"brand_id": brand.id})
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.delete(f"/api/v1/brands/{brand.id}")
    assert resp.status_code == 409
    assert "network_devices.brand_id" in resp.json()["detail"]
