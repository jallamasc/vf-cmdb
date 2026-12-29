"""ADR-002 kernel/generic boundary — migration 0038

Create kernel tables domains, naming_rules, label_templates, unique_claims, ports;
add constraint columns to entity_field_defs;
add TIA-606-D record columns to cables (legacy columns kept, deprecated);
add domain_id to generic_entities;
add load_type/load_id to power_outlets.

Spec: ADR-002 §3 (kernel tables) and §4 (entity_field_defs constraint columns).

Revision ID: 0038_adr_002_kernel_generic_boundary
Revises: 0037_physical_asset_theme_names
Create Date: 2026-12-29
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import JSONB


revision = "0038_adr_002"
down_revision = "0037_physical_asset_theme_names"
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
    # 1. domains ----------------------------------------------------------------
    if not _has_table("domains"):
        op.create_table(
            "domains",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("code", sa.String(length=20), nullable=False, unique=True),
            sa.Column("kind", sa.String(length=20), nullable=False),
            sa.Column("label", sa.String(length=120), nullable=False),
            sa.Column("region", sa.String(length=60)),
            sa.Column("account_id", sa.String(length=60)),
            sa.Column("site_id", sa.Integer(), nullable=True),
            sa.Column("deprecated_at", sa.DateTime(timezone=True)),
            sa.Column("replaced_by_id", sa.Integer()),
            sa.Column("notes", sa.Text()),
            sa.CheckConstraint(
                "kind IN ('premises', 'cloud', 'cloud_account', 'onprem')",
                name="ck_domains_kind",
            ),
            sa.ForeignKeyConstraint(["site_id"], ["sites.id"]),
            sa.ForeignKeyConstraint(["replaced_by_id"], ["domains.id"]),
        )

    # 2. naming_rules ----------------------------------------------------------
    if not _has_table("naming_rules"):
        op.create_table(
            "naming_rules",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("entity_type", sa.String(length=60), nullable=False),
            sa.Column("rule_kind", sa.String(length=20), nullable=False),
            sa.Column("template", sa.Text(), nullable=False),
            sa.Column("separator", sa.String(length=10), default=""),
            sa.Column("max_length", sa.Integer()),
            sa.Column("enabled", sa.Boolean(), nullable=False, default=True),
            sa.Column("notes", sa.Text()),
            sa.CheckConstraint(
                "rule_kind IN ('short_name', 'long_name', 'tia_path', 'label')",
                name="ck_naming_rules_rule_kind",
            ),
            sa.UniqueConstraint("entity_type", "rule_kind", name="uq_naming_rules_entity_type_rule_kind"),
        )

    # 3. label_templates -------------------------------------------------------
    if not _has_table("label_templates"):
        op.create_table(
            "label_templates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("media_code", sa.String(length=20), nullable=False),
            sa.Column("object_kind", sa.String(length=20), nullable=False),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("lines", JSONB, nullable=False),
            sa.Column("qr_field", sa.String(length=60)),
            sa.Column("max_lines", sa.Integer()),
            sa.Column("enabled", sa.Boolean(), nullable=False, default=True),
            sa.CheckConstraint(
                "media_code IN ('tze-18', 'tze-fx-12', 'dymo-25x54', 'hse')",
                name="ck_label_templates_media_code",
            ),
            sa.CheckConstraint(
                "object_kind IN ('device', 'port', 'cable', 'asset')",
                name="ck_label_templates_object_kind",
            ),
            sa.UniqueConstraint("media_code", "object_kind", name="uq_label_templates_media_object"),
        )

    # 4. unique_claims ---------------------------------------------------------
    # 4. unique_claims ---------------------------------------------------------
    # Drop if exists to ensure clean schema
    if _has_table("unique_claims"):
        op.drop_table("unique_claims")
    op.create_table(
        "unique_claims",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entity_type", sa.String(length=60), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("field_key", sa.String(length=60), nullable=False),
        sa.Column("value", sa.String(length=200), nullable=False),
        sa.Column("domain_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.CheckConstraint(
            "status IN ('active', 'retired')",
            name="ck_unique_claims_status",
        ),
        sa.ForeignKeyConstraint(["domain_id"], ["domains.id"]),
        sa.Index(
            "ix_unique_claims_entity_type_field_key_value_coalesce_domain",
            "entity_type",
            "field_key",
            "value",
            sa.text("COALESCE(domain_id, 0)"),
            unique=True,
        ),
    )
    # 5. ports -----------------------------------------------------------------
    if not _has_table("ports"):
        op.create_table(
            "ports",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("owner_type", sa.String(length=40), nullable=False),
            sa.Column("owner_id", sa.Integer(), nullable=False),
            sa.Column("port_name", sa.String(length=40), nullable=False),
            sa.Column("port_kind", sa.String(length=20), nullable=False),
            sa.Column("label", sa.String(length=120)),
            sa.Column("notes", sa.Text()),
            sa.CheckConstraint(
                "port_kind IN ('rj45', 'sfp', 'hdmi', 'dp', 'usbc', 'tb', 'power', 'other')",
                name="ck_ports_port_kind",
            ),
            sa.UniqueConstraint("owner_type", "owner_id", "port_name", name="uq_ports_owner_port"),
        )

    # 6. entity_field_defs constraint columns ----------------------------------
    # max_len
    if not _has_column("entity_field_defs", "max_len"):
        op.add_column("entity_field_defs", sa.Column("max_len", sa.Integer(), nullable=True))
    # regex
    if not _has_column("entity_field_defs", "regex"):
        op.add_column("entity_field_defs", sa.Column("regex", sa.String(length=300), nullable=True))
    # enum_values
    if not _has_column("entity_field_defs", "enum_values"):
        op.add_column("entity_field_defs", sa.Column("enum_values", JSONB, nullable=True))
    # default_value
    if not _has_column("entity_field_defs", "default_value"):
        op.add_column("entity_field_defs", sa.Column("default_value", JSONB, nullable=True))
    # unique_scope
    if not _has_column("entity_field_defs", "unique_scope"):
        op.add_column(
            "entity_field_defs",
            sa.Column("unique_scope", sa.String(length=10), nullable=False, server_default="none"),
        )
    # visible_in
    if not _has_column("entity_field_defs", "visible_in"):
        op.add_column(
            "entity_field_defs",
            sa.Column("visible_in", JSONB, nullable=False, server_default=sa.text("'[\"grid\",\"form\"]'::jsonb")),
        )
    # immutable
    if not _has_column("entity_field_defs", "immutable"):
        op.add_column(
            "entity_field_defs",
            sa.Column("immutable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )
    # CHECK constraint for unique_scope
    if not _has_check("entity_field_defs", "ck_entity_field_defs_unique_scope"):
        op.create_check_constraint(
            "ck_entity_field_defs_unique_scope",
            "entity_field_defs",
            "unique_scope IN ('none', 'domain', 'global')",
        )

    # 7. cables TIA-606-D record columns ---------------------------------------
    # legacy columns already exist; we add new columns and FK to ports
    # code is unique, nullable for existing rows
    if not _has_column("cables", "code"):
        op.add_column("cables", sa.Column("code", sa.String(length=20), unique=True))
    if not _has_column("cables", "media"):
        op.add_column("cables", sa.Column("media", sa.String(length=40)))
    if not _has_column("cables", "a_port_id"):
        op.add_column("cables", sa.Column("a_port_id", sa.Integer()))
    if not _has_column("cables", "b_port_id"):
        op.add_column("cables", sa.Column("b_port_id", sa.Integer()))
    if not _has_column("cables", "media_category"):
        op.add_column("cables", sa.Column("media_category", sa.String(length=60)))
    if not _has_column("cables", "pair_or_fiber_count"):
        op.add_column("cables", sa.Column("pair_or_fiber_count", sa.Integer()))
    if not _has_column("cables", "fiber_color"):
        op.add_column("cables", sa.Column("fiber_color", sa.String(length=30)))
    if not _has_column("cables", "termination_hardware"):
        op.add_column("cables", sa.Column("termination_hardware", sa.String(length=60)))
    if not _has_column("cables", "pathway"):
        op.add_column("cables", sa.Column("pathway", sa.String(length=120)))
    if not _has_column("cables", "service_status"):
        op.add_column("cables", sa.Column("service_status", sa.String(length=30)))
    if not _has_column("cables", "test_reference"):
        op.add_column("cables", sa.Column("test_reference", sa.String(length=120)))
    if not _has_column("cables", "install_date"):
        op.add_column("cables", sa.Column("install_date", sa.Date()))
    if not _has_column("cables", "work_order"):
        op.add_column("cables", sa.Column("work_order", sa.String(length=60)))
    if not _has_column("cables", "bundle_id"):
        op.add_column("cables", sa.Column("bundle_id", sa.String(length=60)))
    if not _has_column("cables", "label_printed"):
        op.add_column("cables", sa.Column("label_printed", sa.Boolean(), nullable=False, server_default=sa.text("false")))
    if not _has_column("cables", "reprint_required"):
        op.add_column("cables", sa.Column("reprint_required", sa.Boolean(), nullable=False, server_default=sa.text("false")))

    # foreign keys to ports (a_port_id, b_port_id)
    # create after ports table exists
    if not _has_fk("cables", "fk_cables_a_port_id"):
        op.create_foreign_key("fk_cables_a_port_id", "cables", "ports", ["a_port_id"], ["id"])
    if not _has_fk("cables", "fk_cables_b_port_id"):
        op.create_foreign_key("fk_cables_b_port_id", "cables", "ports", ["b_port_id"], ["id"])

    # 8. generic_entities.domain_id --------------------------------------------
    if not _has_column("generic_entities", "domain_id"):
        op.add_column("generic_entities", sa.Column("domain_id", sa.Integer()))
        op.create_foreign_key("fk_generic_entities_domain_id", "generic_entities", "domains", ["domain_id"], ["id"])

    # 9. power_outlets load link -----------------------------------------------
    if not _has_column("power_outlets", "load_type"):
        op.add_column("power_outlets", sa.Column("load_type", sa.String(length=60)))
    if not _has_column("power_outlets", "load_id"):
        op.add_column("power_outlets", sa.Column("load_id", sa.Integer()))


def downgrade() -> None:
    # Drop foreign keys first
    if _has_fk("power_outlets", "fk_power_outlets_load_type_load_id"):
        op.drop_constraint("fk_power_outlets_load_type_load_id", "power_outlets", type_="foreignkey")
    if _has_fk("generic_entities", "fk_generic_entities_domain_id"):
        op.drop_constraint("fk_generic_entities_domain_id", "generic_entities", type_="foreignkey")
    if _has_fk("cables", "fk_cables_b_port_id"):
        op.drop_constraint("fk_cables_b_port_id", "cables", type_="foreignkey")
    if _has_fk("cables", "fk_cables_a_port_id"):
        op.drop_constraint("fk_cables_a_port_id", "cables", type_="foreignkey")
    if _has_fk("unique_claims", "fk_unique_claims_domain_id"):
        op.drop_constraint("fk_unique_claims_domain_id", "unique_claims", type_="foreignkey")
    if _has_fk("domains", "fk_domains_replaced_by_id"):
        op.drop_constraint("fk_domains_replaced_by_id", "domains", type_="foreignkey")
    if _has_fk("domains", "fk_domains_site_id"):
        op.drop_constraint("fk_domains_site_id", "domains", type_="foreignkey")

    # Drop columns
    if _has_column("power_outlets", "load_id"):
        op.drop_column("power_outlets", "load_id")
    if _has_column("power_outlets", "load_type"):
        op.drop_column("power_outlets", "load_type")
    if _has_column("generic_entities", "domain_id"):
        op.drop_column("generic_entities", "domain_id")
    if _has_column("cables", "reprint_required"):
        op.drop_column("cables", "reprint_required")
    if _has_column("cables", "label_printed"):
        op.drop_column("cables", "label_printed")
    if _has_column("cables", "bundle_id"):
        op.drop_column("cables", "bundle_id")
    if _has_column("cables", "work_order"):
        op.drop_column("cables", "work_order")
    if _has_column("cables", "install_date"):
        op.drop_column("cables", "install_date")
    if _has_column("cables", "test_reference"):
        op.drop_column("cables", "test_reference")
    if _has_column("cables", "service_status"):
        op.drop_column("cables", "service_status")
    if _has_column("cables", "pathway"):
        op.drop_column("cables", "pathway")
    if _has_column("cables", "termination_hardware"):
        op.drop_column("cables", "termination_hardware")
    if _has_column("cables", "fiber_color"):
        op.drop_column("cables", "fiber_color")
    if _has_column("cables", "pair_or_fiber_count"):
        op.drop_column("cables", "pair_or_fiber_count")
    if _has_column("cables", "media_category"):
        op.drop_column("cables", "media_category")
    if _has_column("cables", "b_port_id"):
        op.drop_column("cables", "b_port_id")
    if _has_column("cables", "a_port_id"):
        op.drop_column("cables", "a_port_id")
    if _has_column("cables", "media"):
        op.drop_column("cables", "media")
    if _has_column("cables", "code"):
        op.drop_column("cables", "code")

    # Drop entity_field_defs columns
    if _has_check("entity_field_defs", "ck_entity_field_defs_unique_scope"):
        op.drop_constraint("ck_entity_field_defs_unique_scope", "entity_field_defs", type_="check")
    if _has_column("entity_field_defs", "immutable"):
        op.drop_column("entity_field_defs", "immutable")
    if _has_column("entity_field_defs", "visible_in"):
        op.drop_column("entity_field_defs", "visible_in")
    if _has_column("entity_field_defs", "unique_scope"):
        op.drop_column("entity_field_defs", "unique_scope")
    if _has_column("entity_field_defs", "default_value"):
        op.drop_column("entity_field_defs", "default_value")
    if _has_column("entity_field_defs", "enum_values"):
        op.drop_column("entity_field_defs", "enum_values")
    if _has_column("entity_field_defs", "regex"):
        op.drop_column("entity_field_defs", "regex")
    if _has_column("entity_field_defs", "max_len"):
        op.drop_column("entity_field_defs", "max_len")

    # Drop tables (order matters due to foreign keys)
    if _has_table("ports"):
        op.drop_table("ports")
    if _has_table("unique_claims"):
        op.drop_table("unique_claims")
    if _has_table("label_templates"):
        op.drop_table("label_templates")
    if _has_table("naming_rules"):
        op.drop_table("naming_rules")
    if _has_table("domains"):
        op.drop_table("domains")