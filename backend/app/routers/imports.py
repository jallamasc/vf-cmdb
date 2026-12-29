"""Bulk CSV/XLSX import endpoints."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from .. import imports as import_engine
from ..database import get_session
from ..registry import ENTITY_REGISTRY

logger = logging.getLogger(__name__)

router = APIRouter(tags=["import"])


def _model_or_404(slug: str):
    model = ENTITY_REGISTRY.get(slug)
    if model is None:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{slug}'")
    return model


@router.post("/imports/{slug}/preview")
async def preview_import(
    slug: str,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Dry-run validation of a CSV/XLSX import file.
    
    Returns column mapping, per-row errors, and a summary.
    """
    _model_or_404(slug)  # just to validate slug
    content = await file.read()
    try:
        result = await import_engine.preview_import(session, slug, content, file.filename)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result


@router.post("/imports/{slug}/apply")
async def apply_import(
    slug: str,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Apply the import transactionally.
    
    If any row fails, the entire transaction is rolled back and no rows are written.
    Returns counts of imported rows and any errors that caused the rollback.
    """
    _model_or_404(slug)
    content = await file.read()
    # We'll run in a transaction; the engine's apply_import expects a transaction.
    # We'll start one here and commit only if all rows succeed.
    try:
        async with session.begin():
            result = await import_engine.apply_import(session, slug, content, file.filename)
        # If we reach here, transaction committed
        return result
    except HTTPException:
        raise
    except Exception as e:
        # Session will rollback automatically
        logger.exception("Import failed")
        raise HTTPException(status_code=400, detail=f"Import failed: {e}")