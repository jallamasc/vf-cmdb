"""Phase 5 Task 34 — Bitwarden credential resolver unit tests.
"""
from __future__ import annotations

import pytest
from unittest.mock import Mock

from app import bitwarden_client, bitwarden_cli_client, bitwarden_resolver
from app.bitwarden_resolver import (
    BitwardenResolverNotConfigured,
    fetch_credential,
)


class FakeSecretsClient:
    def __init__(self):
        self.secrets = {}
        self.calls = []

    def get_secret(self, secret_id):
        self.calls.append(("get_secret", secret_id))
        return self.secrets[secret_id]


class FakeCLIClient:
    def __init__(self):
        self.collections = {}
        self.calls = []

    def get_items_in_collection(self, collection_name):
        self.calls.append(("get_items_in_collection", collection_name))
        return self.collections.get(collection_name, [])


@pytest.fixture
def fake_secrets(monkeypatch):
    fake = FakeSecretsClient()
    monkeypatch.setattr(bitwarden_client, "get_secrets_client", lambda: fake)
    return fake


@pytest.fixture
def fake_cli(monkeypatch):
    fake = FakeCLIClient()
    monkeypatch.setattr(bitwarden_cli_client, "get_bitwarden_cli_client", lambda: fake)
    return fake


async def test_fetch_credential_with_bw_secret_id(fake_secrets):
    """Records with bw_secret_id use Secrets Manager."""
    fake_secrets.secrets["secret-42"] = {"value": "password123"}
    record = Mock(bw_secret_id="secret-42", bitwarden_collection_ref=None)
    result = await fetch_credential(None, record)
    assert result == {"username": None, "password": "password123"}
    assert fake_secrets.calls == [("get_secret", "secret-42")]


async def test_fetch_credential_with_collection_ref(fake_cli):
    """Records with bitwarden_collection_ref use CLI."""
    fake_cli.collections["HQ-Servers"] = [
        {"username": "admin", "password": "secret1"},
        {"username": "root", "password": "secret2"},
    ]
    record = Mock(bw_secret_id=None, bitwarden_collection_ref="HQ-Servers")
    result = await fetch_credential(None, record)
    # Should pick first item with a username (admin)
    assert result == {"username": "admin", "password": "secret1"}
    assert fake_cli.calls == [("get_items_in_collection", "HQ-Servers")]


async def test_fetch_credential_prefers_bw_secret_id(fake_secrets, fake_cli):
    """If both references present, bw_secret_id wins."""
    fake_secrets.secrets["secret-99"] = {"value": "pw99"}
    record = Mock(bw_secret_id="secret-99", bitwarden_collection_ref="HQ-Servers")
    result = await fetch_credential(None, record)
    assert result["password"] == "pw99"
    assert fake_secrets.calls == [("get_secret", "secret-99")]
    assert fake_cli.calls == []


async def test_fetch_credential_no_reference():
    """Raise BitwardenResolverNotConfigured when no reference."""
    record = Mock(bw_secret_id=None, bitwarden_collection_ref=None)
    with pytest.raises(BitwardenResolverNotConfigured):
        await fetch_credential(None, record)


async def test_fetch_credential_empty_collection_ref(fake_cli):
    """Empty collection ref is treated as missing."""
    fake_cli.collections[""] = []
    record = Mock(bw_secret_id=None, bitwarden_collection_ref="")
    with pytest.raises(BitwardenResolverNotConfigured):
        await fetch_credential(None, record)


async def test_fetch_credential_collection_no_login_items(fake_cli):
    """Raise BitwardenItemNotFound when collection exists but has no logins."""
    fake_cli.collections["Empty"] = []
    record = Mock(bw_secret_id=None, bitwarden_collection_ref="Empty")
    with pytest.raises(bitwarden_cli_client.BitwardenItemNotFound):
        await fetch_credential(None, record)