"""Per-step provisioning-run status — migration 0042

Issue #24 slice B2: ``netboot_runs`` gains a ``steps`` JSONB column — the
per-step workflow record the Provisioning UI and issue #24 speak of
(``[{"name": ..., "status": ...}, ...]``), written incrementally by the run
writer (POST/PATCH on ``/provision/configs/{id}/runs`` / ``/provision/runs/{id}``)
as the Ansible role (slice C) reports progress. ``outcome`` stays the
run-level summary (ADR-003 §5 value set, unchanged).

Chains from ``0041_netboot_tables`` (verified with ``alembic heads`` before
writing — it was the sole head).

Revision ID: 0042_netboot_run_steps
Revises: 0041_netboot_tables
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0042_netboot_run_steps"
down_revision = "0041_netboot_tables"
branch_labels = None
depends_on = None


def _columns_of(table: str) -> set[str]:
    return {
        col["name"] for col in inspect(op.get_bind()).get_columns(table)
    }


def upgrade() -> None:
    if "steps" not in _columns_of("netboot_runs"):
        op.add_column("netboot_runs", sa.Column("steps", JSONB(), nullable=True))


def downgrade() -> None:
    if "steps" in _columns_of("netboot_runs"):
        op.drop_column("netboot_runs", "steps")
