"""VLAN numbers become per-site — migration 0040

Issue #33 (multi-site expansion): the global UNIQUE on ``vlans.vlan_id``
(created in migration 0001 as a column-level unique) is dropped so the same
VLAN number can exist on two different sites. Uniqueness within a site is
already enforced by the composite ``uq_vlan_site_vlanid`` (migration 0004)
plus the application-level validator in ``crud._validate_vlan_unique``.

Revision ID: 0040_vlan_number_per_site
Revises: 0039_alert_rules
Create Date: 2026-12-29
"""

from alembic import op
from sqlalchemy import inspect, text


revision = "0040_vlan_number_per_site"
down_revision = "0039_alert_rules"
branch_labels = None
depends_on = None


def _vlan_id_unique_names(conn) -> set[str]:
    """Names of unique constraints/indexes covering ONLY vlan_id.

    The 0001 constraint was created via ``unique=True`` on the column, which
    Postgres auto-named (``vlans_vlan_id_key``), so it must be discovered, not
    hard-coded. ``uq_vlan_site_vlanid`` also covers vlan_id but is per-site —
    it must survive.
    """
    insp = inspect(conn)
    names: set[str] = set()
    for uc in insp.get_unique_constraints("vlans"):
        if uc.get("column_names") == ["vlan_id"]:
            names.add(uc["name"])
    for idx in insp.get_indexes("vlans"):
        if idx.get("unique") and idx.get("column_names") == ["vlan_id"]:
            names.add(idx["name"])
    return names


def upgrade() -> None:
    conn = op.get_bind()
    if not inspect(conn).has_table("vlans"):
        return
    for name in sorted(_vlan_id_unique_names(conn)):
        op.drop_constraint(name, "vlans", type_="unique")


def downgrade() -> None:
    conn = op.get_bind()
    if not inspect(conn).has_table("vlans"):
        return
    # Recreate the global unique only when no duplicate VLAN numbers exist.
    # Failing loudly (instead of silently returning) matters: a downgrade that
    # leaves the schema short of what revision 0039 declares while alembic
    # still stamps the revision makes the version table lie. Data-safe — we
    # never delete or dedupe rows; the operator resolves the duplicates.
    dupes = conn.execute(
        text(
            "SELECT COUNT(*) FROM ("
            " SELECT vlan_id FROM vlans WHERE vlan_id IS NOT NULL"
            " GROUP BY vlan_id HAVING COUNT(*) > 1) d"
        )
    ).scalar() or 0
    if dupes:
        raise RuntimeError(
            f"Cannot downgrade {revision}: {dupes} duplicate vlan_id "
            "(global-unique) groups exist in vlans. Resolve the duplicate "
            "VLAN numbers per site first — no rows will be removed by this "
            "migration."
        )
    op.create_unique_constraint("uq_vlan_global_vlanid", "vlans", ["vlan_id"])
