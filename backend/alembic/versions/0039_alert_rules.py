"""Alert rules and deliveries — migration 0039

Create alert_rules and alert_deliveries tables for change alert system.

Spec: Issue #32 (change alert system).

Revision ID: 0039_alert_rules
Revises: 0038_adr_002
Create Date: 2026-12-29
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import JSONB


revision = "0039_alert_rules"
down_revision = "0038_adr_002"
branch_labels = None
depends_on = None


def _inspector():
    return inspect(op.get_bind())


def _has_table(name: str) -> bool:
    return name in _inspector().get_table_names()


def _has_column(table: str, column: str) -> bool:
    return column in {c["name"] for c in _inspector().get_columns(table)}


def _has_fk(table: str, name: str) -> bool:
    return name in {fk["name"] for fk in _inspector().get_foreign_keys(table)}


def _has_check(table: str, name: str) -> bool:
    return name in {c["name"] for c in _inspector().get_check_constraints(table)}


def upgrade() -> None:
    # 1. alert_rules ----------------------------------------------------------
    if not _has_table("alert_rules"):
        op.create_table(
            "alert_rules",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("entity_types", JSONB, nullable=False, server_default="[]"),
            sa.Column("change_actions", JSONB, nullable=False, server_default="[]"),
            sa.Column("filter", JSONB, nullable=True),
            sa.Column("channels", JSONB, nullable=False, server_default="[]"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
            ),
            sa.CheckConstraint(
                "jsonb_array_length(channels) > 0",
                name="ck_alert_rules_channels_nonempty",
            ),
            sa.CheckConstraint(
                "channels <@ '[\"email\", \"slack\"]'::jsonb",
                name="ck_alert_rules_channels_valid",
            ),
            sa.CheckConstraint(
                "change_actions <@ '[\"create\", \"update\", \"delete\"]'::jsonb",
                name="ck_alert_rules_change_actions_valid",
            ),
        )
        # Add updated_at trigger for automatic update timestamp
        op.execute("""
            CREATE OR REPLACE FUNCTION update_updated_at_column()
            RETURNS TRIGGER AS $$
            BEGIN
                NEW.updated_at = now();
                RETURN NEW;
            END;
            $$ language 'plpgsql';
        """)
        op.execute("""
            CREATE TRIGGER update_alert_rules_updated_at
            BEFORE UPDATE ON alert_rules
            FOR EACH ROW
            EXECUTE FUNCTION update_updated_at_column();
        """)

    # 2. alert_deliveries -----------------------------------------------------
    if not _has_table("alert_deliveries"):
        op.create_table(
            "alert_deliveries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("rule_id", sa.Integer(), sa.ForeignKey("alert_rules.id"), nullable=False),
            sa.Column("change_log_id", sa.Integer(), sa.ForeignKey("change_log.id")),
            sa.Column(
                "triggered_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("now()"),
            ),
            sa.Column("channel", sa.String(length=20), nullable=False),
            sa.Column("success", sa.Boolean(), nullable=False),
            sa.Column("error_summary", sa.Text()),
            sa.CheckConstraint(
                "channel IN ('email', 'slack')",
                name="ck_alert_deliveries_channel_valid",
            ),
        )
        op.create_index(
            "ix_alert_deliveries_rule_id",
            "alert_deliveries",
            ["rule_id"],
        )
        op.create_index(
            "ix_alert_deliveries_change_log_id",
            "alert_deliveries",
            ["change_log_id"],
        )
        op.create_index(
            "ix_alert_deliveries_triggered_at",
            "alert_deliveries",
            ["triggered_at"],
        )


def downgrade() -> None:
    if _has_table("alert_deliveries"):
        op.drop_table("alert_deliveries")
    if _has_table("alert_rules"):
        op.execute("DROP TRIGGER IF EXISTS update_alert_rules_updated_at ON alert_rules")
        op.execute("DROP FUNCTION IF EXISTS update_updated_at_column()")
        op.drop_table("alert_rules")