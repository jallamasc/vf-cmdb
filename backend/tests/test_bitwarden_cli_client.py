"""Phase 5 Task 34 — Bitwarden CLI client, tested against a mocked runner.
"""
from __future__ import annotations

import json
from unittest.mock import Mock, patch

import pytest

from app.bitwarden_cli_client import (
    BitwardenCLIClient,
    BitwardenCLIError,
    BitwardenCLINotConfigured,
    BitwardenItemNotFound,
    BitwardenVaultLocked,
    get_bitwarden_cli_client,
)


@pytest.fixture
def fake_runner():
    """Return a mock that records calls and returns configured outputs."""
    calls = []
    responses = {}

    def runner(args, input_data=None):
        calls.append((args, input_data))
        key = tuple(args)
        if key not in responses:
            raise RuntimeError(f"Unexpected call: {args}")
        stdout, stderr, exit_code = responses[key]
        if exit_code != 0:
            # Simulate the exact exceptions that _run_bw would raise
            if "Vault is locked" in stderr:
                raise BitwardenVaultLocked(
                    "Bitwarden vault is locked. Unlock it with `bw unlock` or set BW_SESSION."
                )
            if "Not found" in stderr or "No such" in stderr:
                raise BitwardenItemNotFound(f"Item not found: {stderr}")
            raise BitwardenCLIError(f"`bw` command failed: {stderr}")
        return stdout

    def set_response(args, stdout="", stderr="", exit_code=0):
        responses[tuple(args)] = (stdout, stderr, exit_code)

    runner.calls = calls
    runner.set_response = set_response
    return runner


def test_get_item_returns_normalized_dict(fake_runner):
    fake_runner.set_response(
        ["get", "item", "some-id"],
        json.dumps({
            "id": "item-123",
            "name": "My Server",
            "login": {"username": "admin", "password": "secret123"},
            "collectionIds": ["coll-1"],
        }),
    )
    client = BitwardenCLIClient(runner=fake_runner)
    result = client.get_item("some-id")
    assert result == {
        "id": "item-123",
        "name": "My Server",
        "username": "admin",
        "password": "secret123",
        "collectionIds": ["coll-1"],
    }
    assert fake_runner.calls == [(["get", "item", "some-id"], None)]


def test_get_item_without_login(fake_runner):
    fake_runner.set_response(
        ["get", "item", "item-456"],
        json.dumps({
            "id": "item-456",
            "name": "Secure Note",
            "login": {},
            "collectionIds": [],
        }),
    )
    client = BitwardenCLIClient(runner=fake_runner)
    result = client.get_item("item-456")
    assert result["username"] == ""
    assert result["password"] == ""


def test_get_item_raises_when_not_found(fake_runner):
    fake_runner.set_response(
        ["get", "item", "missing"],
        "",
        stderr="Not found.",
        exit_code=1,
    )
    client = BitwardenCLIClient(runner=fake_runner)
    with pytest.raises(BitwardenItemNotFound):
        client.get_item("missing")


def test_get_item_raises_when_vault_locked(fake_runner):
    fake_runner.set_response(
        ["get", "item", "anything"],
        "",
        stderr="Vault is locked.",
        exit_code=1,
    )
    client = BitwardenCLIClient(runner=fake_runner)
    with pytest.raises(BitwardenVaultLocked):
        client.get_item("anything")


def test_get_items_in_collection(fake_runner):
    fake_runner.set_response(
        ["list", "collections"],
        json.dumps([
            {"id": "coll-1", "name": "HQ-Servers"},
            {"id": "coll-2", "name": "HQ-Switches"},
        ]),
    )
    fake_runner.set_response(
        ["list", "items", "--collectionid", "coll-1"],
        json.dumps([
            {
                "id": "item-1",
                "name": "server1",
                "login": {"username": "root", "password": "pass1"},
                "collectionIds": ["coll-1"],
            },
            {
                "id": "item-2",
                "name": "server2",
                "login": {"username": "admin", "password": "pass2"},
                "collectionIds": ["coll-1"],
            },
        ]),
    )
    client = BitwardenCLIClient(runner=fake_runner)
    items = client.get_items_in_collection("HQ-Servers")
    assert len(items) == 2
    assert items[0]["name"] == "server1"
    assert items[1]["password"] == "pass2"


def test_get_items_in_collection_not_found(fake_runner):
    fake_runner.set_response(
        ["list", "collections"],
        json.dumps([]),
    )
    client = BitwardenCLIClient(runner=fake_runner)
    with pytest.raises(BitwardenItemNotFound):
        client.get_items_in_collection("NonExistent")


def test_get_bitwarden_cli_client_raises_when_bw_not_found():
    with patch("subprocess.run", side_effect=FileNotFoundError):
        with pytest.raises(BitwardenCLINotConfigured):
            get_bitwarden_cli_client()


def test_get_bitwarden_cli_client_caches():
    with patch("subprocess.run", return_value=Mock(stdout="2024.1.2")):
        client1 = get_bitwarden_cli_client()
        client2 = get_bitwarden_cli_client()
        assert client1 is client2