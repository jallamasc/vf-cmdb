"""Phase 5 Task 34 — Bitwarden CLI (`bw`) credential resolver.

Wraps the `bw` command‑line tool to fetch a referenced credential on demand,
never storing or logging the secret, never persisting it in the DB.

Authenticates via an existing Bitwarden CLI session (either a `BW_SESSION`
environment variable or a previously unlocked vault). The CLI must be
installed and logged in (`bw login`) before this wrapper can be used.

Supports fetching a login item by id, name, or collection reference.
Explicit operator‑triggered flows only; graceful degradation with clear
errors when `bw` is missing/unconfigured/locked or the vault is locked.
"""
from __future__ import annotations

import json
import subprocess
from typing import Any, Optional

from app.config import settings


class BitwardenCLINotConfigured(RuntimeError):
    """Raised when `bw` CLI is not installed or `BW_SESSION` is missing and
    vault is locked. vf‑cmdb runs fine without Bitwarden CLI configured —
    credential‑fetch features simply aren't available until this is resolved."""


class BitwardenVaultLocked(RuntimeError):
    """Raised when the vault is locked and no valid `BW_SESSION` is present."""


class BitwardenItemNotFound(RuntimeError):
    """Raised when the referenced item does not exist."""


class BitwardenCLIError(RuntimeError):
    """Raised for any other `bw` CLI error (exit code ≠0, malformed output)."""


def _run_bw(args: list[str], input_data: Optional[str] = None) -> str:
    """Run `bw` with the given arguments and return stdout.

    Raises `BitwardenCLINotConfigured` if `bw` is not installed or cannot be
    executed. Raises `BitwardenCLIError` on non‑zero exit code.
    """
    cmd = ["bw"] + args
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            input=input_data,
            timeout=10,
            check=True,
        )
        return result.stdout.strip()
    except FileNotFoundError:
        raise BitwardenCLINotConfigured(
            "Bitwarden CLI (`bw`) is not installed or not in PATH."
        )
    except subprocess.TimeoutExpired:
        raise BitwardenCLIError("`bw` command timed out.")
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.strip()
        # Detect common error conditions
        if "Vault is locked" in stderr:
            raise BitwardenVaultLocked(
                "Bitwarden vault is locked. Unlock it with `bw unlock` or set BW_SESSION."
            )
        if "Not found" in stderr or "No such" in stderr:
            raise BitwardenItemNotFound(f"Item not found: {stderr}")
        raise BitwardenCLIError(f"`bw` command failed: {stderr}")


class BitwardenCLIClient:
    """Thin wrapper around the `bw` CLI for fetching login items.

    A pre‑built `bw` command runner can be injected via `runner=` (bypassing
    the real `subprocess.run` entirely) — this is how tests exercise this
    wrapper against a mock instead of the real Bitwarden vault.
    """

    def __init__(self, runner=None):
        self._runner = runner if runner is not None else _run_bw

    def get_item(self, item_id_or_name: str) -> dict[str, Any]:
        """Fetch a login item by its id or name.

        Returns a dict with at least:
            - "id": the Bitwarden item id
            - "name": the item's display name
            - "username": login username (may be empty)
            - "password": login password (may be empty)
            - "collectionIds": list of collection ids the item belongs to

        Raises `BitwardenItemNotFound` if no matching item exists,
        `BitwardenVaultLocked` if the vault is locked, and `BitwardenCLIError`
        for any other CLI failure.
        """
        # First try to get by id (if it looks like a UUID)
        # `bw get item` works with ids, names, or even fuzzy search.
        try:
            output = self._runner(["get", "item", item_id_or_name])
        except BitwardenItemNotFound:
            # Maybe it's a collection name; try `bw list items --collectionid`?
            # For now, treat as not found.
            raise
        data = json.loads(output)
        # Normalize to a common shape
        return {
            "id": data["id"],
            "name": data.get("name", ""),
            "username": data.get("login", {}).get("username", ""),
            "password": data.get("login", {}).get("password", ""),
            "collectionIds": data.get("collectionIds", []),
        }

    def get_items_in_collection(self, collection_name: str) -> list[dict[str, Any]]:
        """List all login items belonging to a collection (by name).

        Returns a list of item dicts (same shape as `get_item`).
        """
        # First get collection id by name
        collections = self._runner(["list", "collections"])
        coll_list = json.loads(collections)
        target = None
        for coll in coll_list:
            if coll.get("name") == collection_name:
                target = coll
                break
        if target is None:
            raise BitwardenItemNotFound(f"Collection '{collection_name}' not found.")
        # List items in that collection
        items = self._runner(["list", "items", "--collectionid", target["id"]])
        item_list = json.loads(items)
        result = []
        for item in item_list:
            result.append({
                "id": item["id"],
                "name": item.get("name", ""),
                "username": item.get("login", {}).get("username", ""),
                "password": item.get("login", {}).get("password", ""),
                "collectionIds": item.get("collectionIds", []),
            })
        return result


# Cached client instance
_bitwarden_cli_client: Optional[BitwardenCLIClient] = None


def get_bitwarden_cli_client() -> BitwardenCLIClient:
    """Shared `BitwardenCLIClient`, built once per process.

    Raises `BitwardenCLINotConfigured` if `bw` is not available.
    """
    global _bitwarden_cli_client
    if _bitwarden_cli_client is None:
        # Quick health check: try `bw --version`
        try:
            subprocess.run(["bw", "--version"], capture_output=True, check=True)
        except FileNotFoundError:
            raise BitwardenCLINotConfigured(
                "Bitwarden CLI (`bw`) is not installed or not in PATH."
            )
        _bitwarden_cli_client = BitwardenCLIClient()
    return _bitwarden_cli_client