"""Inventory export endpoints (issue #29) — CSV + XLSX downloads.

``GET /exports/{slug}?format=csv|xlsx`` streams every row of a registered
entity through the same ``crud.list_items``/``crud.to_dict`` path the listing
grid uses, so the header row always matches what the UI shows. PDF is a
deliberate follow-up (no reportlab/weasyprint dependency here).

Filter semantics (they are NOT the grid's): every row of the entity is loaded
through ``crud.list_items(limit=EXPORT_LIMIT)`` and the filters are applied in
Python afterwards, so ``q`` is a plain case-insensitive *substring* match over
every column value — unlike the grid's subsequence-fuzzy client-side search,
the two can disagree. ``site_id``/``rack_id`` are exact matches honoured only
when the entity actually has that column (otherwise they are ignored).

CSV is streamed row by row; XLSX is built up in memory before the first byte
is sent (bounded by the same ``EXPORT_LIMIT`` cap).
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, time, timedelta
from typing import Any, Iterator

import openpyxl
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from .. import crud
from ..database import get_session
from ..registry import ENTITY_REGISTRY

router = APIRouter(tags=["exports"])

# Mirrors the generic listing's maximum page size (limit le=5000): an export
# never silently truncates below what the grid can show.
EXPORT_LIMIT = 5000

_CONTENT_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

# Values openpyxl/CSV can write as-is; anything else (INET objects, JSONB
# dicts, UUIDs, …) is stringified below rather than raising mid-download.
_SCALARS = (int, float, bool, str, bytes, datetime, date, time, timedelta)

# Leading characters that make Excel/LibreOffice interpret a cell as a
# formula; see ``_cell`` for the single-quote neutralisation.
_RISKY_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> Any:
    """Coerce a single ``to_dict`` value into a spreadsheet-safe cell."""
    if value is None:
        return ""
    if isinstance(value, datetime) and value.tzinfo is not None:
        # Excel refuses tz-aware datetimes; the DB's timestamps are all UTC.
        return value.replace(tzinfo=None)
    if isinstance(value, _SCALARS):
        cell: Any = value
    elif isinstance(value, (dict, list)):
        cell = json.dumps(value)
    else:
        cell = str(value)
    if isinstance(cell, str) and cell.startswith(_RISKY_PREFIXES):
        # Formula-injection defence: Excel/LibreOffice treat a cell starting
        # with these characters as a live formula ("=cmd|' /C calc'!A0" would
        # execute on open). Prefixing with a single quote forces the whole
        # value to stay inert text in both the CSV and XLSX writers.
        cell = "'" + cell
    return cell


def _columns(model) -> list[str]:
    return [c.key for c in inspect(model).columns]


def _csv_iter(columns: list[str], rows: list[dict]) -> Iterator[bytes]:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    yield buf.getvalue().encode("utf-8")
    buf.seek(0)
    buf.truncate(0)
    for row in rows:
        writer.writerow([_cell(row.get(c)) for c in columns])
        yield buf.getvalue().encode("utf-8")
        buf.seek(0)
        buf.truncate(0)


def _xlsx_iter(columns: list[str], rows: list[dict]) -> Iterator[bytes]:
    # write_only keeps the workbook O(rows) in memory instead of one Cell
    # object per value.
    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet()
    ws.append(columns)
    for row in rows:
        ws.append([_cell(row.get(c)) for c in columns])
    buf = io.BytesIO()
    wb.save(buf)
    yield buf.getvalue()


@router.get("/exports/{slug}")
async def export_resource(
    slug: str,
    format: str = Query("csv", pattern="^(csv|xlsx)$"),
    site_id: int | None = None,
    rack_id: int | None = None,
    q: str = "",
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    """Download a full resource listing as CSV or XLSX.

    Filters (applied in Python AFTER ``crud.list_items(limit=5000)`` — see the
    module docstring): ``site_id``/``rack_id`` exact matches, honoured only
    when the entity actually has that column (ignored otherwise, so passing
    ``?site_id=1`` on e.g. ``brands`` still returns every row); and ``q``, a
    plain case-insensitive substring across every column value — unlike the
    grid's subsequence-fuzzy client search, so the two can disagree.
    """
    model = ENTITY_REGISTRY.get(slug)
    if model is None:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{slug}'")

    items = await crud.list_items(session, model, limit=EXPORT_LIMIT)
    rows = [crud.to_dict(i) for i in items]

    # Only honour site/rack filters on entities that actually have the column
    # (crud._columns idiom) — otherwise "ignore the filter" is the honest
    # behaviour, matching the documented contract.
    columns = _columns(model)
    if site_id is not None and "site_id" in columns:
        rows = [r for r in rows if r.get("site_id") == site_id]
    if rack_id is not None and "rack_id" in columns:
        rows = [r for r in rows if r.get("rack_id") == rack_id]
    needle = q.strip().lower()
    if needle:
        rows = [r for r in rows if any(needle in str(v).lower() for v in r.values())]

    ext = format
    disposition = (
        f'attachment; filename="{slug}-{date.today().isoformat()}.{ext}"'
    )
    return StreamingResponse(
        _csv_iter(_columns(model), rows)
        if format == "csv"
        else _xlsx_iter(_columns(model), rows),
        media_type=_CONTENT_TYPES[format],
        headers={"Content-Disposition": disposition},
    )
