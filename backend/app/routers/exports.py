"""Inventory export endpoints (issue #29, #70) — CSV + XLSX + PDF downloads.

``GET /exports/{slug}?format=csv|pdf|xlsx`` streams every row of a registered
entity through the same ``crud.list_items``/``crud.to_dict`` path the listing
grid uses, so the header row always matches what the UI shows.

Filter semantics (they are NOT the grid's): every row of the entity is loaded
through ``crud.list_items(limit=EXPORT_LIMIT)`` and the filters are applied in
Python afterwards, so ``q`` is a plain case-insensitive *substring* match over
every column value — unlike the grid's subsequence-fuzzy client-side search,
the two can disagree. ``site_id``/``rack_id`` are exact matches honoured only
when the entity actually has that column (otherwise they are ignored).

CSV is streamed row by row; XLSX and PDF are built up in memory before the
first byte is sent (bounded by the same ``EXPORT_LIMIT`` cap). The PDF
(issue #70) is a formatted report — title with the active scope, generated-at
timestamp, a bordered table with a repeating header and page numbers — built
with fpdf2 (its wheels bundle every native library, so no system packages
are needed).
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterator

import openpyxl
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from fpdf import FPDF
from fpdf.fonts import FontFace
from fpdf.table import Table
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
    "pdf": "application/pdf",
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


class _ReportPDF(FPDF):
    """A4-landscape report with a centred ``Page n of m`` footer (issue #70)."""

    def footer(self) -> None:
        self.set_y(-15)
        self.set_font("helvetica", "I", 8)
        self.cell(0, 10, f"Page {self.page_no()} of {{nb}}", align="C")


def _pdf_latin1(text: str) -> str:
    """Make a string safe for fpdf2's latin-1 core fonts.

    Control characters (NUL, \t, \r, …) are stripped — a stray one inside a
    core-font text stream corrupts the rendered report — and non-latin-1 code
    points are dropped, because ``fpdf.cell`` otherwise raises
    ``FPDFUnicodeEncodingException`` mid-download (HTTP 500; fix round #70).
    """
    return "".join(ch for ch in text if ord(ch) >= 32 and ord(ch) != 127).encode(
        "latin-1", "ignore"
    ).decode("latin-1")


def _pdf_text(value: Any) -> str:
    """Coerce a ``to_dict`` value into a flat, layout-safe PDF string.

    Deliberately NOT HTML/CSV ``_cell`` logic: a PDF has no formula engine, so
    the Excel quote-prefix defence does not apply.
    """
    if value is None:
        return ""
    if isinstance(value, datetime) and value.tzinfo is not None:
        # Report timestamps are UTC, same normalisation as the XLSX writer.
        value = value.replace(tzinfo=None)
    if isinstance(value, (dict, list)):
        text = json.dumps(value)
    else:
        text = str(value)
    return _pdf_latin1(text)


def _pdf_elide(pdf: _ReportPDF, text: str, max_w: float) -> str:
    """Truncate ``text`` with a trailing ``...`` so it fits one table cell."""
    if not text or pdf.get_string_width(text) <= max_w:
        return text
    while text and pdf.get_string_width(text + "...") > max_w:
        text = text[:-1]
    return text + "..."


def _pdf_iter(
    columns: list[str],
    rows: list[dict],
    *,
    title: str,
    scope: str,
    generated_at: datetime,
) -> Iterator[bytes]:
    """Build the whole PDF in memory (same shape as the XLSX writer).

    Layout: a title (resource + active scope), a generated-at line, then a
    bordered table whose header row repeats on every page break. Built with
    fpdf2 (issue #70) — no system libraries (wheels bundle the native deps),
    core fonts only. Headers are never elided: fpdf2 wraps cell text
    (``wrapmode="CHAR"`` splits long column keys), so a wide resource's
    headers stay readable; body cells keep the one-line elision for values
    that genuinely cannot fit a column.
    """
    pdf = _ReportPDF(orientation="L")
    pdf.alias_nb_pages()
    # Every string that reaches fpdf must be latin-1-safe: the scope line
    # echoes the user's q filter, whose characters can lie outside latin-1
    # (fpdf.cell would raise FPDFUnicodeEncodingException → HTTP 500; fix
    # round #70). Non-latin-1 characters are dropped, so ?q=日本語 echoes
    # as q=''. Same treatment for the title, which is derived from the URL
    # slug.
    title = _pdf_latin1(title)
    scope = _pdf_latin1(scope)
    pdf.set_title(f"{title} - {generated_at:%Y-%m-%d %H:%M} UTC")
    pdf.set_author("vf-cmdb")
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pdf.set_font("helvetica", "B", 14)
    pdf.cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", "", 9)
    pdf.cell(
        0,
        6,
        f"Generated at {generated_at:%Y-%m-%d %H:%M:%S} UTC · {scope}",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(4)

    col_w = pdf.epw / len(columns) if columns else pdf.epw
    table = Table(
        pdf,
        col_widths=([col_w] * len(columns)) or None,
        width=pdf.epw,
        line_height=5,
        text_align="LEFT",
        padding=1.5,
        headings_style=FontFace(emphasis="BOLD", fill_color=(229, 231, 235)),
        # CHAR wrapping: header keys like bitwarden_collection_ref are one
        # long token, so WORD wrapping could not break them and they used to
        # be hard-elided to "si…"-style 3-char stubs on wide resources (fix
        # round #70). Bodies are elided to one line before render, so CHAR
        # wrapping changes nothing for them.
        wrapmode="CHAR",
    )
    data_row = table.row()
    for c in columns:
        # Headers are NOT elided — fpdf2 wraps them instead (row height
        # grows), so every column stays readable even at ~30 columns.
        data_row.cell(_pdf_text(c))
    for row in rows:
        data_row = table.row()
        for c in columns:
            data_row.cell(_pdf_elide(pdf, _pdf_text(row.get(c)), col_w - 4))
    table.render()

    buf = io.BytesIO()
    pdf.output(buf)
    yield buf.getvalue()


@router.get("/exports/{slug}")
async def export_resource(
    slug: str,
    format: str = Query("csv", pattern="^(csv|pdf|xlsx)$"),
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
    if format == "pdf":
        # Issue #70 — a report, not a dump: the title names the resource and
        # the *actively applied* scope (filters the entity actually honours —
        # an ignored site_id on a site-less model is not reported as scope).
        applied = []
        if site_id is not None and "site_id" in columns:
            applied.append(f"site_id={site_id}")
        if rack_id is not None and "rack_id" in columns:
            applied.append(f"rack_id={rack_id}")
        if q.strip():
            applied.append(f"q={q.strip()!r}")
        return StreamingResponse(
            _pdf_iter(
                columns,
                rows,
                title=f"{slug.replace('-', ' ').title()} inventory",
                scope="Scope: " + (" · ".join(applied) if applied else "all rows"),
                generated_at=datetime.now(timezone.utc),
            ),
            media_type=_CONTENT_TYPES[format],
            headers={"Content-Disposition": disposition},
        )
    return StreamingResponse(
        _csv_iter(columns, rows)
        if format == "csv"
        else _xlsx_iter(columns, rows),
        media_type=_CONTENT_TYPES[format],
        headers={"Content-Disposition": disposition},
    )
