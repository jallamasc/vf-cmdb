"""Netboot provisioning tables — migration 0041

Issue #24 slice B (ADR-003 §5): ``netboot_configs`` (the MAC → device claim
binding) and ``netboot_runs`` (per-config boot/install run history). Both
are kernel tables per ADR-002 §1. The MAC itself is NOT a kernel column —
owner decision on open question (a): it lives as a generic-entity attribute
(an ``entity_field_defs`` text field); ``claimed_mac`` here is the
denormalized claim snapshot. See ``app/provision.py`` for the boot-time
lookup and ``app/models.py`` for the ORM shapes.

Chains from the real current head ``0040_vlan_number_per_site`` (verified
with ``alembic heads`` before writing; no later revision down-revises it).

Revision ID: 0041_netboot_tables
Revises: 0040_vlan_number_per_site
Create Date: 2026-12-31
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "0041_netboot_tables"
down_revision = "0040_vlan_number_per_site"
branch_labels = None
depends_on = None


def _has_table(name: str) -> bool:
    return name in inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    # 1. netboot_configs -----------------------------------------------------
    if not _has_table("netboot_configs"):
        op.create_table(
            "netboot_configs",
            sa.Column("id", sa.Integer(), primary_key=True),
            # Polymorphic owner (kebab-case ENTITY_REGISTRY slug + row id),
            # same convention as ports.owner_type/owner_id (ADR-003 §5).
            sa.Column("device_type", sa.String(length=40), nullable=False),
            sa.Column("device_id", sa.Integer(), nullable=False),
            # The UNIQUE boot identity — a normalized claim snapshot of the
            # device's generic "MAC Address" attribute (NOT a kernel MAC
            # column anywhere; ADR-002 §2 freeze untouched).
            sa.Column("claimed_mac", sa.String(length=17), nullable=False),
            sa.Column("os_profile", sa.String(length=80)),
            sa.Column("menu_entry", sa.String(length=200)),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column(
                "claimed_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
            ),
            sa.Column("notes", sa.Text()),
            sa.UniqueConstraint("claimed_mac", name="uq_netboot_configs_claimed_mac"),
            sa.CheckConstraint(
                "claimed_mac ~* '^[0-9a-f]{2}(:[0-9a-f]{2}){5}$'",
                name="ck_netboot_configs_claimed_mac_format",
            ),
        )
        op.create_index(
            "ix_netboot_configs_owner",
            "netboot_configs",
            ["device_type", "device_id"],
        )

    # 2. netboot_runs --------------------------------------------------------
    if not _has_table("netboot_runs"):
        op.create_table(
            "netboot_runs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "config_id",
                sa.Integer(),
                sa.ForeignKey("netboot_configs.id"),
                nullable=False,
            ),
            sa.Column(
                "started_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
            ),
            sa.Column("finished_at", sa.DateTime(timezone=True)),
            sa.Column("outcome", sa.String(length=12), nullable=False),
            sa.Column("log_excerpt", sa.Text()),
            sa.CheckConstraint(
                "outcome IN ('claimed', 'installed', 'semaphore_ok', 'failed')",
                name="ck_netboot_runs_outcome",
            ),
        )
        op.create_index("ix_netboot_runs_config_id", "netboot_runs", ["config_id"])
        op.create_index("ix_netboot_runs_started_at", "netboot_runs", ["started_at"])


def downgrade() -> None:
    if _has_table("netboot_runs"):
        op.drop_table("netboot_runs")
    if _has_table("netboot_configs"):
        op.drop_table("netboot_configs")
