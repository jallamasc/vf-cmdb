"""Issue #24 slice B — provision API: boot resolution, rendering, route
ordering and the 0041 migration round-trip.

ADR-003 §4/§5 + the owner's decisions: the MAC lives as a generic-entity
attribute (``entity_field_defs`` text field) — never a kernel column — and
the boot URL never assumes a port.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import crud, models, provision
from app.main import app

MAC = "AA:BB:CC:DD:EE:FF"
MAC_LOWER = "aa:bb:cc:dd:ee:ff"


async def _make_claimed_host(session, mac=MAC, enabled=True):
    """An Entity_Type_Def + Generic_Entity with a MAC Address attribute plus
    its enabled netboot_configs claim — the whole known-host path."""
    et = await crud.create_item(
        session, models.EntityTypeDef, {"slug": "netboot-host", "label": "Netboot Host"}
    )
    entity = await crud.create_item(
        session,
        models.GenericEntity,
        {"entity_type_id": et.id, "attributes": {"mac_address": mac}},
    )
    config = models.NetbootConfig(
        device_type=provision.GENERIC_ENTITY_DEVICE_TYPE,
        device_id=entity.id,
        claimed_mac=provision.normalize_mac(mac),
        os_profile="ubuntu-24.04",
        menu_entry="Ubuntu 24.04 autoinstall",
        enabled=enabled,
    )
    session.add(config)
    await session.commit()
    return et, entity, config


# ---------------------------------------------------------------------------
# Pure logic: resolution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_known_mac_resolves_and_renders_chain(session):
    _et, _entity, _config = await _make_claimed_host(session)
    host = await provision.resolve_booting_host(session, MAC)
    assert host.known is True
    assert host.mac == MAC_LOWER
    assert host.os_profile == "ubuntu-24.04"
    script = provision.render_boot_script(host, base_url="http://cmdb.home.lan")
    assert script.startswith("#!ipxe")
    assert "set vf-os ubuntu-24.04" in script
    assert "${vf-base}/netboot/${vf-os}/kernel" in script
    # Known hosts must NOT get the stock fallback menu as their primary path.
    assert "unclaimed MAC" not in script


@pytest.mark.asyncio
async def test_mac_normalization_matches_claim_spelling(session):
    """A claim stored with hyphens matches a booting colon MAC (and vice
    versa) — the boot-time lookup normalizes both sides."""
    _et, _entity, _config = await _make_claimed_host(session, mac="AA-BB-CC-DD-EE-FF")
    host = await provision.resolve_booting_host(session, "aabb.ccdd.eeff")
    assert host.known is True


async def _make_typed_claim(session, mac=MAC, enabled=True, **server_kwargs):
    """A claim row exactly as POST /provision/claim creates it for a TYPED
    asset (physical server) — the case slice B3 fixes: no generic entity,
    no ``mac_address`` attribute anywhere."""
    server = models.PhysicalServer(
        theme_name=server_kwargs.pop("theme_name", "heimdall"),
        **server_kwargs,
    )
    session.add(server)
    await session.flush()
    config = models.NetbootConfig(
        device_type="physical_servers",
        device_id=server.id,
        claimed_mac=provision.normalize_mac(mac),
        os_profile="ubuntu-24.04",
        menu_entry="Ubuntu 24.04 autoinstall",
        enabled=enabled,
    )
    session.add(config)
    await session.commit()
    return server, config


@pytest.mark.asyncio
async def test_claimed_typed_asset_resolves_and_renders_chain(session):
    """THE defect slice B3 fixes: an operator claims a MAC for a physical
    server in the UI; the claim row exists, yet the old attribute-only
    lookup found nothing (typed assets have no generic-entity attribute)
    and the host fell through to the stock menu. The claim path must
    resolve it and render its chain."""
    server, _config = await _make_typed_claim(session)
    host = await provision.resolve_booting_host(session, MAC)
    assert host.known is True
    assert host.config.device_type == "physical_servers"
    assert host.config.device_id == server.id
    assert host.os_profile == "ubuntu-24.04"
    assert host.entity is None  # no generic entity behind this MAC at all
    script = provision.render_boot_script(host, base_url="http://cmdb.home.lan")
    assert "set vf-os ubuntu-24.04" in script
    assert f"# device     : physical_servers#{server.id} (heimdall)" in script
    assert "unclaimed MAC" not in script


@pytest.mark.asyncio
async def test_claimed_generic_entity_resolves_without_mac_attribute(session):
    """A claim bound to a generic entity resolves through the claim path
    alone — even when that entity carries NO ``mac_address`` attribute the
    old lookup depended on."""
    et = await crud.create_item(
        session, models.EntityTypeDef, {"slug": "nuc", "label": "NUC"}
    )
    entity = await crud.create_item(
        session, models.GenericEntity, {"entity_type_id": et.id, "attributes": {}}
    )
    config = models.NetbootConfig(
        device_type=provision.GENERIC_ENTITY_DEVICE_TYPE,
        device_id=entity.id,
        claimed_mac=MAC_LOWER,
        os_profile="debian-12",
        enabled=True,
    )
    session.add(config)
    await session.commit()
    host = await provision.resolve_booting_host(session, MAC)
    assert host.known is True
    assert host.entity is not None and host.entity.id == entity.id
    assert host.config.device_id == entity.id
    assert host.os_profile == "debian-12"


@pytest.mark.asyncio
async def test_disabled_typed_claim_falls_through_to_stock(session):
    """A DISABLED claim keeps its audit trail but must not boot the host as
    if claimed — stock netboot.xyz fallback, no hosted installer."""
    _server, _config = await _make_typed_claim(session, enabled=False)
    host = await provision.resolve_booting_host(session, MAC)
    assert host.known is False
    script = provision.render_boot_script(host, base_url="http://x")
    assert "unclaimed MAC" in script
    assert "kernel" not in script


@pytest.mark.asyncio
async def test_unclaimed_mac_with_generic_attribute_still_resolves_entity(session):
    """The attribute fallback is intact: a MAC present only as a generic
    attribute (no claim row at all) still resolves its entity — while the
    boot decision stays stock, because known requires an ENABLED claim."""
    et = await crud.create_item(
        session, models.EntityTypeDef, {"slug": "bare", "label": "Bare"}
    )
    entity = await crud.create_item(
        session,
        models.GenericEntity,
        {"entity_type_id": et.id, "attributes": {"mac_address": MAC}},
    )
    host = await provision.resolve_booting_host(session, MAC)
    assert host.entity is not None and host.entity.id == entity.id
    assert host.config is None
    assert host.known is False  # attribute alone never enables an installer
    assert "unclaimed MAC" in provision.render_boot_script(host, base_url="http://x")


@pytest.mark.asyncio
async def test_claim_wins_over_conflicting_attribute(session):
    """When a MAC is both claimed (physical server) and present as another
    device's generic attribute, the claim wins: the operator's explicit
    decision beats the inferred one."""
    _server, _config = await _make_typed_claim(session)
    et = await crud.create_item(
        session, models.EntityTypeDef, {"slug": "stale", "label": "Stale"}
    )
    stale = await crud.create_item(
        session,
        models.GenericEntity,
        {"entity_type_id": et.id, "attributes": {"mac_address": MAC}},
    )
    host = await provision.resolve_booting_host(session, MAC)
    assert host.known is True
    assert host.config.device_type == "physical_servers"
    assert host.config.device_type != provision.GENERIC_ENTITY_DEVICE_TYPE
    assert host.entity is None or host.entity.id != stale.id
    assert host.resolved_label == "heimdall"


@pytest.mark.asyncio
async def test_claim_mac_spelling_variants_all_resolve(session):
    """Case, ``-`` vs ``:`` and bare-hex spellings of a booting MAC all
    resolve to the SAME claim (the DB stores the claim normalized; the
    boot-time comparison normalizes the query side)."""
    _server, config = await _make_typed_claim(session, mac="AA-BB-CC-DD-EE-FF")
    for variant in (
        "AA:BB:CC:DD:EE:FF",
        "aa-bb-cc-dd-ee-ff",
        "aabbccddeeff",
        "AABB.CCDD.EEFF",
        " aA:Bb:cC:dD:eE:fF ",
    ):
        host = await provision.resolve_booting_host(session, variant)
        assert host.known is True, variant
        assert host.mac == MAC_LOWER
        assert host.config.id == config.id


@pytest.mark.asyncio
async def test_unknown_mac_gets_stock_fallback(session):
    _et, _entity, _config = await _make_claimed_host(session)
    host = await provision.resolve_booting_host(session, "11:22:33:44:55:66")
    assert host.known is False
    script = provision.render_boot_script(host, base_url="http://cmdb.home.lan")
    assert "unclaimed MAC 11:22:33:44:55:66" in script
    assert "/netboot/netboot.xyz/menu.ipxe" in script
    # The fallback must never carry a hosted installer.
    assert "kernel" not in script


@pytest.mark.asyncio
async def test_host_without_mac_attribute_is_unknown_not_a_crash(session):
    """A generic entity that simply has no mac_address attribute must not
    break resolution — it just never matches a booting MAC."""
    et = await crud.create_item(
        session, models.EntityTypeDef, {"slug": "monitor", "label": "Monitor"}
    )
    await crud.create_item(
        session, models.GenericEntity, {"entity_type_id": et.id, "attributes": {}}
    )
    host = await provision.resolve_booting_host(session, MAC)
    assert host.known is False
    assert host.entity is None
    # And the rendered script is the plain stock fallback, no exception.
    assert "unclaimed MAC" in provision.render_boot_script(host, base_url="http://x")


@pytest.mark.asyncio
async def test_disabled_claim_boots_the_fallback(session):
    _et, _entity, _config = await _make_claimed_host(session, enabled=False)
    host = await provision.resolve_booting_host(session, MAC)
    assert host.known is False
    assert "unclaimed MAC" in provision.render_boot_script(host, base_url="http://x")


@pytest.mark.asyncio
async def test_unparseable_or_missing_mac_is_unknown(session):
    for raw in (None, "", "not-a-mac", "aa:bb:cc:dd:ee"):
        host = await provision.resolve_booting_host(session, raw)
        assert host.known is False
        assert host.mac is None


def test_normalize_mac_spellings():
    assert provision.normalize_mac("AA-BB-CC-DD-EE-FF") == MAC_LOWER
    assert provision.normalize_mac("aabbccddeeff") == MAC_LOWER
    assert provision.normalize_mac(" aa:bb:cc:dd:ee:ff ") == MAC_LOWER
    assert provision.normalize_mac(None) is None


# ---------------------------------------------------------------------------
# Rendering decisions
# ---------------------------------------------------------------------------


def test_boot_base_never_appends_a_port():
    """Owner decision on ADR-003 open question (b): no port assumption —
    the base URL is used verbatim, trailing slashes stripped."""
    assert provision.boot_base_for("http://cmdb.home.lan/") == "http://cmdb.home.lan"
    assert provision.boot_base_for(None) == ""


# ---------------------------------------------------------------------------
# Route ordering + HTTP contract (the documented catch-all trap)
# ---------------------------------------------------------------------------


def test_boot_route_registered_before_generic_catchall():
    provision_idx = catchall_idx = None
    for i, route in enumerate(app.routes):
        path = getattr(route, "path", "")
        if path.endswith("/provision/boot"):
            provision_idx = i
        elif path.endswith("/{resource}/{item_id}"):
            catchall_idx = i
    assert provision_idx is not None, "provision/boot route not registered"
    assert catchall_idx is not None, "generic catch-all missing — app changed?"
    assert provision_idx < catchall_idx, (
        "GET /provision/boot is registered AFTER the generic "
        "'/{resource}/{item_id}' catch-all — the documented ordering trap; "
        "'provision' would be captured as a resource slug."
    )


@pytest.mark.asyncio
async def test_boot_endpoint_reachable_via_http_without_auth(session, monkeypatch):
    """A real HTTP GET returns the rendered script as text/plain with no
    Authorization header — the hard no-auth rule — and does not fall into
    the generic catch-all's 422. httpx AsyncClient + ASGITransport runs the
    app on THIS test's event loop (asyncpg pins connections to a loop), so
    the session fixture stays usable."""

    async def _override():
        yield session

    from app.database import get_session

    monkeypatch.setitem(app.dependency_overrides, get_session, _override)
    import httpx

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/v1/provision/boot", params={"mac": MAC})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    assert resp.text.startswith("#!ipxe")
    # No auth anywhere on the boot path.
    assert "www-authenticate" not in {k.lower() for k in resp.headers}


@pytest.mark.asyncio
async def test_boot_endpoint_direct_call_renders_known_chain(session):
    """Direct router-call twin of the HTTP test (same pattern the other
    router tests use): a claimed MAC yields the known-host chain."""
    await _make_claimed_host(session)

    class _FakeRequest:
        class _URL:
            scheme = "http"
            netloc = "cmdb.home.lan"

        url = _URL()

    from app.routers.provision import _boot_base

    assert _boot_base(_FakeRequest()) == "http://cmdb.home.lan"
    host = await provision.resolve_booting_host(session, MAC)
    script = provision.render_boot_script(host, base_url=_boot_base(_FakeRequest()))
    assert script.startswith("#!ipxe")
    assert "ubuntu-24.04" in script


# ---------------------------------------------------------------------------
# Migration 0041 — up/down round-trip against a scratch database
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_migration_0041_round_trip(monkeypatch):
    """alembic upgrade head → tables + constraints exist; downgrade one step
    (back to 0040) → tables gone. Runs the FULL chain from base on a scratch
    database, which also proves 0041 really chains from 0040."""
    import os

    import alembic.command
    import alembic.config
    import psycopg2

    from app.config import settings

    scratch_db = f"vfcmdb_test_24b_mig_{os.getpid()}"
    admin_dsn = (
        f"host={settings.postgres_host} port={settings.postgres_port} "
        f"user={settings.postgres_user} password={settings.postgres_password} dbname=postgres"
    )
    conn = psycopg2.connect(admin_dsn)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{scratch_db}"')
            cur.execute(f'CREATE DATABASE "{scratch_db}"')
    finally:
        conn.close()

    monkeypatch.setattr(settings, "postgres_db", scratch_db)

    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = alembic.config.Config()
    cfg.set_main_option("script_location", os.path.join(backend_dir, "alembic"))
    cfg.set_main_option("sqlalchemy.url", settings.sync_database_url)
    try:
        alembic.command.upgrade(cfg, "head")

        # Verify the chain landed on our revision and the tables exist.
        check = psycopg2.connect(
            f"host={settings.postgres_host} port={settings.postgres_port} "
            f"user={settings.postgres_user} password={settings.postgres_password} "
            f"dbname={scratch_db}"
        )
        try:
            with check.cursor() as cur:
                cur.execute("SELECT version_num FROM alembic_version")
                assert cur.fetchone()[0] == "0042_netboot_run_steps"
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name='netboot_configs' ORDER BY ordinal_position"
                )
                cols = {row[0] for row in cur.fetchall()}
                assert {
                    "id", "device_type", "device_id", "claimed_mac",
                    "os_profile", "menu_entry", "enabled", "claimed_at", "notes",
                } <= cols
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name='netboot_runs' ORDER BY ordinal_position"
                )
                run_cols = {row[0] for row in cur.fetchall()}
                assert {
                    "id", "config_id", "started_at", "finished_at",
                    "outcome", "steps", "log_excerpt",
                } <= run_cols
                cur.execute(
                    "SELECT constraint_name FROM information_schema.table_constraints "
                    "WHERE table_name='netboot_configs' "
                    "AND constraint_type='UNIQUE'"
                )
                assert "uq_netboot_configs_claimed_mac" in {
                    row[0] for row in cur.fetchall()
                }
        finally:
            check.close()

        # Downgrade one step (0042 → 0041): the tables stay, steps goes.
        alembic.command.downgrade(cfg, "0041_netboot_tables")
        check = psycopg2.connect(
            f"host={settings.postgres_host} port={settings.postgres_port} "
            f"user={settings.postgres_user} password={settings.postgres_password} "
            f"dbname={scratch_db}"
        )
        try:
            with check.cursor() as cur:
                cur.execute("SELECT version_num FROM alembic_version")
                assert cur.fetchone()[0] == "0041_netboot_tables"
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name='netboot_runs'"
                )
                assert "steps" not in {row[0] for row in cur.fetchall()}
                cur.execute(
                    "SELECT to_regclass('public.netboot_configs'), "
                    "to_regclass('public.netboot_runs')"
                )
                assert cur.fetchone() != (None, None)
        finally:
            check.close()

        # Then all the way down: both netboot tables gone.
        alembic.command.downgrade(cfg, "0040_vlan_number_per_site")
        check = psycopg2.connect(
            f"host={settings.postgres_host} port={settings.postgres_port} "
            f"user={settings.postgres_user} password={settings.postgres_password} "
            f"dbname={scratch_db}"
        )
        try:
            with check.cursor() as cur:
                cur.execute("SELECT version_num FROM alembic_version")
                assert cur.fetchone()[0] == "0040_vlan_number_per_site"
                cur.execute(
                    "SELECT to_regclass('public.netboot_configs'), "
                    "to_regclass('public.netboot_runs')"
                )
                assert cur.fetchone() == (None, None)
        finally:
            check.close()
    finally:
        admin = psycopg2.connect(admin_dsn)
        admin.autocommit = True
        try:
            with admin.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS "{scratch_db}"')
        finally:
            admin.close()


@pytest.mark.asyncio
async def test_netboot_run_outcome_check_constraint(db_engine):
    """The runs table's outcome CHECK (claimed|installed|semaphore_ok|failed)
    is enforced by the database, per the ADR-003 §5 value set."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    Maker = async_sessionmaker(bind=db_engine, class_=AsyncSession, expire_on_commit=False)
    async with Maker() as s:
        cfg = models.NetbootConfig(
            device_type=provision.GENERIC_ENTITY_DEVICE_TYPE,
            device_id=1,
            claimed_mac=MAC_LOWER,
        )
        s.add(cfg)
        await s.flush()
        s.add(models.NetbootRun(config_id=cfg.id, outcome="nonsense"))
        try:
            await s.commit()
        except Exception:
            await s.rollback()
        else:
            pytest.fail("outcome 'nonsense' should violate ck_netboot_runs_outcome")


@pytest.mark.asyncio
async def test_claimed_mac_is_globally_unique(session):
    """One MAC boots one device — uq_netboot_configs_claimed_mac."""
    _et, _entity, _config = await _make_claimed_host(session)
    second = models.NetbootConfig(
        device_type=provision.GENERIC_ENTITY_DEVICE_TYPE,
        device_id=2,
        claimed_mac=MAC_LOWER,
    )
    session.add(second)
    try:
        await session.commit()
    except Exception:
        await session.rollback()
    else:
        pytest.fail("duplicate claimed_mac should violate the UNIQUE constraint")


# ---------------------------------------------------------------------------
# Issue #24 slice B2 — the claim/configs/runs API the Provisioning UI calls
# ---------------------------------------------------------------------------


async def _provision_client(session, monkeypatch):
    """An httpx client running the app on THIS test's event loop with the
    session override (same pattern as the boot endpoint's HTTP test)."""
    import httpx

    async def _override():
        yield session

    from app.database import get_session

    monkeypatch.setitem(app.dependency_overrides, get_session, _override)
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def _make_server(session, **kwargs):
    """A claimable typed asset — a PhysicalServer with a human label."""
    server = models.PhysicalServer(
        theme_name=kwargs.pop("theme_name", "heimdall"), **kwargs
    )
    session.add(server)
    await session.commit()
    return server


@pytest.mark.asyncio
async def test_configs_list_resolves_device_label(session, monkeypatch):
    """GET /provision/configs returns the UI's NetbootConfig shape with
    device_label resolved server-side for BOTH owner kinds; null (the UI
    falls back to '<type> #<id>') for a deleted owner."""
    server = await _make_server(session)
    session.add(
        models.PhysicalServer(theme_name="second-box", vf_short_name="s2")
    )
    entity = models.GenericEntity(
        entity_type_id=(await crud.create_item(
            session, models.EntityTypeDef, {"slug": "mini-pc", "label": "Mini PC"}
        )).id,
        attributes={"vf_short_name": "lighthouse"},
    )
    session.add(entity)
    await session.flush()
    session.add_all(
        [
            models.NetbootConfig(
                device_type="physical_servers",
                device_id=server.id,
                claimed_mac=MAC_LOWER,
            ),
            models.NetbootConfig(
                device_type="physical_servers",
                device_id=999999,  # deleted owner — label must be None
                claimed_mac="11:22:33:44:55:66",
            ),
            models.NetbootConfig(
                device_type=provision.GENERIC_ENTITY_DEVICE_TYPE,
                device_id=entity.id,
                claimed_mac="22:33:44:55:66:77",
            ),
        ]
    )
    await session.commit()

    async with await _provision_client(session, monkeypatch) as client:
        resp = await client.get("/api/v1/provision/configs")
    assert resp.status_code == 200
    by_mac = {r["claimed_mac"]: r for r in resp.json()}
    server_row = by_mac[MAC_LOWER]
    assert server_row["device_label"] == "heimdall"
    assert server_row["device_type"] == "physical_servers"
    assert server_row["enabled"] is True
    assert server_row["claimed_at"] is not None
    assert server_row["os_profile"] is None
    assert by_mac["11:22:33:44:55:66"]["device_label"] is None
    assert by_mac["22:33:44:55:66:77"]["device_label"] == "lighthouse"


@pytest.mark.asyncio
async def test_claim_endpoint_creates_and_returns_row(session, monkeypatch):
    """POST /provision/claim normalizes the MAC, binds it and returns the
    full NetbootConfig row (with device_label) — the UI's onSuccess shape."""
    server = await _make_server(session)
    async with await _provision_client(session, monkeypatch) as client:
        resp = await client.post(
            "/api/v1/provision/claim",
            json={
                "device_type": "physical_servers",
                "device_id": server.id,
                "claimed_mac": "AA-BB-CC-DD-EE-FF",
                "os_profile": "ubuntu-24.04",
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["claimed_mac"] == MAC_LOWER  # stored normalized
    assert body["device_label"] == "heimdall"
    assert body["device_type"] == "physical_servers"
    assert body["device_id"] == server.id
    assert body["os_profile"] == "ubuntu-24.04"
    assert body["enabled"] is True
    assert body["claimed_at"] is not None
    assert body["id"] > 0
    # The claim actually landed.
    stored = (await session.execute(
        select(models.NetbootConfig).where(
            models.NetbootConfig.claimed_mac == MAC_LOWER
        )
    )).scalars().first()
    assert stored is not None
    assert stored.device_id == server.id


@pytest.mark.asyncio
async def test_claim_duplicate_mac_is_409_with_message(session, monkeypatch):
    """A MAC already claimed by another device answers 409 with an
    explanation naming the owning claim — not a 500 from the UNIQUE
    constraint."""
    await _make_claimed_host(session)  # owns MAC (AA:BB:CC:DD:EE:FF)
    server = await _make_server(session)
    async with await _provision_client(session, monkeypatch) as client:
        resp = await client.post(
            "/api/v1/provision/claim",
            json={
                "device_type": "physical_servers",
                "device_id": server.id,
                "claimed_mac": MAC,  # different device, same MAC
            },
        )
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert MAC_LOWER in detail
    assert "already claimed" in detail


@pytest.mark.asyncio
async def test_claim_malformed_mac_is_4xx_not_500(session, monkeypatch):
    """The server must not trust the UI's client-side MAC check: junk MACs
    get a readable 422, never a 500 (and nothing is created)."""
    server = await _make_server(session)
    for bad in ("not-a-mac", "aa:bb:cc:dd:ee", "", None, "zz:11:22:33:44:55"):
        async with await _provision_client(session, monkeypatch) as client:
            resp = await client.post(
                "/api/v1/provision/claim",
                json={
                    "device_type": "physical_servers",
                    "device_id": server.id,
                    "claimed_mac": bad,
                },
            )
        assert 400 <= resp.status_code < 500, f"{bad!r} → {resp.status_code}"
        assert resp.status_code != 500
        assert resp.json()["detail"]
    configs = (await session.execute(
        select(models.NetbootConfig)
    )).scalars().all()
    assert configs == [], "a malformed claim must not create a row"


@pytest.mark.asyncio
async def test_claim_unknown_device_and_bad_type(session, monkeypatch):
    """Claiming a nonexistent device row is a 404; an unknown device_type a
    422 — both readable, neither a 500."""
    async with await _provision_client(session, monkeypatch) as client:
        missing = await client.post(
            "/api/v1/provision/claim",
            json={
                "device_type": "physical_servers",
                "device_id": 31337,
                "claimed_mac": MAC,
            },
        )
        bad_type = await client.post(
            "/api/v1/provision/claim",
            json={
                "device_type": "toasters",
                "device_id": 1,
                "claimed_mac": MAC,
            },
        )
    assert missing.status_code == 404
    assert "31337" in missing.json()["detail"]
    assert bad_type.status_code == 422
    assert "toasters" in bad_type.json()["detail"]


@pytest.mark.asyncio
async def test_runs_list_with_steps(session, monkeypatch):
    """GET /provision/configs/{id}/runs returns the UI's NetbootRun shape:
    steps as a {name, status} list, finished_at null while running, newest
    first."""
    _et, _entity, config = await _make_claimed_host(session)
    session.add_all(
        [
            models.NetbootRun(
                config_id=config.id,
                outcome="failed",
                steps=[
                    {"name": "dhcp", "status": "done"},
                    {"name": "install", "status": "failed"},
                ],
                log_excerpt="pxe: install aborted",
            ),
            models.NetbootRun(config_id=config.id, outcome="claimed", steps=None),
        ]
    )
    await session.commit()

    async with await _provision_client(session, monkeypatch) as client:
        resp = await client.get(f"/api/v1/provision/configs/{config.id}/runs")
    assert resp.status_code == 200
    runs = resp.json()
    assert [r["outcome"] for r in runs] == ["claimed", "failed"]  # newest first
    finished = runs[1]
    assert finished["steps"] == [
        {"name": "dhcp", "status": "done"},
        {"name": "install", "status": "failed"},
    ]
    assert finished["log_excerpt"] == "pxe: install aborted"
    running = runs[0]
    assert running["finished_at"] is None
    assert running["steps"] == []  # null JSONB surfaces as []
    for run in runs:
        assert run["config_id"] == config.id

    unknown = await client_get(
        session, monkeypatch, "/api/v1/provision/configs/999/runs"
    )
    assert unknown.status_code == 404


async def client_get(session, monkeypatch, url, **kwargs):
    async with await _provision_client(session, monkeypatch) as client:
        return await client.get(url, **kwargs)


@pytest.mark.asyncio
async def test_run_writer_round_trip(session, monkeypatch):
    """POST opens a run (outcome='claimed', finished_at null), PATCH moves
    steps/outcome forward and finishes it — the slice C contract."""
    _et, _entity, config = await _make_claimed_host(session)
    async with await _provision_client(session, monkeypatch) as client:
        opened = await client.post(
            f"/api/v1/provision/configs/{config.id}/runs",
            json={"steps": [{"name": "dhcp", "status": "running"}]},
        )
        assert opened.status_code == 200
        run = opened.json()
        assert run["outcome"] == "claimed"
        assert run["finished_at"] is None
        assert run["started_at"] is not None
        assert run["steps"] == [{"name": "dhcp", "status": "running"}]

        progressed = await client.patch(
            f"/api/v1/provision/runs/{run['id']}",
            json={
                "steps": [
                    {"name": "dhcp", "status": "done"},
                    {"name": "install", "status": "running"},
                ],
                "outcome": "installed",
                "log_excerpt": "autoinstall complete",
            },
        )
        assert progressed.status_code == 200
        body = progressed.json()
        assert body["finished_at"] is None  # still in flight
        assert body["outcome"] == "installed"
        assert [s["status"] for s in body["steps"]] == ["done", "running"]

        finished = await client.patch(
            f"/api/v1/provision/runs/{run['id']}",
            json={
                "steps": [{"name": "install", "status": "done"}],
                "outcome": "semaphore_ok",
                "finished_at": "2026-12-31T12:00:00+00:00",
            },
        )
    assert finished.status_code == 200
    final = finished.json()
    assert final["outcome"] == "semaphore_ok"
    # ISO-8601 echo (encoder may render UTC as either +00:00 or Z)
    assert final["finished_at"] and final["finished_at"].startswith(
        "2026-12-31T12:00:00"
    )
    assert final["steps"] == [{"name": "install", "status": "done"}]

    # The list endpoint now shows the completed run.
    listed = await client_get(
        session, monkeypatch, f"/api/v1/provision/configs/{config.id}/runs"
    )
    assert listed.json()[0]["outcome"] == "semaphore_ok"


@pytest.mark.asyncio
async def test_run_writer_validation(session, monkeypatch):
    """Malformed writer payloads are readable 422s, never 500s: bad outcome,
    bad step status, bad finished_at, unknown config, unknown run."""
    _et, _entity, config = await _make_claimed_host(session)
    async with await _provision_client(session, monkeypatch) as client:
        opened = await client.post(f"/api/v1/provision/configs/{config.id}/runs")
        assert opened.status_code == 200  # body optional
        run_id = opened.json()["id"]

        for method, url, payload in [
            ("post", f"/api/v1/provision/configs/{config.id}/runs",
             {"steps": [{"name": "x", "status": "warp"}]}),
            ("post", f"/api/v1/provision/configs/{config.id}/runs",
             {"steps": "dhcp=done"}),
            ("patch", f"/api/v1/provision/runs/{run_id}",
             {"outcome": "warp-drive"}),
            ("patch", f"/api/v1/provision/runs/{run_id}",
             {"finished_at": "not-a-date"}),
        ]:
            if method == "post":
                resp = await client.post(url, json=payload)
            else:
                resp = await client.patch(url, json=payload)
            assert resp.status_code == 422, f"{url} {payload} → {resp.status_code}"
            assert resp.json()["detail"]

        missing_config = await client.post(
            "/api/v1/provision/configs/999/runs", json={}
        )
        gone = await client.patch(
            "/api/v1/provision/runs/9999", json={"outcome": "installed"}
        )
    assert missing_config.status_code == 404
    assert gone.status_code == 404
