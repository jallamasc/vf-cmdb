"""Topology diagram endpoints (read-only graph)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, or_, select, func, join, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from .. import models
from ..database import get_session
from ..registry import ENTITY_REGISTRY
from ..ports import _alias_set

router = APIRouter(tags=["topology"])


# Relevant device resource slugs (inventory assets that can appear as nodes)
DEVICE_SLUGS = [
    "network-devices",
    "physical-servers",
    "virtual-machines",
    "containers-apps",
    "workstations",
    "power-devices",
    "patch-panels",
    "generic-entities",
]

# Edge kinds
EDGE_KIND_CABLE = "cable"
EDGE_KIND_INTERFACE = "interface"
EDGE_KIND_VM_HOST = "vm_host"
EDGE_KIND_VLAN = "vlan"

# Hard cap on the rows any single edge query may materialise. Edge derivation is
# bounded by the node set actually returned, and this is the belt-and-braces
# ceiling on top of it (the node cap cannot exceed 10 000).
_EDGE_ROW_CAP = 10000

# Mapping slug -> model
DEVICE_MODELS = {slug: ENTITY_REGISTRY[slug] for slug in DEVICE_SLUGS if slug in ENTITY_REGISTRY}

# Label column priority per model (first existing column is used)
LABEL_COLUMNS = [
    "vf_long_name",
    "vf_short_name",
    "alternative_name",
    "theme_name",
    "friendly_name",
    "label",
    "name",
    "code",
]

# ---------------------------------------------------------------------------
# Helper: resolve (type, id) to canonical slug and node id
# ---------------------------------------------------------------------------
def _canonical_slug(type_str: str) -> str | None:
    """Convert a free-text discriminator (snake_case, kebab-case, table name) to a slug."""
    if not type_str:
        return None
    # Try exact match
    if type_str in ENTITY_REGISTRY:
        return type_str
    # Try replacing underscores with hyphens
    alt = type_str.replace('_', '-')
    if alt in ENTITY_REGISTRY:
        return alt
    # Try removing trailing 's' (plural)
    if type_str.endswith('s'):
        singular = type_str[:-1]
        if singular in ENTITY_REGISTRY:
            return singular
        alt_singular = singular.replace('_', '-')
        if alt_singular in ENTITY_REGISTRY:
            return alt_singular
    # Look through registry for matching table name
    for slug, model in ENTITY_REGISTRY.items():
        if model.__tablename__ == type_str:
            return slug
    return None


async def _node_id_for_device(session: AsyncSession, device_type: str, device_id: int) -> str | None:
    """Return node id for a device, or None if device does not exist."""
    slug = _canonical_slug(device_type)
    if slug is None:
        return None
    model = ENTITY_REGISTRY.get(slug)
    if model is None:
        return None
    obj = await session.get(model, device_id)
    if obj is None:
        return None
    return f"{slug}-{device_id}"


# ---------------------------------------------------------------------------
# Node collection
# ---------------------------------------------------------------------------
async def _fetch_device_nodes(
    session: AsyncSession,
    slug: str,
    site_id: int | None = None,
    rack_id: int | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Return nodes for a specific device type, filtered by site/rack."""
    model = DEVICE_MODELS.get(slug)
    if model is None:
        return []

    # Determine if model has site_id column
    has_site = hasattr(model, 'site_id')
    has_rack = hasattr(model, 'rack_id')
    has_rack_unit = hasattr(model, 'rack_unit')

    # Build select with explicit columns
    columns = [model.id]
    if has_site:
        columns.append(model.site_id)
    if has_rack:
        columns.append(model.rack_id)
    if has_rack_unit:
        columns.append(model.rack_unit)
    # Add label column (first existing)
    label_col = None
    for col in LABEL_COLUMNS:
        if hasattr(model, col):
            label_col = getattr(model, col)
            columns.append(label_col)
            break

    need_join = (site_id is not None and not has_site and has_rack)
    if need_join:
        # Add rack.site_id as rack_site_id
        columns.append(models.Rack.site_id.label('rack_site_id'))

    stmt = select(*columns)

    if need_join:
        # Left join rack on rack_id
        stmt = stmt.join(models.Rack, model.rack_id == models.Rack.id, isouter=True)
        # Apply site filter via rack.site_id
        stmt = stmt.where(models.Rack.site_id == site_id)

    # Apply site filter (if model has site_id)
    if site_id is not None and has_site:
        stmt = stmt.where(model.site_id == site_id)
    # Apply rack filter
    if rack_id is not None and has_rack:
        stmt = stmt.where(model.rack_id == rack_id)

    stmt = stmt.order_by(model.id)
    if limit is not None:
        stmt = stmt.limit(limit)

    result = await session.execute(stmt)
    rows = result.all()

    # Collect rack_ids that need site_id resolution (when join didn't happen)
    rack_ids = []
    for row in rows:
        row_dict = {col.key: getattr(row, col.key) for col in columns}
        node_rack_id = row_dict.get('rack_id')
        node_site_id = row_dict.get('site_id')
        if node_site_id is None and node_rack_id is not None and not need_join:
            rack_ids.append(node_rack_id)

    # Batch fetch rack site_id mapping
    rack_site_map = {}
    if rack_ids:
        rack_ids = list(set(rack_ids))
        stmt_rack = select(models.Rack.id, models.Rack.site_id).where(models.Rack.id.in_(rack_ids))
        rack_results = await session.execute(stmt_rack)
        for rack in rack_results:
            rack_site_map[rack.id] = rack.site_id

    nodes = []
    for row in rows:
        row_dict = {col.key: getattr(row, col.key) for col in columns}
        node_id = f"{slug}-{row_dict['id']}"
        label = row_dict.get(label_col.key) if label_col else None
        if label is None:
            label = f"{slug}#{row_dict['id']}"

        node_site_id = row_dict.get('site_id')
        node_rack_id = row_dict.get('rack_id')
        node_rack_unit = row_dict.get('rack_unit')
        # If join provided rack_site_id, use it
        if need_join:
            rack_site_id = row_dict.get('rack_site_id')
            if rack_site_id is not None:
                node_site_id = rack_site_id

        # If site_id missing but rack_id present, use batch map
        if node_site_id is None and node_rack_id is not None:
            node_site_id = rack_site_map.get(node_rack_id)

        # Apply site filter post-query if needed (when join not possible)
        if site_id is not None and node_site_id != site_id:
            continue
        if rack_id is not None and node_rack_id != rack_id:
            continue

        nodes.append({
            "id": node_id,
            "type": slug,
            "label": str(label),
            "site_id": node_site_id,
            "rack_id": node_rack_id,
            "rack_unit": node_rack_unit,
            "device_type": slug,  # could refine later
        })
    return nodes

async def _fetch_vlan_nodes(
    session: AsyncSession,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Return VLAN nodes."""
    stmt = select(models.Vlan).order_by(models.Vlan.id)
    if limit is not None:
        stmt = stmt.limit(limit)
    result = await session.execute(stmt)
    vlans = result.scalars().all()
    nodes = []
    for vlan in vlans:
        nodes.append({
            "id": f"vlans-{vlan.id}",
            "type": "vlans",
            "label": f"VLAN {vlan.vlan_id}" if vlan.vlan_id else f"VLAN#{vlan.id}",
            "site_id": vlan.site_id,
            "rack_id": None,
            "rack_unit": None,
            "device_type": "vlan",
        })
    return nodes


async def get_nodes(
    session: AsyncSession,
    site_id: int | None = None,
    rack_id: int | None = None,
    device_type: str | None = None,
    edge_kinds: list[str] | None = None,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    """Return all nodes matching the filters, limited to `limit` nodes."""
    nodes = []
    selected_slugs = [device_type] if device_type and device_type in DEVICE_SLUGS else DEVICE_SLUGS
    
    remaining = limit
    for slug in selected_slugs:
        if remaining <= 0:
            break
        chunk = await _fetch_device_nodes(session, slug, site_id, rack_id, limit=remaining)
        nodes.extend(chunk)
        remaining -= len(chunk)
    
    # Add VLAN nodes if VLAN edges are requested
    if edge_kinds and EDGE_KIND_VLAN in edge_kinds and remaining > 0:
        chunk = await _fetch_vlan_nodes(session, limit=remaining)
        nodes.extend(chunk)
        remaining -= len(chunk)
    
    # Ensure deterministic ordering
    nodes.sort(key=lambda n: n['id'])
    # Apply cap (safety)
    if len(nodes) > limit:
        nodes = nodes[:limit]
    return nodes


# ---------------------------------------------------------------------------
# Edge collection
# ---------------------------------------------------------------------------
async def _cable_edges(
    session: AsyncSession,
    node_key_to_id: dict[tuple[str, int], str],
) -> list[dict[str, Any]]:
    """Return edges derived from cables."""
    if not node_key_to_id:
        return []

    # Build list of (owner_type, owner_id) pairs from node keys
    node_keys = list(node_key_to_id.keys())

    # Fetch ports owned by any of the node keys
    port_conditions = or_(
        and_(models.Port.owner_type == slug, models.Port.owner_id == id)
        for slug, id in node_keys
    )
    stmt_ports = select(models.Port).where(port_conditions)
    result_ports = await session.execute(stmt_ports)
    ports = result_ports.scalars().all()
    port_to_owner = {port.id: (port.owner_type, port.owner_id) for port in ports}
    port_ids = set(port_to_owner.keys())

    # Fetch cables where a_port_id or b_port_id in port_ids
    stmt_cables = select(models.Cable).where(
        or_(
            models.Cable.a_port_id.in_(port_ids),
            models.Cable.b_port_id.in_(port_ids),
        )
    )
    # Also include legacy columns where port_a_type/port_a_id in node_keys
    # We'll handle legacy separately by checking each cable later.
    result_cables = await session.execute(stmt_cables)
    cables = result_cables.scalars().all()

    edges = []
    for cable in cables:
        ends = []
        # New port-based ends
        for port_col, port_id in [("a_port_id", cable.a_port_id), ("b_port_id", cable.b_port_id)]:
            if port_id is not None and port_id in port_to_owner:
                owner_type, owner_id = port_to_owner[port_id]
                slug = _canonical_slug(owner_type)
                if slug:
                    key = (slug, owner_id)
                    if key in node_key_to_id:
                        ends.append((node_key_to_id[key], port_col))
        # Legacy ends
        for type_col, id_col in [("port_a_type", "port_a_id"), ("port_b_type", "port_b_id")]:
            type_val = getattr(cable, type_col)
            id_val = getattr(cable, id_col)
            if type_val and id_val is not None:
                slug = _canonical_slug(type_val)
                if slug:
                    key = (slug, id_val)
                    if key in node_key_to_id:
                        ends.append((node_key_to_id[key], type_col))
        # Deduplicate ends by node id
        unique_ends = list({node_id for node_id, _ in ends})
        if len(unique_ends) == 2:
            src, tgt = unique_ends[0], unique_ends[1]
            # Filter self-loop edges
            if src == tgt:
                continue
            edges.append({
                "id": f"cable-{cable.id}",
                "kind": EDGE_KIND_CABLE,
                "source": src,
                "target": tgt,
                "label": cable.label,
            })
        # If only one end, cable is dangling (ignore)
    return edges
async def _interface_edges(
    session: AsyncSession,
    node_key_to_id: dict[tuple[str, int], str],
) -> list[dict[str, Any]]:
    """Return edges derived from DeviceInterface connected_* fields."""
    if not node_key_to_id:
        return []

    # Group node keys by slug
    ids_by_slug: dict[str, set[int]] = {}
    for slug, id_ in node_key_to_id.keys():
        ids_by_slug.setdefault(slug, set()).add(id_)

    # Build list of (type_string, id) tuples for all possible type spellings
    type_id_tuples = []
    network_ids = ids_by_slug.get("network-devices", set())
    for slug, ids in ids_by_slug.items():
        aliases = _alias_set(slug)
        for alias in aliases:
            for id_ in ids:
                type_id_tuples.append((alias, id_))

    # Build WHERE condition
    from sqlalchemy import or_, tuple_
    condition = or_(
        tuple_(models.DeviceInterface.owner_device_type, models.DeviceInterface.owner_device_id).in_(type_id_tuples),
        tuple_(models.DeviceInterface.connected_device_type, models.DeviceInterface.connected_device_id).in_(type_id_tuples),
    )
    # Include legacy network_device_id fallback
    if network_ids:
        condition = or_(
            condition,
            models.DeviceInterface.owner_device_type.is_(None) & models.DeviceInterface.network_device_id.in_(network_ids),
        )

    stmt = (
        select(models.DeviceInterface)
        .where(condition)
        .order_by(models.DeviceInterface.id)
        .limit(_EDGE_ROW_CAP)
    )
    result = await session.execute(stmt)
    ifaces = result.scalars().all()

    edges = []
    for iface in ifaces:
        # Determine owner
        from ..ports import interface_owner
        owner_type, owner_id = interface_owner(iface)
        if not owner_type or not owner_id:
            continue
        owner_slug = _canonical_slug(owner_type)
        if not owner_slug:
            continue
        owner_key = (owner_slug, owner_id)
        if owner_key not in node_key_to_id:
            continue
        src_id = node_key_to_id[owner_key]

        # Connected device
        if iface.connected_device_type and iface.connected_device_id:
            target_slug = _canonical_slug(iface.connected_device_type)
            if target_slug:
                target_key = (target_slug, iface.connected_device_id)
                if target_key in node_key_to_id:
                    tgt_id = node_key_to_id[target_key]
                    # Filter self-loop edges
                    if src_id == tgt_id:
                        continue
                    edges.append({
                        "id": f"interface-{iface.id}",
                        "kind": EDGE_KIND_INTERFACE,
                        "source": src_id,
                        "target": tgt_id,
                        "label": iface.description,
                    })
    return edges


async def _vm_host_edges(
    session: AsyncSession,
    node_key_to_id: dict[tuple[str, int], str],
) -> list[dict[str, Any]]:
    """Return edges from VirtualMachine to host PhysicalServer."""
    if not node_key_to_id:
        return []

    # Bound the query to the node set actually being returned: only VMs that are
    # in the graph AND whose host is too can ever produce an edge, so the scan is
    # capped by the node limit instead of walking the whole table (a request with
    # limit=1 used to read every VM row).
    vm_ids = {i for slug, i in node_key_to_id if slug == "virtual-machines"}
    host_ids = {i for slug, i in node_key_to_id if slug == "physical-servers"}
    if not vm_ids or not host_ids:
        return []

    stmt = (
        select(models.VirtualMachine)
        .where(
            models.VirtualMachine.id.in_(vm_ids),
            models.VirtualMachine.host_server_id.in_(host_ids),
        )
        .order_by(models.VirtualMachine.id)
        .limit(_EDGE_ROW_CAP)
    )
    result = await session.execute(stmt)
    vms = result.scalars().all()

    edges = []
    for vm in vms:
        if not vm.host_server_id:
            continue
        vm_key = ("virtual-machines", vm.id)
        host_key = ("physical-servers", vm.host_server_id)
        if vm_key in node_key_to_id and host_key in node_key_to_id:
            edges.append({
                "id": f"vm-host-{vm.id}",
                "kind": EDGE_KIND_VM_HOST,
                "source": node_key_to_id[vm_key],
                "target": node_key_to_id[host_key],
                "label": None,
            })
    return edges


async def _vlan_edges(
    session: AsyncSession,
    node_key_to_id: dict[tuple[str, int], str],
) -> list[dict[str, Any]]:
    """Return edges from interface owners to VLAN nodes."""
    if not node_key_to_id:
        return []
    
    # Separate VLAN keys and device keys
    vlan_keys = [(slug, id) for slug, id in node_key_to_id.keys() if slug == "vlans"]
    device_keys = [(slug, id) for slug, id in node_key_to_id.keys() if slug != "vlans"]
    
    if not vlan_keys or not device_keys:
        return []
    
    vlan_ids = [id for slug, id in vlan_keys]
    
    # Fetch memberships for these VLANs
    stmt_mem = select(models.InterfaceVlanMembership).where(
        models.InterfaceVlanMembership.vlan_id.in_(vlan_ids)
    )
    result_mem = await session.execute(stmt_mem)
    memberships = result_mem.scalars().all()
    
    interface_ids = [mem.interface_id for mem in memberships]
    if not interface_ids:
        return []
    
    # Batch fetch interfaces
    stmt_ifaces = select(models.DeviceInterface).where(
        models.DeviceInterface.id.in_(interface_ids)
    )
    result_ifaces = await session.execute(stmt_ifaces)
    ifaces = result_ifaces.scalars().all()
    iface_by_id = {iface.id: iface for iface in ifaces}
    
    # Build mapping from owner key to node id for device keys
    device_key_to_node_id = {key: node_key_to_id[key] for key in device_keys if key in node_key_to_id}
    
    edges = []
    for mem in memberships:
        iface = iface_by_id.get(mem.interface_id)
        if not iface:
            continue
        # Determine owner
        from ..ports import interface_owner
        owner_type, owner_id = interface_owner(iface)
        if not owner_type or not owner_id:
            continue
        owner_slug = _canonical_slug(owner_type)
        if not owner_slug:
            continue
        owner_key = (owner_slug, owner_id)
        if owner_key not in device_key_to_node_id:
            continue
        src_id = device_key_to_node_id[owner_key]
        # VLAN node
        vlan_key = ("vlans", mem.vlan_id)
        if vlan_key not in node_key_to_id:
            continue
        tgt_id = node_key_to_id[vlan_key]
        edges.append({
            "id": f"vlan-membership-{mem.id}",
            "kind": EDGE_KIND_VLAN,
            "source": src_id,
            "target": tgt_id,
            "label": "tagged" if mem.tagged else "untagged",
        })
    return edges
async def get_edges(
    session: AsyncSession,
    nodes: list[dict[str, Any]],
    edge_kinds: list[str],
) -> list[dict[str, Any]]:
    """Return edges of the requested kinds, limited to the given nodes."""
    # Build mapping from (type, id) to node id
    node_key_to_id = {}
    for n in nodes:
        # parse id like "network-devices-123"
        type_part, _, id_part = n["id"].rpartition("-")
        # type_part could be empty; use n["type"]
        node_type = n["type"]
        try:
            node_id = int(id_part)
        except ValueError:
            continue
        node_key_to_id[(node_type, node_id)] = n["id"]
    
    edges = []
    if EDGE_KIND_CABLE in edge_kinds:
        edges.extend(await _cable_edges(session, node_key_to_id))
    if EDGE_KIND_INTERFACE in edge_kinds:
        edges.extend(await _interface_edges(session, node_key_to_id))
    if EDGE_KIND_VM_HOST in edge_kinds:
        edges.extend(await _vm_host_edges(session, node_key_to_id))
    if EDGE_KIND_VLAN in edge_kinds:
        edges.extend(await _vlan_edges(session, node_key_to_id))
    
    # Deduplicate edges (same kind, source, target)
    seen = set()
    deduped = []
    for e in edges:
        key = (e["kind"], e["source"], e["target"])
        if key not in seen:
            seen.add(key)
            deduped.append(e)
    return deduped


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------
@router.get("/topology")
async def topology(
    site_id: int | None = Query(None, description="Filter by site"),
    rack_id: int | None = Query(None, description="Filter by rack"),
    device_type: str | None = Query(None, description="Filter by device type slug"),
    edge_kind: list[str] = Query(
        [EDGE_KIND_CABLE, EDGE_KIND_INTERFACE, EDGE_KIND_VM_HOST, EDGE_KIND_VLAN],
        description="Which edge kinds to include",
    ),
    limit: int = Query(5000, ge=1, le=10000, description="Maximum number of nodes to return (capped at 10000)"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Return the network topology graph (nodes + edges)."""
    nodes = await get_nodes(session, site_id, rack_id, device_type, edge_kind, limit)
    edges = await get_edges(session, nodes, edge_kind)
    return {"nodes": nodes, "edges": edges}