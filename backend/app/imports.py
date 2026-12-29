"""Bulk CSV/XLSX import engine.

Keyed by ENTITY_REGISTRY slug: column mapping (header → model field),
dry-run validation producing a per-row error report (missing required,
unknown column, naming/unique conflicts, type errors), then a transactional
apply that goes through `crud.create_item` so the naming engine, unique claims,
IP auto-sync and the audit changelog all behave exactly as a UI create.
A failed apply must write NOTHING (single transaction, rollback on error).

Preview/apply contract (#53, #62): for every uniqueness rule apply can refuse
a row for, preview runs the SAME predicate over the SAME values, so the
message the operator sees in preview is the message apply would raise:

* In-file duplicates — every column in ``unique_scoped_fields()`` is flagged
  in BOTH preview and apply with the identical text "Duplicate value for
  column '<key>' within this file" (#48); parent-scoped name fields are
  compared together with their parent FK (#54); non-unique columns may
  repeat freely.
* Case sensitivity (#62) — the columns the app layer enforces
  case-insensitively (unique-name fields via ``crud._validate_unique_name``
  and the global abbreviation/code registry via ``abbrev._conflict``) are
  ALSO compared case-insensitively within the file, so ``room var`` /
  ``Room Var`` under one floor is flagged in preview with the same in-file
  text apply raises, instead of previewing clean and dying at apply with a
  409 "already exists".
* Pre-existing rows (#62) — name, abbreviation/code and VLAN conflicts
  against rows ALREADY in the database surface the exact ``HTTPException``
  detail apply raises, because preview calls the same crud validators
  (``crud._validate_model`` / ``crud._validate_ipam``) that apply's
  ``crud.create_item`` calls. The slug columns of EntityTypeDef /
  FieldTypeDef are DB-unique (uq_entity_type_defs_slug,
  uq_field_type_defs_slug) with NO app-layer validator, so both preview
  and apply run the explicit ``_check_db_only_unique`` predicate and
  produce the identical 409 message — apply no longer surfaces a raw
  flush IntegrityError.

Guarantee: a file that previews clean applies without any uniqueness
refusal. Every preview error text is the text apply would raise for the
same row.
"""

from __future__ import annotations

import csv
import io
import ipaddress
import logging
import re
from typing import Any, TypedDict

from openpyxl import load_workbook
from sqlalchemy import inspect, select, Integer, String, Numeric, Boolean, DateTime, Date, Time, Float
from sqlalchemy.dialects.postgresql import INET, CIDR
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from . import abbrev, crud, models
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


def parse_csv(content: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse CSV bytes into a list of dicts, first row as headers.
    Returns (rows, duplicate_headers)."""
    # Assume UTF-8, fallback to latin-1
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    
    # Read first line to get headers
    buf = io.StringIO(text)
    csv_reader = csv.reader(buf)
    try:
        raw_headers = next(csv_reader)
    except StopIteration:
        # Empty file
        return [], []
    
    # Detect duplicate headers
    seen = {}
    duplicate_headers = []
    column_indices_to_keep = []  # indices of columns we will keep (first occurrence)
    cleaned_headers = []
    for i, h in enumerate(raw_headers):
        h_str = str(h).strip()
        if h_str in seen:
            duplicate_headers.append(h_str)
            # skip this column
            continue
        seen[h_str] = i
        column_indices_to_keep.append(i)
        cleaned_headers.append(h_str)
    
    # Prepare rows
    rows = []
    row_count = 0
    # Process the first row (already consumed)
    # We'll process rows from the csv_reader (starting from row 2)
    for row in csv_reader:
        row_count += 1
        if row_count > settings.import_max_rows:
            raise HTTPException(
                status_code=422,
                detail=f"File contains at least {row_count} rows, maximum allowed is {settings.import_max_rows}"
            )
        data = {}
        for i, col_idx in enumerate(column_indices_to_keep):
            if col_idx < len(row):
                value = row[col_idx]
                if isinstance(value, str):
                    value = value.strip()
                    if value == "":
                        value = None
                data[cleaned_headers[i]] = value
            else:
                data[cleaned_headers[i]] = None
        rows.append(data)
    
    # Check row count (including first row? Actually first row is headers, not counted)
    # row_count is number of data rows
    if row_count > settings.import_max_rows:
        raise HTTPException(
            status_code=422,
            detail=f"File contains {row_count} rows, maximum allowed is {settings.import_max_rows}"
        )
    return rows, duplicate_headers


def parse_xlsx(content: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse XLSX bytes into a list of dicts, first row as headers.
    Returns (rows, duplicate_headers)."""
    wb = load_workbook(filename=io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    
    # Read first row as headers
    raw_headers = []
    for cell in next(ws.iter_rows(min_row=1, max_row=1, values_only=True)):
        raw_headers.append(str(cell).strip() if cell is not None else "")
    
    # Detect duplicate headers
    seen = {}
    duplicate_headers = []
    column_indices_to_keep = []
    cleaned_headers = []
    for i, h in enumerate(raw_headers):
        h_str = h.strip()
        if h_str in seen:
            duplicate_headers.append(h_str)
            continue
        seen[h_str] = i
        column_indices_to_keep.append(i)
        cleaned_headers.append(h_str)
    
    # Row count guard (excluding header row)
    max_data_rows = ws.max_row - 1
    if max_data_rows > settings.import_max_rows:
        raise HTTPException(
            status_code=422,
            detail=f"File contains {max_data_rows} rows, maximum allowed is {settings.import_max_rows}"
        )
    
    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        data = {}
        for i, col_idx in enumerate(column_indices_to_keep):
            if col_idx < len(row):
                value = row[col_idx]
                if isinstance(value, str):
                    value = value.strip()
                    if value == "":
                        value = None
                data[cleaned_headers[i]] = value
            else:
                data[cleaned_headers[i]] = None
        rows.append(data)
    return rows, duplicate_headers


def parse_file(content: bytes, filename: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Dispatch based on file extension.
    Returns (rows, duplicate_headers)."""
    if filename.endswith(".csv"):
        return parse_csv(content)
    elif filename.endswith(".xlsx") or filename.endswith(".xls"):
        return parse_xlsx(content)
    else:
        raise ValueError("Unsupported file type. Must be .csv or .xlsx")


# ------------------------------------------------------------------------------
# Validation & error reporting
# ------------------------------------------------------------------------------


# Columns whose uniqueness the DB (or an app-layer check) enforces but that
# ``crud.UNIQUE_NAME_FIELDS`` / ``abbrev.ABBR_FIELDS`` do not already cover.
# Included in the intra-file duplicate check so preview and apply agree
# (issue #53): without them, a file repeating a DB-unique value previews as
# valid and then dies on apply with a different message (409 / IntegrityError).
# The value is the *scope* — the parent-FK column the uniqueness is scoped by,
# or None for table-wide. No DB constraint is touched here (issue #53 scope).
DB_UNIQUE_SCOPED: dict[type, dict[str, str | None]] = {
    models.Vlan: {"vlan_id": "site_id"},  # uq_vlan_site_vlanid + crud._validate_vlan_unique
    models.EntityTypeDef: {"slug": None},  # uq_entity_type_defs_slug
    models.FieldTypeDef: {"slug": None},  # uq_field_type_defs_slug
}


# Issue #62 — DB-unique columns that NO app-layer validator guards. The only
# thing that refuses a conflicting value is the database's unique index, so
# without an explicit check here a file repeating a value that already exists
# in the table previews clean and then dies on apply with a raw flush
# IntegrityError. Both preview and apply run ``_check_db_only_unique`` over
# these columns with the identical message. (Vlan.vlan_id is deliberately NOT
# listed: ``crud._validate_vlan_unique`` already covers it in both paths.)
DB_ONLY_UNIQUE_FIELDS: dict[type, dict[str, str | None]] = {
    models.EntityTypeDef: {"slug": None},  # uq_entity_type_defs_slug
    models.FieldTypeDef: {"slug": None},  # uq_field_type_defs_slug
}


def _case_insensitive_unique_columns(model) -> set[str]:
    """Columns whose uniqueness the app layer enforces CASE-INSENSITIVELY.

    Issue #62: the in-file duplicate comparison must mirror the sensitivity
    of the predicate apply actually runs, or a case-differing pair
    (``room var`` / ``Room Var`` under the same floor) previews clean and
    dies at apply. Two validators define this set:

      * ``crud._validate_unique_name`` — compares ``func.lower(column) ==
        value.lower()`` for the model's unique-name field.
      * ``abbrev._conflict`` — compares ``lower(abbreviation) ==
        value.lower()`` for the model's global abbreviation/code field.
    """
    columns: set[str] = set()
    name_entry = crud.UNIQUE_NAME_FIELDS.get(model)
    if name_entry is not None:
        columns.add(name_entry[0])
    abbr_field = abbrev.ABBR_FIELDS.get(model)
    if abbr_field is not None:
        columns.add(abbr_field)
    return columns


async def _check_db_only_unique(
    session: AsyncSession, model, payload: dict[str, Any], row_index: int
) -> RowError | None:
    """Explicit pre-check for the DB-only-unique columns (issue #62).

    Mirrors the case-sensitivity of the underlying unique index (these slug
    columns are plain String + UniqueConstraint → case-sensitive). Raises
    nothing: returns a RowError both preview and apply turn into the same
    message, so the operator never sees a raw IntegrityError.
    """
    for key, parent_field in DB_ONLY_UNIQUE_FIELDS.get(model, {}).items():
        value = payload.get(key)
        if value is None:
            continue
        stmt = select(model).where(getattr(model, key) == value)
        if parent_field is not None:
            stmt = stmt.where(getattr(model, parent_field) == payload.get(parent_field))
        existing = (await session.execute(stmt)).scalars().first()
        if existing is not None:
            return RowError(
                row=row_index,
                field=key,
                message=(
                    f"'{value}' already exists. "
                    f"Please choose a different {key}."
                ),
            )
    return None


def unique_scoped_fields(model) -> dict[str, str | None]:
    """Column keys whose values the app layer actually enforces as unique.

    Only these columns are intra-file duplicate-checked; every other column
    may repeat freely across rows (issue #48 — e.g. a lookup table where
    every row carries the same ``case_enforcement`` is legitimate). The map
    reuses the predicates the unique-validation paths themselves use — no
    new rule is invented here:
      * ``crud.UNIQUE_NAME_FIELDS`` — the unique-name validation path
        (case-insensitive duplicate-name rejection). The value is the parent
        FK column the name is scoped by, or None for table-wide (issue #54:
        a parent-scoped name field is NOT file-wide unique — two rows with
        the same ``name`` under different parents are legitimate).
      * ``abbrev.ABBR_FIELDS`` — the global abbreviation-registry path
        (always table-wide).
      * ``DB_UNIQUE_SCOPED`` above — DB-unique columns so preview and apply
        agree (issue #53).
      * ``EntityFieldDef.unique_scope != "none"`` — the unique-claims path
        (ADR-002 §4, ``crud._validate_generic_entity``). It only ever names
        GenericEntity attribute keys, which are never import columns, so it
        contributes no entries to this column-keyed set.

    Returns ``{column_key: parent_fk_column_or_None}``.
    """
    scoped: dict[str, str | None] = {}
    name_entry = crud.UNIQUE_NAME_FIELDS.get(model)
    if name_entry is not None:
        scoped[name_entry[0]] = name_entry[1]
    abbr_field = abbrev.ABBR_FIELDS.get(model)
    if abbr_field is not None:
        scoped.setdefault(abbr_field, None)
    scoped.update(DB_UNIQUE_SCOPED.get(model, {}))
    return scoped


def _in_file_seen_value(
    model, payload: dict[str, Any], key: str, parent_field: str | None
):
    """The value a duplicate check remembers for column ``key``.

    Parent-scoped columns (issue #54) are remembered as ``(parent, value)``
    so two rows sharing a value under different parents are NOT duplicates,
    mirroring the scope of the underlying DB/app uniqueness rule.

    Columns whose uniqueness apply enforces case-insensitively (issue #62 —
    ``crud._validate_unique_name``'s name field, ``abbrev._conflict``'s
    abbreviation/code field) are remembered lowercased, so ``room var`` /
    ``Room Var`` under the same parent collide here exactly as they collide
    in ``create_item`` on apply. Every other column is compared exactly as
    typed, mirroring the case-sensitivity of the DB unique indexes.
    """
    value = payload.get(key)
    if value is not None and key in _case_insensitive_unique_columns(model):
        value = str(value).strip().lower()
    if parent_field is None:
        return value
    return (payload.get(parent_field), value)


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
            return None, "Must be an integer"
    if isinstance(col_type, (Float, Numeric)):
        try:
            return float(value), None
        except (ValueError, TypeError):
            return None, "Must be a number"
    if isinstance(col_type, (Boolean,)):
        if isinstance(value, str):
            lower = value.lower()
            if lower in ("true", "yes", "1"):
                return True, None
            if lower in ("false", "no", "0"):
                return False, None
            return None, "Must be true/false"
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
            return None, "Invalid IP address/network"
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
        logger.debug("Header %s value present (type: %s)", header, type(payload.get(key)).__name__)
    
    # Skip further validation if there are conversion errors
    if errors:
        return errors
    
    # Check intra-batch duplicates — unique-scoped fields only (#48):
    # non-unique columns legitimately repeat across rows. Parent-scoped
    # columns are compared together with their parent FK (#54). Case
    # sensitivity mirrors the predicate apply runs (#62).
    unique_scopes = unique_scoped_fields(model)
    for key, value in payload.items():
        if value is None or key not in unique_scopes:
            continue
        seen_val = _in_file_seen_value(model, payload, key, unique_scopes[key])
        if key not in seen_unique:
            seen_unique[key] = set()
        if seen_val in seen_unique[key]:
            errors.append(RowError(
                row=row_index,
                field=key,
                message=f"Duplicate value for column '{key}' within this file",
            ))
        else:
            seen_unique[key].add(seen_val)

    # DB-only-unique columns (#62): a value that already exists in the
    # database would otherwise preview clean and die on apply with a raw
    # IntegrityError. Same message on both paths.
    db_only = await _check_db_only_unique(session, model, payload, row_index)
    if db_only is not None:
        errors.append(db_only)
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
        raw_rows, duplicate_headers = parse_file(content, filename)
    except HTTPException:
        raise
    except Exception as e:
        raise ValueError(f"Failed to parse file: {e}")

    # Row count guard
    if len(raw_rows) > settings.import_max_rows:
        raise HTTPException(
            status_code=422,
            detail=f"File contains {len(raw_rows)} rows, maximum allowed is {settings.import_max_rows}"
        )

    if not raw_rows:
        return {"total_rows": 0, "valid_rows": 0, "errors": [], "rows": [], "duplicate_columns": []}
    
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
        "duplicate_columns": duplicate_headers,
        "rows": rows_results,
        "errors": all_errors,
        "summary": {
            "total": len(raw_rows),
            "valid": valid_rows,
            "invalid": len(raw_rows) - valid_rows,
            "unknown_columns": len(unknown_headers),
            "duplicate_columns": len(duplicate_headers),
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
    raw_rows, duplicate_headers = parse_file(content, filename)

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
    if duplicate_headers:
        logger.warning("Duplicate columns ignored (first occurrence kept): %s", duplicate_headers)
    
    imported = 0
    errors = []
    seen_unique = {}
    # Intra-file duplicate checking is restricted to unique-scoped fields
    # (#48) — non-unique columns legitimately repeat across rows. The map
    # also covers DB-unique columns (#53, so apply's rejection message is
    # the same one preview showed) and is parent-aware (#54).
    unique_scopes = unique_scoped_fields(model)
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
        # Check intra-batch duplicates — unique-scoped fields only (#48),
        # parent-aware (#54), covering DB-unique columns (#53). Case
        # sensitivity mirrors the predicate create_item runs (#62).
        for key, value in payload.items():
            if value is None or key not in unique_scopes:
                continue
            seen_val = _in_file_seen_value(model, payload, key, unique_scopes[key])
            if key not in seen_unique:
                seen_unique[key] = set()
            if seen_val in seen_unique[key]:
                err = f"Duplicate value for column '{key}' within this file"
                errors.append(RowError(
                    row=row_num,
                    field=key,
                    message=err,
                ))
                raise HTTPException(status_code=422, detail=err)
            seen_unique[key].add(seen_val)
        # DB-only-unique columns (#62): refuse here, with the SAME message
        # preview showed, instead of letting the flush raise a raw
        # IntegrityError after create_item's validators passed.
        db_only = await _check_db_only_unique(session, model, payload, row_num)
        if db_only is not None:
            errors.append(db_only)
            raise HTTPException(status_code=409, detail=db_only["message"])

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