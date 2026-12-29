"""Issue #29 — inventory export endpoint (CSV + XLSX).

Hits the real ASGI app via httpx's ASGITransport against the test Postgres
(the ``session`` fixture re-points the app's session factory at it), asserting
status, content type, Content-Disposition, the header row, row counts and the
optional listing filters (``q``, ``site_id``).
"""
from __future__ import annotations

import csv
import io
from datetime import date
from typing import AsyncIterator

import httpx
import openpyxl
import pytest
import pytest_asyncio

from app import crud, models
from app.main import app


@pytest_asyncio.fixture
async def client(session) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _brand(session, full_name: str, abbreviation: str) -> models.Brand:
    return await crud.create_item(
        session, models.Brand, {"full_name": full_name, "abbreviation": abbreviation}
    )


def _expected_columns(row: dict) -> list[str]:
    # The "visible columns" are whatever the listing grid receives: the keys
    # of crud.to_dict, which is exactly what the export streams.
    return list(row.keys())


async def test_csv_export_status_content_type_and_disposition(client, session):
    dell = await _brand(session, "Dell", "DEL")
    resp = await client.get("/api/v1/exports/brands?format=csv")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.headers["content-disposition"] == (
        f'attachment; filename="brands-{date.today().isoformat()}.csv"'
    )

    rows = list(csv.reader(io.StringIO(resp.text)))
    assert rows[0] == _expected_columns(crud.to_dict(dell))
    assert len(rows) == 2  # header + 1 data row
    assert rows[1][rows[0].index("full_name")] == dell.full_name


async def test_xlsx_export_status_content_type_and_rows(client, session):
    dell = await _brand(session, "Dell", "DEL")
    hpe = await _brand(session, "HPE", "HPE")
    resp = await client.get("/api/v1/exports/brands?format=xlsx")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert resp.headers["content-disposition"] == (
        f'attachment; filename="brands-{date.today().isoformat()}.xlsx"'
    )

    wb = openpyxl.load_workbook(io.BytesIO(resp.content))
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0] == tuple(_expected_columns(crud.to_dict(dell)))
    assert len(rows) == 3  # header + Dell + HPE
    names = {r[rows[0].index("full_name")] for r in rows[1:]}
    assert names == {dell.full_name, hpe.full_name}


async def test_q_filter_is_respected(client, session):
    await _brand(session, "Dell", "DEL")
    await _brand(session, "HPE", "HPE")
    lenovo = await _brand(session, "Lenovo", "LV")

    resp = await client.get("/api/v1/exports/brands?format=csv&q=len")
    rows = list(csv.reader(io.StringIO(resp.text)))
    # Exactly one data row, and it is the Lenovo one ("len" ⊂ "lenovo").
    assert len(rows[1:]) == 1
    assert lenovo.full_name in rows[1]

    resp = await client.get("/api/v1/exports/brands?format=csv&q=zzz-no-match")
    rows = list(csv.reader(io.StringIO(resp.text)))
    assert rows[1:] == []


async def test_site_id_filter_is_respected(client, session):
    site = models.Site()
    session.add(site)
    await session.commit()
    await session.refresh(site)

    ws_in = await crud.create_item(session, models.Workstation, {"site_id": site.id})
    ws_out = await crud.create_item(session, models.Workstation, {})

    resp = await client.get(f"/api/v1/exports/workstations?format=csv&site_id={site.id}")
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.text)))
    data = rows[1:]
    assert len(data) == 1
    name_col = rows[0].index("id")
    assert data[0][name_col] == str(ws_in.id)
    assert data[0][name_col] != str(ws_out.id)


async def test_unknown_slug_returns_404(client):
    resp = await client.get("/api/v1/exports/not-a-resource?format=csv")
    assert resp.status_code == 404
    assert "Unknown resource" in resp.json()["detail"]
