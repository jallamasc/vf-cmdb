"""Phase 5 Task 34 — unified Bitwarden credential resolver.

Given a database record that carries either a `bw_secret_id` (Secrets Manager)
or a `bitwarden_collection_ref` (CLI vault), fetch the corresponding
credential on demand, never storing or logging the secret.

Chooses the appropriate backend (Secrets Manager SDK vs `bw` CLI) based on
which reference is present. Graceful degradation with clear errors when the
required backend is missing/unconfigured/locked.
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app import bitwarden_client, bitwarden_cli_client, models
from app.bitwarden_cli_client import (
    BitwardenCLINotConfigured,
    BitwardenCLIError,
    BitwardenItemNotFound,
    BitwardenVaultLocked,
)
from app.bitwarden_client import BitwardenNotConfigured


class BitwardenResolverNotConfigured(RuntimeError):
    """Raised when neither Bitwarden backend is configured for this record."""


async def fetch_credential(
    session: AsyncSession, record: Any
) -> dict[str, Optional[str]]:
    """Fetch username and password for a record that has a Bitwarden reference.

    The record must have either a `bw_secret_id` attribute (Secrets Manager)
    or a `bitwarden_collection_ref` attribute (CLI vault). If both are present,
    `bw_secret_id` takes precedence.

    Returns a dict with keys "username" and "password". The username may be
    `None` if the backend does not provide one (e.g., a secret that is only a
    password). The password is always a string (empty string if not set).

    Raises:
        BitwardenResolverNotConfigured: No usable reference on the record.
        BitwardenNotConfigured: Secrets Manager is not configured.
        BitwardenCLINotConfigured: CLI is not installed or not logged in.
        BitwardenVaultLocked: CLI vault is locked.
        BitwardenItemNotFound: Referenced item/collection does not exist.
        BitwardenCLIError: Any other CLI failure.
    """
    # Prefer Secrets Manager reference if present
    if hasattr(record, "bw_secret_id") and record.bw_secret_id:
        try:
            client = bitwarden_client.get_secrets_client()
        except BitwardenNotConfigured:
            # Fall back to CLI? Not for secret_id; raise.
            raise
        secret = client.get_secret(record.bw_secret_id)
        # Secrets Manager secret key may contain username? Not guaranteed.
        # For generic_entities, username is stored in admin_username field.
        # We'll return empty username; caller can combine with record.admin_username.
        return {"username": None, "password": secret["value"]}

    if hasattr(record, "bitwarden_collection_ref") and record.bitwarden_collection_ref:
        try:
            client = bitwarden_cli_client.get_bitwarden_cli_client()
        except BitwardenCLINotConfigured:
            raise
        # For now, treat the collection reference as a collection name and
        # pick the first login item inside it.
        items = client.get_items_in_collection(record.bitwarden_collection_ref)
        if not items:
            raise BitwardenItemNotFound(
                f"Collection '{record.bitwarden_collection_ref}' contains no login items."
            )
        # Prefer an item that has a username; otherwise take the first.
        chosen = items[0]
        for item in items:
            if item.get("username"):
                chosen = item
                break
        return {
            "username": chosen.get("username") or None,
            "password": chosen.get("password") or "",
        }

    raise BitwardenResolverNotConfigured(
        "Record has neither bw_secret_id nor bitwarden_collection_ref."
    )