"""Issue #24 slice B — provision API: boot resolution, rendering, route
ordering and the 0041 migration round-trip.

ADR-003 §4/§5 + the owner's decisions: the MAC lives as a generic-entity
attribute (``entity_field_defs`` text field) — never a kernel column — and
the boot URL never assumes a port.
"""

from __future__ import annotations

import pytest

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
                assert cur.fetchone()[0] == "0041_netboot_tables"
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
                    "outcome", "log_excerpt",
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
