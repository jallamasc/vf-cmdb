"""Executable restore drill (issue #83).

DISASTER_RECOVERY.md documents a restore drill; this module turns it into a
test that actually proves a backup can be restored:

1. Build a real schema in a scratch source database via the project's own
   Alembic migrations, then seed representative rows (lookups, devices,
   change log, JSONB-bearing tables).
2. Back that database up with the REAL ``deploy/scripts/vf-cmdb-backup.sh``
   (no hand-rolled pg_dump) into a throwaway backup dir.
3. Restore the archive with the REAL ``deploy/scripts/vf-cmdb-restore.sh``
   into a second scratch database.
4. Assert the restored database has the same Alembic revision as the source
   and identical row counts for a representative table set, including the
   JSONB payloads (a plain row count would not catch mangled JSON).

Failure paths covered:

* A truncated archive is refused loudly (non-zero exit, tar/gzip error on
  stderr) and leaves the target database untouched.
* The scripts abort when the DB container is not running — asserted by
  pointing both scripts at a container name that cannot exist, which is the
  exact ``podman ps | grep -x`` guard the production scripts use.

The whole drill is hermetic: scratch databases, scratch ``REPO_DIR`` (with a
controlled ``.env`` — the scripts source it, so a real ``~/vf-cmdb/.env``
would otherwise override our environment) and throwaway backup/state dirs.
If the DB container is not running the drill is skipped with an explicit
message, never a silent pass.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest
from sqlalchemy import create_engine, text

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
BACKUP_SCRIPT = REPO_DIR / "deploy" / "scripts" / "vf-cmdb-backup.sh"
RESTORE_SCRIPT = REPO_DIR / "deploy" / "scripts" / "vf-cmdb-restore.sh"

# The scratch stack used for tests on this host exposes 55432; the container
# name is overridable so the drill works wherever the gate env points.
DB_CONTAINER = os.environ.get("DB_CONTAINER", "vfcmdb-testpg")
PGHOST = os.environ.get("POSTGRES_HOST", "127.0.0.1")
PGPORT = os.environ.get("POSTGRES_PORT", "55432")
PGUSER = os.environ.get("POSTGRES_USER", "vfcmdb")
PGPASSWORD = os.environ.get("POSTGRES_PASSWORD", "vfcmdb")

# Unique names so concurrent crews on the same test container don't collide.
SRC_DB = "vfcmdb_drill83_src"
DST_DB = "vfcmdb_drill83_dst"
SCRATCH_VOLUME = "vf-cmdb-drill83-nonexistent"  # keeps pgAdmin out of the drill

# Representative tables: lookup tables, device tables, the changelog, and
# JSONB-bearing tables (custom_fields on sites, ansible_facts on
# network_devices, lines on label_templates).
PARITY_TABLES = (
    "organizations",        # lookup
    "brands",               # lookup
    "network_device_types", # device-type lookup
    "power_device_types",   # device-type lookup
    "sites",                # JSONB: custom_fields
    "network_devices",      # device, JSONB: ansible_facts
    "power_devices",        # device
    "change_log",           # audit/changelog
    "label_templates",      # JSONB: lines (nullable=False JSONB)
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _podman(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["podman", *args], capture_output=True, text=True, check=check
    )


def _container_running() -> bool:
    result = _podman("ps", "--format", "{{.Names}}", check=False)
    return DB_CONTAINER in result.stdout.split()


def _psql(db: str, sql: str) -> subprocess.CompletedProcess:
    """Run one SQL statement inside the DB container (no TCP auth involved)."""
    return _podman(
        "exec", DB_CONTAINER, "psql", "-U", PGUSER, "-d", db, "-v", "ON_ERROR_STOP=1",
        "-c", sql,
    )


def _sqlalchemy_url(db: str) -> str:
    return (
        f"postgresql+psycopg2://{PGUSER}:{PGPASSWORD}@{PGHOST}:{PGPORT}/{db}"
    )


def _row_counts(engine, tables) -> dict[str, int]:
    with engine.connect() as conn:
        return {
            t: conn.execute(text(f'SELECT count(*) FROM "{t}"')).scalar_one()
            for t in tables
        }


def _alembic_revision(engine) -> str:
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def _script_env(repo: Path, backup_dir: Path | None, state_dir: Path | None,
                target_db: str) -> dict[str, str]:
    """Env for the backup/restore scripts.

    The scripts ``source $REPO_DIR/.env`` AFTER our exported vars, so the
    .env wins — write one with exactly the values the drill needs.
    """
    env = os.environ.copy()
    env.update({
        "REPO_DIR": str(repo),
        "DB_CONTAINER": DB_CONTAINER,
        "PGADMIN_VOLUME": SCRATCH_VOLUME,
        "POSTGRES_HOST": PGHOST,
        "POSTGRES_PORT": PGPORT,
        "POSTGRES_USER": PGUSER,
        "POSTGRES_PASSWORD": PGPASSWORD,
        "POSTGRES_DB": target_db,
    })
    if backup_dir:
        env["BACKUP_DIR"] = str(backup_dir)
    if state_dir:
        env["STATE_DIR"] = str(state_dir)
    return env


def _write_env_file(repo: Path, target_db: str) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    (repo / ".env").write_text(dedent(f"""
        POSTGRES_HOST={PGHOST}
        POSTGRES_PORT={PGPORT}
        POSTGRES_USER={PGUSER}
        POSTGRES_PASSWORD={PGPASSWORD}
        POSTGRES_DB={target_db}
    """).lstrip())


def _run(script: Path, env: dict[str, str], *args: str):
    result = subprocess.run(
        ["bash", str(script), *args], capture_output=True, text=True, env=env,
        check=False,
    )
    print(f"[{script.name}] rc={result.returncode}\nstdout:\n{result.stdout}\n"
          f"stderr:\n{result.stderr}")
    return result


# ---------------------------------------------------------------------------
# Shared drill context
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def drill(tmp_path_factory):
    """Source DB (migrated + seeded) and archive produced by the real script."""
    if not _container_running():
        pytest.skip(
            f"Restore drill skipped: DB container {DB_CONTAINER!r} is not running "
            "(no match in `podman ps`). Start the vf-cmdb database container to "
            "run the drill — it needs a live PostgreSQL to back up and restore."
        )
    # The scripts shell out to pg_dump/pg_restore inside the container; a
    # non-postgres image would fail confusingly, so check up front.
    _podman("exec", DB_CONTAINER, "which", "pg_dump")

    root = tmp_path_factory.mktemp("restore-drill")
    ctx = type("DrillCtx", (), {})()
    ctx.root = root
    ctx.backup_dir = root / "backups"
    ctx.state_dir = root / "state"
    ctx.repo_backup = root / "repo-backup"
    ctx.repo_restore = root / "repo-restore"
    _write_env_file(ctx.repo_backup, SRC_DB)
    _write_env_file(ctx.repo_restore, DST_DB)

    # Fresh scratch databases (drop leftovers from a previous run first).
    for db in (SRC_DB, DST_DB):
        assert _psql("postgres", f"DROP DATABASE IF EXISTS {db}").returncode == 0
        assert _psql("postgres", f"CREATE DATABASE {db}").returncode == 0

    try:
        # Real migration path so alembic_version is stamped exactly like prod.
        env = os.environ.copy()
        env.update({
            "POSTGRES_HOST": PGHOST, "POSTGRES_PORT": PGPORT,
            "POSTGRES_USER": PGUSER, "POSTGRES_PASSWORD": PGPASSWORD,
            "POSTGRES_DB": SRC_DB,
        })
        mig = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            capture_output=True, text=True, cwd=BACKEND_DIR, env=env, check=False,
        )
        print(f"[alembic] rc={mig.returncode}\n{mig.stdout}\n{mig.stderr}")
        assert mig.returncode == 0, "alembic upgrade head failed on scratch DB"

        _seed_source_db()
        ctx.src_engine = create_engine(_sqlalchemy_url(SRC_DB))
        ctx.dst_engine = create_engine(_sqlalchemy_url(DST_DB))
        ctx.src_counts = _row_counts(ctx.src_engine, PARITY_TABLES)
        ctx.src_revision = _alembic_revision(ctx.src_engine)

        # --- Real backup script ------------------------------------------
        result = _run(BACKUP_SCRIPT, _script_env(
            ctx.repo_backup, ctx.backup_dir, ctx.state_dir, SRC_DB))
        assert result.returncode == 0, "vf-cmdb-backup.sh failed"
        archives = sorted(ctx.backup_dir.glob("vf-cmdb-backup-*.tar.gz"))
        assert len(archives) == 1, f"expected exactly one archive, got {archives}"
        ctx.archive = archives[0]
        assert ctx.archive.stat().st_size > 0
        status = json.loads((ctx.state_dir / "last-backup.json").read_text())
        assert status["state"] == "succeeded" and status["verified"] is True, status
        yield ctx
    finally:
        # Dispose open connections first — a live connection blocks DROP DATABASE.
        for eng_var in ("src_engine", "dst_engine"):
            engine = getattr(ctx, eng_var, None)
            if engine is not None:
                engine.dispose()
        for db in (SRC_DB, DST_DB):
            _psql("postgres", f"DROP DATABASE IF EXISTS {db} WITH (FORCE)")


def _seed_source_db() -> None:
    """Insert representative rows through the project's own ORM models."""
    from app import models

    engine = create_engine(_sqlalchemy_url(SRC_DB))
    try:
        with engine.begin() as conn:
            conn.execute(models.Organization.__table__.insert(), [
                {"full_name": "Virtualfactor", "abbreviation": "vf"},
                {"full_name": "Contoso", "abbreviation": "ct"},
            ])
            conn.execute(models.Brand.__table__.insert(), [
                {"full_name": "Dell", "abbreviation": "dl"},
                {"full_name": "Mikrotik", "abbreviation": "mt"},
            ])
            conn.execute(models.NetworkDeviceType.__table__.insert(), [
                {"full_name": "Router", "abbreviation": "rt", "icon": "Router",
                 "port_count": 8, "port_speed_gbps": 1.0},
            ])
            conn.execute(models.PowerDeviceType.__table__.insert(), [
                {"full_name": "UPS", "abbreviation": "ups", "icon": "BatteryCharging"},
            ])
            conn.execute(models.Site.__table__.insert(), [
                {"custom_fields": {"tier": "production", "dc_code": "VF-DC1",
                                   "contacts": ["ops@example.com"]}},
                {"custom_fields": {"tier": "lab"}},
            ])
            conn.execute(models.NetworkDevice.__table__.insert(), [
                {"site_id": 1, "device_type_id": 1, "brand_id": 2,
                 "ansible_facts": {"os": "RouterOS 7.14", "uptime": "41d",
                                   "interfaces": ["ether1", "ether2"]}},
                {"site_id": 2, "device_type_id": 1, "brand_id": 1,
                 "ansible_facts": {"os": "RouterOS 6.49"}},
            ])
            conn.execute(models.PowerDevice.__table__.insert(), [
                {"site_id": 1, "device_type_id": 1},
                {"site_id": 1, "device_type_id": 1},
            ])
            conn.execute(models.ChangeLog.__table__.insert(), [
                {"table_name": "network_devices", "record_id": 1,
                 "field_name": "ansible_facts", "old_value": None,
                 "new_value": "synced", "change_source": "auto_sync"},
                {"table_name": "sites", "record_id": 1,
                 "field_name": "custom_fields", "old_value": "{}",
                 "new_value": '{"tier": "production"}', "change_source": "web_ui"},
            ])
            conn.execute(models.LabelTemplate.__table__.insert(), [
                {"media_code": "tze-18", "object_kind": "device",
                 "name": "device label", "lines": ["{{name}}", "{{rack}}"],
                 "max_lines": 4},
            ])
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
def test_scripts_abort_when_db_container_absent(tmp_path):
    """The podman-ps guard must abort BOTH scripts loudly (issue's env-safety)."""
    # A minimal but well-formed backup archive, so the restore script gets
    # past its argument/extract stages and actually reaches its container
    # check (the backup script hits its check before anything else).
    fake_archive = tmp_path / "vf-cmdb-backup-00000000-000000.tar.gz"
    stage = tmp_path / "vf-cmdb-backup-00000000-000000"
    stage.mkdir()
    (stage / "MANIFEST.txt").write_text("backup_timestamp: 00000000-000000\n")
    subprocess.run(
        ["tar", "-czf", str(fake_archive), "-C", str(tmp_path), stage.name],
        check=True, capture_output=True,
    )

    repo = tmp_path / "repo"
    _write_env_file(repo, SRC_DB)
    env = _script_env(repo, None, None, SRC_DB)
    env["DB_CONTAINER"] = "vf-cmdb-drill83-no-such-container"

    backup = _run(BACKUP_SCRIPT, env)
    assert backup.returncode != 0, "backup script should abort, rc=0?!"
    assert "not running" in (backup.stdout + backup.stderr).lower(), backup.stdout

    result = subprocess.run(
        ["bash", str(RESTORE_SCRIPT), str(fake_archive)],
        capture_output=True, text=True, env=env, check=False,
    )
    assert result.returncode != 0, "restore script should abort, rc=0?!"
    assert "not running" in (result.stdout + result.stderr).lower(), (
        result.stdout + result.stderr
    )


def test_restore_drill_full_roundtrip(drill):
    """Backup → restore → same alembic revision + identical row counts."""
    result = _run(RESTORE_SCRIPT, _script_env(
        drill.repo_restore, None, None, DST_DB), str(drill.archive))
    assert result.returncode == 0, "vf-cmdb-restore.sh failed on a valid archive"
    assert "Restore complete" in result.stdout

    # Alembic revision parity — the restored schema is at the same migration.
    dst_revision = _alembic_revision(drill.dst_engine)
    assert dst_revision == drill.src_revision, (
        f"restored alembic revision {dst_revision!r} != source {drill.src_revision!r}"
    )

    # Row-count parity for every representative table.
    dst_counts = _row_counts(drill.dst_engine, PARITY_TABLES)
    for table in PARITY_TABLES:
        assert dst_counts[table] == drill.src_counts[table], (
            f"row count mismatch for {table}: "
            f"source={drill.src_counts[table]} restored={dst_counts[table]}"
        )
    # And the set is not vacuously empty.
    assert all(count > 0 for count in dst_counts.values()), dst_counts

    # JSONB round-trip: row counts alone would not catch mangled JSON.
    def _jsonb(engine, query):
        with engine.connect() as conn:
            return conn.execute(text(query)).fetchall()

    sites_src = _jsonb(drill.src_engine,
                       "SELECT id, custom_fields FROM sites ORDER BY id")
    sites_dst = _jsonb(drill.dst_engine,
                       "SELECT id, custom_fields FROM sites ORDER BY id")
    assert [r[1] for r in sites_src] == [r[1] for r in sites_dst]
    assert sites_dst[0][1]["tier"] == "production"
    assert sites_dst[0][1]["contacts"] == ["ops@example.com"]

    facts_src = _jsonb(drill.src_engine,
                       "SELECT id, ansible_facts FROM network_devices ORDER BY id")
    facts_dst = _jsonb(drill.dst_engine,
                       "SELECT id, ansible_facts FROM network_devices ORDER BY id")
    assert [r[1] for r in facts_src] == [r[1] for r in facts_dst]
    assert facts_dst[0][1]["interfaces"] == ["ether1", "ether2"]

    lines_src = _jsonb(drill.src_engine,
                       "SELECT id, lines FROM label_templates ORDER BY id")
    lines_dst = _jsonb(drill.dst_engine,
                       "SELECT id, lines FROM label_templates ORDER BY id")
    assert [r[1] for r in lines_src] == [r[1] for r in lines_dst]


def test_truncated_archive_refused_and_target_untouched(drill):
    """A truncated archive must be refused loudly, leaving the target intact."""
    dst_before = _row_counts(drill.dst_engine, PARITY_TABLES)

    # Valid gzip header, truncated body: exercises tar/gzip failure, not
    # merely "file not found".
    corrupt = drill.root / "corrupted.tar.gz"
    corrupt.write_bytes(drill.archive.read_bytes()[: max(512, drill.archive.stat().st_size // 2)])
    assert corrupt.stat().st_size < drill.archive.stat().st_size

    result = _run(RESTORE_SCRIPT, _script_env(
        drill.repo_restore, None, None, DST_DB), str(corrupt))
    assert result.returncode != 0, "restore script accepted a truncated archive"
    combined = result.stdout + result.stderr
    assert combined.strip(), "restore failure was silent"
    # Loud: a tar/gzip error must be visible in the output, not just rc!=0.
    assert "tar" in combined.lower() or "error" in combined.lower(), combined

    dst_after = _row_counts(drill.dst_engine, PARITY_TABLES)
    assert dst_after == dst_before, (
        f"failed restore mutated the target: before={dst_before} after={dst_after}"
    )
    assert _alembic_revision(drill.dst_engine) == drill.src_revision, (
        "failed restore left a stamped/partial schema behind"
    )
