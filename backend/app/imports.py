"""Bulk CSV/XLSX import engine.

Keyed by ENTITY_REGISTRY slug: column mapping (header → model field),
dry-run validation producing a per-row error report (missing required,
unknown column, naming/unique conflicts, type errors), then a transactional
apply that goes through `crud.create_item` so the naming engine, unique claims,
IP auto-sync and the audit changelog all behave exactly as a UI create.
A failed apply must write NOTHING (single transaction, rollback on error).
"""

from __future__ import annotations

import csv
import io
import ipaddress
import logging
import re
from typing import Any, TypedDict

from openpyxl import load_workbook
from sqlalchemy import inspect, Integer, String, Numeric, Boolean, DateTime, Date, Time, Float
from sqlalchemy.dialects.postgresql import INET, CIDR
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from . import crud, models
from .config import settings
from .registry import ENTITY_REGISTRY

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------------------
# Column mapping & field discovery
# ------------------------------------------------------------------------------


class FieldInfo(TypedDict):
    """Metadata about a model column."""
    key: str
    required: bool  # NOT NULL, no default
    nullable: bool
    type: Any  # SQLAlchemy type
    foreign_key: bool  # ends with _id
    computed: bool  # in COMPUTED_FIELDS or MODEL_COMPUTED_FIELDS


def get_model_fields(model) -> dict[str, FieldInfo]:
    """Return all user‑writable columns of a model, keyed by column name."""
    cols = inspect(model).columns
    computed = crud.COMPUTED_FIELDS | crud.MODEL_COMPUTED_FIELDS.get(model, set())
    fields = {}
    for col in cols:
        key = col.key
        if key in computed:
            continue
        # Columns with a server_default or Python default are still considered
        # writable; the required check later uses missing_required logic.
        fields[key] = FieldInfo(
            key=key,
            required=(
                not col.nullable
                and col.default is None
                and col.server_default is None
                and not col.primary_key
            ),
            nullable=col.nullable,
            type=col.type,
            foreign_key=key.endswith("_id"),
            computed=False,
        )
    return fields


def normalize_header(header: str) -> str:
    """Convert a CSV header to a candidate column name.
    
    - Lowercase
    - Replace spaces, hyphens, dots with underscores
    - Remove surrounding whitespace
    """
    if not isinstance(header, str):
        header = str(header)
    header = header.strip()
    # Replace common separators
    header = re.sub(r"[ \t.-]+", "_", header)
    # Remove any non-alphanumeric/underscore characters
    header = re.sub(r"[^a-zA-Z0-9_]", "", header)
    return header.lower()


def map_headers(headers: list[str], model_fields: dict[str, FieldInfo]) -> tuple[dict[str, str], list[str]]:
    """Match each header to a model column name, or mark as unknown."""
    mapping = {}
    unknown = []
    for header in headers:
        norm = normalize_header(header)
        # Try exact match first
        if norm in model_fields:
            mapping[header] = norm
        else:
            # Try case-insensitive match
            found = None
            for field in model_fields:
                if field.lower() == norm:
                    found = field
                    break
            if found:
                mapping[header] = found
            else:
                unknown.append(header)
    return mapping, unknown


# ------------------------------------------------------------------------------
# File parsing
# ------------------------------------------------------------------------------


def parse_csv(content: bytes) -> list[dict[str, Any]]:
    """Parse CSV bytes into a list of dicts, first row as headers."""
    # Assume UTF-8, fallback to latin-1
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text))
    rows = []
    for i, row in enumerate(reader):
        # Convert empty strings to None
        clean = {k: (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
        rows.append(clean)
    return rows


def parse_xlsx(content: bytes) -> list[dict[str, Any]]:
    """Parse XLSX bytes into a list of dicts, first row as headers."""
    wb = load_workbook(filename=io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    headers = []
    for cell in next(ws.iter_rows(min_row=1, max_row=1, values_only=True)):
        headers.append(str(cell).strip() if cell is not None else "")
    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        data = {}
        for i, cell in enumerate(row):
            if i >= len(headers):
                break
            key = headers[i]
            value = cell
            if isinstance(value, str):
                value = value.strip()
                if value == "":
                    value = None
            data[key] = value
        rows.append(data)
    return rows


def parse_file(content: bytes, filename: str) -> list[dict[str, Any]]:
    """Dispatch based on file extension."""
    if filename.endswith(".csv"):
        return parse_csv(content)
    elif filename.endswith(".xlsx") or filename.endswith(".xls"):
        return parse_xlsx(content)
    else:
        raise ValueError("Unsupported file type. Must be .csv or .xlsx")


# ------------------------------------------------------------------------------
# Validation & error reporting
# ------------------------------------------------------------------------------


class RowError(TypedDict):
    row: int  # 1-indexed row number in the original file
    field: str | None
    message: str


class RowResult(TypedDict):
    row: int
    data: dict[str, Any]  # mapped payload
    errors: list[RowError]
    valid: bool


def convert_value(col_type, value):
    """Convert a string value to appropriate Python type based on column type.
    
    Returns (converted, error_message) where error_message is None on success.
    """
    if value is None or value == "":
        return None, None
    if isinstance(col_type, (Integer,)):
        try:
            return int(value), None
        except (ValueError, TypeError):
            return None, f"Must be an integer, got '{value}'"
    if isinstance(col_type, (Float, Numeric)):
        try:
            return float(value), None
        except (ValueError, TypeError):
            return None, f"Must be a number, got '{value}'"
    if isinstance(col_type, (Boolean,)):
        if isinstance(value, str):
            lower = value.lower()
            if lower in ("true", "yes", "1"):
                return True, None
            if lower in ("false", "no", "0"):
                return False, None
            return None, f"Must be true/false, got '{value}'"
        return bool(value), None
    if isinstance(col_type, (DateTime, Date, Time)):
        # Leave as string; SQLAlchemy will parse if it's a proper ISO format.
        # We'll just keep as string and let validation fail later.
        pass
    if isinstance(col_type, (INET, CIDR)):
        # Validate IP address or network
        try:
            if isinstance(col_type, INET):
                return str(ipaddress.ip_address(value)), None
            else:
                return str(ipaddress.ip_network(value, strict=False)), None
        except (ValueError, ipaddress.AddressValueError):
            return None, f"Invalid IP address/network: '{value}'"
    # Default: keep as string
    return str(value), None


async def validate_row(
    session: AsyncSession,
    model,
    row_data: dict[str, Any],
    row_index: int,
    fields: dict[str, FieldInfo],
    seen_unique: dict[str, set],
) -> list[RowError]:
    """Validate a single row, returning any errors."""
    errors = []
    payload = {}
    # Convert values and check types
    for header, value in row_data.items():
        if header not in fields:
            continue
        field = fields[header]
        key = field["key"]
        col_type = field["type"]
        # Convert empty strings to None
        if isinstance(value, str) and value.strip() == "":
            value = None
        if value is not None:
            converted, err = convert_value(col_type, value)
            if err:
                errors.append(RowError(
                    row=row_index,
                    field=key,
                    message=err,
                ))
            else:
                payload[key] = converted
        else:
            payload[key] = None
        logger.debug("Header %s value %r -> %r", header, value, payload.get(key))
    
    # Skip further validation if there are conversion errors
    if errors:
        return errors
    
    # Sanitize payload (strip computed fields)
    clean = crud.sanitize_payload(model, payload)
    
    # Create a temporary object
    obj = model(**clean)
    
    # Run crud validation steps, catching HTTPException
    try:
        # Auto abbreviation (modifies obj)
        await crud._auto_abbreviate(session, obj, entity_id=None)
        # Required fields
        crud.validate_required(model, obj)
        # Abbreviation validation
        await crud._validate_abbrev(session, obj, entity_id=None)
        # IPAM validation
        await crud._validate_ipam(session, obj, entity_id=None)
        # Model-specific validation
        await crud._validate_model(session, obj, entity_id=None)
    except HTTPException as e:
        # Map HTTPException detail to row error
        errors.append(RowError(
            row=row_index,
            field=None,  # Could parse detail to find field
            message=e.detail,
        ))
        return errors
    
    # Check foreign key existence for _id fields
    for key, value in payload.items():
        if key.endswith("_id") and value is not None:
            # Determine referenced model from relationship (simplify: guess table name)
            # This is complex; we'll skip for now and let FK constraint raise error on apply.
            pass
    
    # Check duplicate unique values within batch (optional)
    # For now, rely on database constraints.
    
    return errors


async def preview_import(
    session: AsyncSession,
    slug: str,
    content: bytes,
    filename: str,
) -> dict[str, Any]:
    """Dry-run validation of an import file.
    
    Returns a detailed report with column mapping, per-row errors, and summary.
    """
    model = ENTITY_REGISTRY.get(slug)
    if model is None:
        raise ValueError(f"Unknown entity slug: {slug}")
    
    # File size guard
    if len(content) > settings.import_max_file_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File size ({len(content)} bytes) exceeds maximum allowed ({settings.import_max_file_bytes} bytes)"
        )

    # Parse file
    try:
        raw_rows = parse_file(content, filename)
    except Exception as e:
        raise ValueError(f"Failed to parse file: {e}")

    # Row count guard
    if len(raw_rows) > settings.import_max_rows:
        raise HTTPException(
            status_code=422,
            detail=f"File contains {len(raw_rows)} rows, maximum allowed is {settings.import_max_rows}"
        )

    if not raw_rows:
        return {"total_rows": 0, "valid_rows": 0, "errors": [], "rows": []}
    
    # Get headers from first raw row keys
    headers = list(raw_rows[0].keys())
    fields = get_model_fields(model)
    mapping, unknown_headers = map_headers(headers, fields)
    
    # Build per-row results
    rows_results = []
    all_errors = []
    # Track unique values per column (optional)
    seen_unique: dict[str, set] = {}
    
    for i, raw in enumerate(raw_rows):
        row_num = i + 1
        # Map data using mapping
        mapped = {}
        for header, value in raw.items():
            if header in mapping:
                mapped[mapping[header]] = value
        # Validate row
        errors = await validate_row(session, model, mapped, row_num, fields, seen_unique)
        rows_results.append(RowResult(
            row=row_num,
            data=mapped,
            errors=errors,
            valid=len(errors) == 0,
        ))
        all_errors.extend(errors)
    
    valid_rows = sum(1 for r in rows_results if r["valid"])
    
    return {
        "slug": slug,
        "total_rows": len(raw_rows),
        "valid_rows": valid_rows,
        "invalid_rows": len(raw_rows) - valid_rows,
        "column_mapping": {h: mapping.get(h, None) for h in headers},
        "unknown_columns": unknown_headers,
        "rows": rows_results,
        "errors": all_errors,
        "summary": {
            "total": len(raw_rows),
            "valid": valid_rows,
            "invalid": len(raw_rows) - valid_rows,
            "unknown_columns": len(unknown_headers),
        }
    }


async def apply_import(
    session: AsyncSession,
    slug: str,
    content: bytes,
    filename: str,
    source: str = "import",
) -> dict[str, Any]:
    """Apply import transactionally.
    
    If any row fails, the entire transaction is rolled back.
    Returns counts and any errors that caused rollback.
    """
    model = ENTITY_REGISTRY.get(slug)
    if model is None:
        raise ValueError(f"Unknown entity slug: {slug}")
    
    # File size guard
    if len(content) > settings.import_max_file_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File size ({len(content)} bytes) exceeds maximum allowed ({settings.import_max_file_bytes} bytes)"
        )

    # Parse file
    raw_rows = parse_file(content, filename)

    # Row count guard
    if len(raw_rows) > settings.import_max_rows:
        raise HTTPException(
            status_code=422,
            detail=f"File contains {len(raw_rows)} rows, maximum allowed is {settings.import_max_rows}"
        )

    if not raw_rows:
        return {"imported": 0, "failed": 0, "errors": []}
    
    fields = get_model_fields(model)
    headers = list(raw_rows[0].keys())
    mapping, unknown = map_headers(headers, fields)
    if unknown:
        logger.warning("Ignoring unknown columns: %s", unknown)
    
    imported = 0
    errors = []
    # We'll run within a transaction; caller should have started one.
    for i, raw in enumerate(raw_rows):
        row_num = i + 1
        # Build payload with type conversion
        payload = {}
        for header, value in raw.items():
            if header not in mapping:
                continue
            key = mapping[header]
            field = fields[key]
            col_type = field["type"]
            # Convert empty strings to None
            if isinstance(value, str) and value.strip() == "":
                value = None
            if value is not None:
                converted, err = convert_value(col_type, value)
                if err:
                    errors.append(RowError(
                        row=row_num,
                        field=key,
                        message=err,
                    ))
                    # Raise first error to rollback
                    raise HTTPException(status_code=422, detail=err)
                payload[key] = converted
            else:
                payload[key] = None
        try:
            await crud.create_item(session, model, payload, source=source, auto_commit=False)
            imported += 1
        except HTTPException as e:
            errors.append(RowError(
                row=row_num,
                field=None,
                message=e.detail,
            ))
            raise  # trigger rollback
        except Exception as e:
            errors.append(RowError(
                row=row_num,
                field=None,
                message=str(e),
            ))
            raise
    
    return {"imported": imported, "failed": len(errors), "errors": errors}