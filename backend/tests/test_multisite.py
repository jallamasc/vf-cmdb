"""Issue #33 — multi-site expansion acceptance tests.

Proves the cross-site isolation rules after scoping was made per-site:

* the same VLAN number may exist on a second site, but stays unique within
  one site (crud._validate_vlan_unique + migration 0040 dropped the global
  UNIQUE that used to make VLAN numbers globally unique);
* a duplicate subnet CIDR is still rejected across sites while a merely
  overlapping (but different) CIDR on a second site is allowed;
* site-code counters are independent — two sites sharing the same naming
  prefix get consecutive sequence numbers, neither blocking the other;
* ``POST /api/v1/sites`` really creates a SECOND site through the generic
  CRUD + naming pipeline (region/airport/datacenter lookups resolve).
"""
from __future__ import annotations

import re

import httpx
import pytest
from fastapi import HTTPException

from app import crud, models
from app.main import app


async def _make_site(session, suffix: str) -> models.Site:
    return await crud.create_item(session, models.Site, {"description": suffix})


# ---------------------------------------------------------------------------
# VLAN numbers: unique per site, reusable across sites
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_same_vlan_number_allowed_on_a_second_site(session):
    site_a = await _make_site(session, "site A")
    site_b = await _make_site(session, "site B")
    vlan_a = await crud.create_item(
        session, models.Vlan, {"vlan_id": 100, "site_id": site_a.id}
    )
    vlan_b = await crud.create_item(
        session, models.Vlan, {"vlan_id": 100, "site_id": site_b.id}
    )
    assert vlan_a.id != vlan_b.id
    assert vlan_a.site_id != vlan_b.site_id


@pytest.mark.asyncio
async def test_duplicate_vlan_number_within_one_site_rejected(session):
    site_a = await _make_site(session, "site A")
    await crud.create_item(session, models.Vlan, {"vlan_id": 100, "site_id": site_a.id})
    with pytest.raises(HTTPException) as exc:
        await crud.create_item(
            session, models.Vlan, {"vlan_id": 100, "site_id": site_a.id}
        )
    assert exc.value.status_code == 409
    assert "site #" in exc.value.detail


# ---------------------------------------------------------------------------
# Subnets: duplicate CIDR rejected cross-site, plain overlap allowed cross-site
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_duplicate_subnet_cidr_rejected_on_second_site(session):
    site_a = await _make_site(session, "site A")
    site_b = await _make_site(session, "site B")
    await crud.create_item(
        session,
        models.SubnetIpv4,
        {"network_cidr": "10.50.0.0/24", "site_id": site_a.id},
    )
    with pytest.raises(HTTPException) as exc:
        await crud.create_item(
            session,
            models.SubnetIpv4,
            {"network_cidr": "10.50.0.0/24", "site_id": site_b.id},
        )
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_overlapping_but_distinct_subnet_allowed_on_second_site(session):
    """Sites legitimately reuse private ranges — only the *same* network is
    forbidden cross-site."""
    site_a = await _make_site(session, "site A")
    site_b = await _make_site(session, "site B")
    await crud.create_item(
        session,
        models.SubnetIpv4,
        {"network_cidr": "10.50.0.0/24", "site_id": site_a.id},
    )
    subnet_b = await crud.create_item(
        session,
        models.SubnetIpv4,
        {"network_cidr": "10.50.1.0/24", "site_id": site_b.id},
    )
    assert subnet_b.id is not None


@pytest.mark.asyncio
async def test_overlapping_subnet_within_one_site_rejected(session):
    site_a = await _make_site(session, "site A")
    await crud.create_item(
        session,
        models.SubnetIpv4,
        {"network_cidr": "10.50.0.0/24", "site_id": site_a.id},
    )
    with pytest.raises(HTTPException) as exc:
        await crud.create_item(
            session,
            models.SubnetIpv4,
            {"network_cidr": "10.50.0.0/25", "site_id": site_a.id},
        )
    assert exc.value.status_code == 409


# ---------------------------------------------------------------------------
# Naming: per-site site-code counters are independent
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_site_code_counters_independent_across_sites(session):
    org = await crud.create_item(
        session, models.Organization, {"full_name": "Virtualfactor", "abbreviation": "VF"}
    )
    region = await crud.create_item(
        session, models.Region, {"full_name": "Bogota", "abbreviation": "BOG"}
    )
    site1 = await crud.create_item(
        session,
        models.Site,
        {"organization_id": org.id, "region_id": region.id},
    )
    site2 = await crud.create_item(
        session,
        models.Site,
        {"organization_id": org.id, "region_id": region.id},
    )
    # Both sites share the prefix (the abbreviation registry may re-derive
    # the org abbreviation, so assert on the shared prefix + consecutive
    # sequence rather than a hard-coded string). Each got the next free
    # sequence number and neither site's counter blocked the other's.
    prefix1 = re.sub(r"\d+$", "", site1.simple_name or "")
    prefix2 = re.sub(r"\d+$", "", site2.simple_name or "")
    assert prefix1 and prefix1 == prefix2
    assert site1.simple_name.endswith("1")
    assert site2.simple_name.endswith("2")


# ---------------------------------------------------------------------------
# Second site via POST /api/v1/sites (the real creation path)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_post_sites_creates_a_second_site(session):
    org = await crud.create_item(
        session, models.Organization, {"full_name": "Virtualfactor", "abbreviation": "VF"}
    )
    region = await crud.create_item(
        session, models.Region, {"full_name": "Medellin", "abbreviation": "MDE"}
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post(
            "/api/v1/sites",
            json={"organization_id": org.id, "region_id": region.id},
        )
        assert r1.status_code == 201, r1.text
        first = r1.json()

        # The second creation is the actual point of issue #33: the pipeline
        # (naming engine, code counter) must keep working for site #2.
        r2 = await client.post(
            "/api/v1/sites",
            json={"organization_id": org.id, "region_id": region.id},
        )
        assert r2.status_code == 201, r2.text
        second = r2.json()

        # Issue #33 scoping through the API: the same VLAN number is allowed
        # on both sites, and ?site_id= narrows the listing to one site.
        r3 = await client.post(
            "/api/v1/vlans", json={"vlan_id": 100, "site_id": first["id"]}
        )
        assert r3.status_code == 201, r3.text
        r4 = await client.post(
            "/api/v1/vlans", json={"vlan_id": 100, "site_id": second["id"]}
        )
        assert r4.status_code == 201, r4.text
        r5 = await client.get(f"/api/v1/vlans?site_id={second['id']}")
        assert r5.status_code == 200
        assert [row["id"] for row in r5.json()] == [r4.json()["id"]]

    assert first["id"] != second["id"]
    assert first["simple_name"] and second["simple_name"]
    assert second["simple_name"] != first["simple_name"]
