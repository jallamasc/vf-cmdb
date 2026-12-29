"""Issues #29 (CSV + XLSX) and #70 (PDF) — inventory export endpoint.

Hits the real ASGI app via httpx's ASGITransport against the test Postgres
(the ``session`` fixture re-points the app's session factory at it), asserting
status, content type, Content-Disposition, the header row, row counts and the
optional listing filters (``q``, ``site_id``).

The PDF (issue #70) is asserted on the bytes fpdf2 emits: ``%PDF-`` magic,
content type/disposition, and — after decompressing the content streams — the
seeded row values, which appear as core-font ``Tj`` strings. That extraction
(``_pdf_text``) is deliberately naive: no pdfminer dependency, just zlib.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
import zlib
from datetime import date
from typing import AsyncIterator
from xml.etree import ElementTree

import httpx
import openpyxl
import pytest
import pytest_asyncio

from app import crud, models
from app.main import app


def _pdf_text(body: bytes) -> str:
    """Naively extract the text fpdf2 drew: decompress every stream."""
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", body, re.S):
        try:
            chunks.append(zlib.decompress(m.group(1).rstrip(b"\r\n")))
        except zlib.error:
            chunks.append(m.group(1))
    return b" ".join(chunks).decode("latin-1", "ignore")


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


async def test_rack_id_filter_is_respected(client, session):
    rack = models.Rack(code="AA01")
    session.add(rack)
    await session.commit()
    await session.refresh(rack)

    pdu_in = await crud.create_item(
        session, models.PowerDevice, {"rack_id": rack.id, "device_type": "pdu"}
    )
    pdu_out = await crud.create_item(
        session, models.PowerDevice, {"device_type": "pdu"}
    )

    resp = await client.get(f"/api/v1/exports/power-devices?format=csv&rack_id={rack.id}")
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.text)))
    data = rows[1:]
    assert len(data) == 1
    id_col = rows[0].index("id")
    assert data[0][id_col] == str(pdu_in.id)
    assert data[0][id_col] != str(pdu_out.id)


async def test_site_id_filter_is_ignored_for_models_without_the_column(client, session):
    # Brands have no site_id column; per the documented contract such a
    # filter is ignored, so the export still returns every row (previously it
    # silently returned zero rows).
    await _brand(session, "Dell", "DEL")
    await _brand(session, "HPE", "HPE")

    filtered = await client.get("/api/v1/exports/brands?format=csv&site_id=1")
    plain = await client.get("/api/v1/exports/brands?format=csv")
    assert filtered.status_code == plain.status_code == 200
    assert filtered.text == plain.text
    rows = list(csv.reader(io.StringIO(filtered.text)))
    assert len(rows[1:]) == 2


_FORMULA_PAYLOAD = "=cmd|' /C calc'!A0"


async def test_csv_export_neutralises_formula_injection(client, session):
    # Regression (security review #29): a row value starting with '=' must not
    # become a live formula when the CSV is opened in Excel/LibreOffice.
    await _brand(session, _FORMULA_PAYLOAD, "DEL")

    resp = await client.get("/api/v1/exports/brands?format=csv")
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.text)))
    full_name = rows[0].index("full_name")
    cell = rows[1][full_name]
    assert cell.startswith("'")
    assert cell == "'" + _FORMULA_PAYLOAD
    # csv quoting means the raw line can never carry a bare leading '='.
    data_line = resp.text.splitlines()[1]
    assert not data_line.startswith("=")


async def test_xlsx_export_neutralises_formula_injection(client, session):
    await _brand(session, _FORMULA_PAYLOAD, "DEL")

    resp = await client.get("/api/v1/exports/brands?format=xlsx")
    assert resp.status_code == 200

    # Assert on the sheet XML itself (unzipped bytes), not just on openpyxl's
    # parsed cell values — a formula would appear as an <f> element there.
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        sheet_name = next(n for n in zf.namelist() if n.startswith("xl/worksheets/"))
        sheet_xml = zf.read(sheet_name)
    root = ElementTree.fromstring(sheet_xml)
    tags = {el.tag.rsplit("}", 1)[-1] for el in root.iter()}
    assert "f" not in tags, sheet_xml

    # The value survived as inert text, with the leading quote intact.
    wb = openpyxl.load_workbook(io.BytesIO(resp.content))
    ws = wb.active
    full_name_col = [c.value for c in ws[1]].index("full_name")
    assert ws.cell(row=2, column=full_name_col + 1).value == "'" + _FORMULA_PAYLOAD


async def test_pdf_export_status_content_type_disposition_and_body(client, session):
    dell = await _brand(session, "Dell", "DEL")
    resp = await client.get("/api/v1/exports/brands?format=pdf")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.headers["content-disposition"] == (
        f'attachment; filename="brands-{date.today().isoformat()}.pdf"'
    )
    body = resp.content
    assert body.startswith(b"%PDF-")
    assert len(body) > 100  # a real document, not an empty shell

    text = _pdf_text(body)
    # A report, not a dump (issue #70): resource title, generated-at line and
    # the visible-grid header columns are all drawn, and the seeded value is
    # really rendered as text (extractable), not just stored in the PDF.
    assert "Brands inventory" in text
    assert "Generated at" in text
    assert "full_name" in text and "abbreviation" in text
    assert dell.full_name in text


async def test_pdf_site_id_filter_is_respected(client, session):
    site = models.Site()
    session.add(site)
    await session.commit()
    await session.refresh(site)

    # Racks have few enough columns that a 5-char code is never truncated by
    # the per-column elision, so the codes are safely greppable in the text.
    session.add(models.Rack(code="AAIN", site_id=site.id))
    session.add(models.Rack(code="AAOUT"))
    await session.commit()

    resp = await client.get(f"/api/v1/exports/racks?format=pdf&site_id={site.id}")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/pdf")
    text = _pdf_text(resp.content)
    assert "AAIN" in text
    assert "AAOUT" not in text
    # The applied scope is reported in the title block.
    assert f"site_id={site.id}" in text


async def test_pdf_export_neutralises_control_characters(client, session):
    # Issue #70 — a control character must not corrupt the core-font text
    # stream / layout; it is stripped, but the visible value survives.
    await _brand(session, "Dell\tTAB\x07Bell", "DEL")

    resp = await client.get("/api/v1/exports/brands?format=pdf")
    assert resp.status_code == 200
    text = _pdf_text(resp.content)
    assert "DellTABBell" in text
    assert "\x07" not in text and "\t" not in text


async def test_unknown_slug_returns_404(client):
    resp = await client.get("/api/v1/exports/not-a-resource?format=csv")
    assert resp.status_code == 404
    assert "Unknown resource" in resp.json()["detail"]

    resp = await client.get("/api/v1/exports/not-a-resource?format=pdf")
    assert resp.status_code == 404
    assert "Unknown resource" in resp.json()["detail"]
