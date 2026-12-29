"""Special endpoints: dashboard, IPAM, naming, changelog, Ansible, facts."""

from __future__ import annotations

import ipaddress
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import (
    abbrev,
    airports,
    bitwarden_client,
    bitwarden_cli_client,
    bitwarden_resolver,
    crud,
    devices,
    endoflife_client,
    icecat_client,
    models,
    naming,
    photos,
    ports,
    search_client,
    semaphore_client,
    stencil_library,
    stencil_sources,
    stencils,
    themes,
    updates,
    vendor_stencils,
)
from ..config import settings
from ..database import get_session
from ..registry import ENTITY_REGISTRY
from ..version import get_version_info

# Device tables that carry a naming prefix + sequence number.
_SEQUENCE_MODELS = [
    models.NetworkDevice,
    models.PhysicalServer,
    models.VirtualMachine,
    models.ContainerApp,
    models.Workstation,
]

router = APIRouter(tags=["special"])


# ---------------------------------------------------------------------------
# Version awareness + one-click update (FEAT-002)
#
# These concrete paths live in special.router, which main.py registers BEFORE
# the generic "/{resource}/{item_id}" catch-all, so "meta"/"admin" are never
# read as a {resource}. The browser calls these endpoints; the backend does the
# GitHub lookup server-side (the browser never calls api.github.com directly).
# ---------------------------------------------------------------------------
@router.get("/meta/version")
async def meta_version() -> dict[str, Any]:
    """Return the running version plus the latest GitHub release, if reachable.

    ``latest`` is null and ``updateAvailable`` is false whenever the GitHub
    lookup is unavailable (silent-on-failure, NFR 1) — this endpoint never
    raises for an upstream failure.
    """
    info = get_version_info()
    latest_tag = await updates.latest_release_tag()  # cached, bounded, never raises
    latest = updates._normalize_tag(latest_tag)  # "v1.6.0" -> "1.6.0" or None
    update_available = updates.is_newer(latest, info.version) if latest else False
    return {
        "version": info.version,
        "gitSha": info.git_sha,
        "builtAt": info.built_at,
        "latest": latest,
        "latestTag": latest_tag,
        "updateAvailable": update_available,
    }

@router.get("/meta/backup-status")
async def backup_status() -> dict[str, Any]:
    """Return the last backup status, or unknown if no status file exists."""
    return updates._read_backup_status()

@router.post("/admin/update")
async def request_update() -> dict[str, Any]:
    """Request an update by writing the marker file the host .path unit watches.

    The container NEVER calls podman/systemctl — it only writes the marker.
    ``to_tag`` is advisory; the host always follows ``:latest``. Returns the
    current status (default state ``"requested"`` until the host script writes
    its first ``running`` status). A 503 means the shared update directory is
    not mounted/writable.
    """
    latest_tag = await updates.latest_release_tag()
    try:
        updates.write_marker(latest_tag)
    except OSError:
        raise HTTPException(
            status_code=503,
            detail="Update directory not writable; is /var/lib/vf-cmdb mounted?",
        ) from None
    return updates._read_status(default_state="requested")


@router.get("/admin/update/status")
async def update_status() -> dict[str, Any]:
    """Return the host-written update status, or ``idle`` if no status yet."""
    return updates._read_status(default_state="idle")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
async def _count(session: AsyncSession, model) -> int:
    result = await session.execute(select(func.count()).select_from(model))
    return int(result.scalar() or 0)


async def _breakdown(session: AsyncSession, group_col) -> dict[str, int]:
    """Count rows grouped by a plain (non-FK) column, e.g. a zone string."""
    rows = (await session.execute(select(group_col, func.count()).group_by(group_col))).all()
    return {(str(key) if key is not None else "(unset)"): int(count) for key, count in rows}


async def _breakdown_by_lookup(session: AsyncSession, group_col, lookup_model) -> dict[str, int]:
    """Count rows grouped by a FK id column, keyed by the lookup's abbreviation.

    Two cheap queries (group-by-id, then one lookup fetch) instead of a join,
    so this stays simple and works with any ``LookupMixin`` table.
    """
    rows = (await session.execute(select(group_col, func.count()).group_by(group_col))).all()
    ids = [key for key, _ in rows if key is not None]
    labels: dict[int, str] = {}
    if ids:
        lookup_rows = (
            (await session.execute(select(lookup_model).where(lookup_model.id.in_(ids))))
            .scalars()
            .all()
        )
        labels = {r.id: (r.full_name or r.abbreviation or str(r.id)) for r in lookup_rows}
    out: dict[str, int] = {}
    for key, count in rows:
        label = labels.get(key, "(unset)") if key is not None else "(unset)"
        out[label] = out.get(label, 0) + int(count)
    return out


async def _avg_subnet_utilization(session: AsyncSession) -> float:
    """Rough average IPv4 subnet utilisation across every subnet with a CIDR."""
    subnets = (
        (
            await session.execute(
                select(models.SubnetIpv4).where(models.SubnetIpv4.network_cidr.isnot(None))
            )
        )
        .scalars()
        .all()
    )
    if not subnets:
        return 0.0
    used = await _used_ipv4(session)
    pct_values: list[float] = []
    for s in subnets:
        try:
            net = ipaddress.ip_network(str(s.network_cidr), strict=False)
        except ValueError:
            continue
        total = net.num_addresses - 2 if net.num_addresses > 2 else net.num_addresses
        if total <= 0:
            continue
        in_net = len([u for u in used if ipaddress.ip_address(u) in net])
        pct_values.append(in_net / total * 100)
    return round(sum(pct_values) / len(pct_values), 1) if pct_values else 0.0


@router.get("/dashboard/summary")
async def dashboard_summary(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    counts = {
        "sites": await _count(session, models.Site),
        "racks": await _count(session, models.Rack),
        "network_devices": await _count(session, models.NetworkDevice),
        "physical_servers": await _count(session, models.PhysicalServer),
        "virtual_machines": await _count(session, models.VirtualMachine),
        "containers_apps": await _count(session, models.ContainerApp),
        "workstations": await _count(session, models.Workstation),
        "vlans": await _count(session, models.Vlan),
        "subnets_ipv4": await _count(session, models.SubnetIpv4),
        "subnets_ipv6": await _count(session, models.SubnetIpv6),
        "ip_assignments": await _count(session, models.IpAssignment),
    }
    recent = await session.execute(
        select(models.ChangeLog).order_by(models.ChangeLog.changed_at.desc()).limit(15)
    )
    recent_changes = [crud.to_dict(c) for c in recent.scalars().all()]

    # Req 2.1: a small per-type breakdown so a Dashboard card is more than a
    # bare count. Kept intentionally cheap (a handful of grouped counts).
    since_24h = datetime.now(UTC) - timedelta(hours=24)
    changes_24h = await session.execute(
        select(func.count())
        .select_from(models.ChangeLog)
        .where(models.ChangeLog.changed_at >= since_24h)
    )
    breakdowns: dict[str, dict[str, Any]] = {
        "network_devices": await _breakdown_by_lookup(
            session, models.NetworkDevice.device_type_id, models.NetworkDeviceType
        ),
        "physical_servers": await _breakdown_by_lookup(
            session, models.PhysicalServer.role_id, models.DeviceRole
        ),
        "vlans": await _breakdown(session, models.Vlan.zone),
        "subnets_ipv4": {
            "avg utilisation %": await _avg_subnet_utilization(session),
        },
        "sites": {
            "changes (24h)": int(changes_24h.scalar() or 0),
        },
    }
    return {"counts": counts, "recent_changes": recent_changes, "breakdowns": breakdowns}


# ---------------------------------------------------------------------------
# Changelog
# ---------------------------------------------------------------------------
@router.get("/changelog")
async def changelog(
    table_name: str | None = None,
    record_id: int | None = None,
    change_source: str | None = None,
    limit: int = Query(500, le=5000),
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    stmt = select(models.ChangeLog).order_by(models.ChangeLog.changed_at.desc())
    if table_name:
        stmt = stmt.where(models.ChangeLog.table_name == table_name)
    if record_id is not None:
        stmt = stmt.where(models.ChangeLog.record_id == record_id)
    if change_source:
        stmt = stmt.where(models.ChangeLog.change_source == change_source)
    stmt = stmt.limit(limit).offset(offset)
    result = await session.execute(stmt)
    return [crud.to_dict(c) for c in result.scalars().all()]


# ---------------------------------------------------------------------------
# IPAM: next available IP
# ---------------------------------------------------------------------------
async def _used_ipv4(session: AsyncSession) -> set[str]:
    used: set[str] = set()
    for model, field in [
        (models.IpAssignment, "ipv4_address"),
        (models.SubnetRoleAssignment, "ipv4_address"),
        (models.NetworkDevice, "management_ipv4"),
        (models.PhysicalServer, "management_ipv4"),
        (models.PhysicalServer, "ilo_ipmi_ipv4"),
        (models.VirtualMachine, "management_ipv4"),
        (models.ContainerApp, "ipv4_address"),
        (models.Workstation, "management_ipv4"),
    ]:
        col = getattr(model, field)
        result = await session.execute(select(col).where(col.isnot(None)))
        for value in result.scalars().all():
            if value:
                used.add(str(value).split("/")[0])
    return used


@router.get("/ipam/subnets/{subnet_id}/next-ip")
async def next_ip(
    subnet_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    subnet = await session.get(models.SubnetIpv4, subnet_id)
    if subnet is None or not subnet.network_cidr:
        raise HTTPException(status_code=404, detail="Subnet not found or has no CIDR")
    try:
        net = ipaddress.ip_network(str(subnet.network_cidr), strict=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid subnet CIDR") from exc

    used = await _used_ipv4(session)
    range_from = (
        ipaddress.ip_address(str(subnet.range_from).split("/")[0])
        if subnet.range_from
        else next(net.hosts(), None)
    )
    range_to = ipaddress.ip_address(str(subnet.range_to).split("/")[0]) if subnet.range_to else None
    for host in net.hosts():
        if range_from and host < range_from:
            continue
        if range_to and host > range_to:
            break
        if str(host) not in used:
            return {
                "subnet_id": subnet_id,
                "network": str(net),
                "next_ip": str(host),
                "used_count": len([u for u in used if ipaddress.ip_address(u) in net]),
            }
    raise HTTPException(status_code=409, detail="No free IP available in subnet")


@router.get("/ipam/subnets/{subnet_id}/utilization")
async def subnet_utilization(
    subnet_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    subnet = await session.get(models.SubnetIpv4, subnet_id)
    if subnet is None or not subnet.network_cidr:
        raise HTTPException(status_code=404, detail="Subnet not found")
    net = ipaddress.ip_network(str(subnet.network_cidr), strict=False)
    used = await _used_ipv4(session)
    in_net = [u for u in used if ipaddress.ip_address(u) in net]
    total = net.num_addresses - 2 if net.num_addresses > 2 else net.num_addresses
    # Reservations that fall inside this subnet (includes the locked gateway).
    res_rows = (
        (
            await session.execute(
                select(models.SubnetRoleAssignment.ipv4_address).where(
                    models.SubnetRoleAssignment.subnet_ipv4_id == subnet_id,
                    models.SubnetRoleAssignment.ipv4_address.isnot(None),
                )
            )
        )
        .scalars()
        .all()
    )
    reserved_used = len(
        [r for r in res_rows if r and ipaddress.ip_address(str(r).split("/")[0]) in net]
    )
    return {
        "subnet_id": subnet_id,
        "network": str(net),
        "total_usable": total,
        "used": len(in_net),
        "reserved_count": int(subnet.reserved_count or 0),
        "reserved_used": reserved_used,
        "reservation_anchor": subnet.reservation_anchor or "from_end",
        "utilization_pct": round(len(in_net) / total * 100, 1) if total else 0,
    }


# ---------------------------------------------------------------------------
# IPAM: reservations (reserved pool management)
# ---------------------------------------------------------------------------
def _reservation_dict(r: models.SubnetRoleAssignment) -> dict[str, Any]:
    return {
        "id": r.id,
        "subnet_ipv4_id": r.subnet_ipv4_id,
        "subnet_ipv6_id": r.subnet_ipv6_id,
        "role": r.role,
        "label": r.label,
        "ipv4_address": str(r.ipv4_address) if r.ipv4_address else None,
        "ipv6_address": str(r.ipv6_address) if r.ipv6_address else None,
        "is_locked": bool(r.is_locked),
        "notes": r.notes,
    }


async def _resolve_subnet(session: AsyncSession, subnet_id: int, family: str):
    """Return (subnet, family) where family is 'ipv4' or 'ipv6'.

    IPv4 and IPv6 subnets live in separate tables with independent id spaces, so
    the caller disambiguates with ``family`` (defaults to ipv4).
    """
    if family == "ipv6":
        subnet = await session.get(models.SubnetIpv6, subnet_id)
        return subnet, "ipv6"
    subnet = await session.get(models.SubnetIpv4, subnet_id)
    return subnet, "ipv4"


@router.get("/ipam/subnets/{subnet_id}/reservations")
async def list_reservations(
    subnet_id: int,
    family: str = Query("ipv4", pattern="^(ipv4|ipv6)$"),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    subnet, fam = await _resolve_subnet(session, subnet_id, family)
    if subnet is None:
        raise HTTPException(status_code=404, detail="Subnet not found")
    id_col = (
        models.SubnetRoleAssignment.subnet_ipv4_id
        if fam == "ipv4"
        else models.SubnetRoleAssignment.subnet_ipv6_id
    )
    rows = (
        (
            await session.execute(
                select(models.SubnetRoleAssignment)
                .where(id_col == subnet_id)
                .order_by(models.SubnetRoleAssignment.id)
            )
        )
        .scalars()
        .all()
    )
    return [_reservation_dict(r) for r in rows]


@router.post("/ipam/subnets/{subnet_id}/reservations")
async def create_reservation(
    subnet_id: int,
    payload: dict[str, Any],
    family: str = Query("ipv4", pattern="^(ipv4|ipv6)$"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    subnet, fam = await _resolve_subnet(session, subnet_id, family)
    if subnet is None:
        raise HTTPException(status_code=404, detail="Subnet not found")

    addr_key = "ipv4_address" if fam == "ipv4" else "ipv6_address"
    id_col = (
        models.SubnetRoleAssignment.subnet_ipv4_id
        if fam == "ipv4"
        else models.SubnetRoleAssignment.subnet_ipv6_id
    )
    raw_addr = payload.get(addr_key) or payload.get("address")
    if not raw_addr:
        raise HTTPException(status_code=422, detail=f"{addr_key} is required")
    addr = str(raw_addr).split("/")[0]

    # Validate the address is inside the subnet.
    if subnet.network_cidr:
        try:
            net = ipaddress.ip_network(str(subnet.network_cidr), strict=False)
            ip_obj = ipaddress.ip_address(addr)
            if ip_obj not in net:
                raise HTTPException(
                    status_code=422,
                    detail=f"{addr} is not inside subnet {net}",
                )
            if ip_obj == net.network_address or (
                net.num_addresses > 1 and ip_obj == net.broadcast_address
            ):
                raise HTTPException(
                    status_code=422,
                    detail=f"{addr} is the network/broadcast address",
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid CIDR/address") from exc

    existing = (
        (await session.execute(select(models.SubnetRoleAssignment).where(id_col == subnet_id)))
        .scalars()
        .all()
    )

    # Duplicate check.
    for r in existing:
        cur = getattr(r, addr_key)
        if cur and str(cur).split("/")[0] == addr:
            raise HTTPException(status_code=409, detail=f"{addr} is already reserved")

    # Ceiling: manual (non-locked) reservations may not exceed reserved_count.
    ceiling = int(subnet.reserved_count or 0)
    manual = [r for r in existing if not r.is_locked]
    if len(manual) >= ceiling:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Reservation ceiling reached ({ceiling}). Increase the "
                "segment's reserved_count to add more reservations."
            ),
        )

    reservation = models.SubnetRoleAssignment(
        role=payload.get("role") or "reserved",
        label=payload.get("label"),
        is_locked=bool(payload.get("is_locked", False)),
        notes=payload.get("notes"),
    )
    setattr(reservation, "subnet_ipv4_id" if fam == "ipv4" else "subnet_ipv6_id", subnet_id)
    setattr(reservation, addr_key, addr)
    session.add(reservation)
    await session.flush()
    await crud._log(
        session,
        "subnet_role_assignments",
        reservation.id,
        addr_key,
        None,
        addr,
        "web_ui",
    )
    await session.commit()
    await session.refresh(reservation)
    return _reservation_dict(reservation)


@router.delete("/ipam/subnets/{subnet_id}/reservations/{reservation_id}")
async def delete_reservation(
    subnet_id: int,
    reservation_id: int,
    family: str = Query("ipv4", pattern="^(ipv4|ipv6)$"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    reservation = await session.get(models.SubnetRoleAssignment, reservation_id)
    if reservation is None:
        raise HTTPException(status_code=404, detail="Reservation not found")
    if reservation.is_locked:
        raise HTTPException(
            status_code=409,
            detail="Locked reservations (e.g. the gateway) cannot be deleted.",
        )
    addr = reservation.ipv4_address or reservation.ipv6_address
    await crud._log(
        session,
        "subnet_role_assignments",
        reservation_id,
        "__deleted__",
        str(addr) if addr else None,
        None,
        "web_ui",
    )
    await session.delete(reservation)
    await session.commit()
    return {"deleted": True, "id": reservation_id}


@router.get("/ipam/subnets/{subnet_id}/next-reserved")
async def next_reserved_ip(
    subnet_id: int,
    family: str = Query("ipv4", pattern="^(ipv4|ipv6)$"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Return the next free reservation IP honouring the segment anchor.

    ``from_end`` (default): walk hosts from the top of the subnet downwards
    (e.g. /24 -> .254, .253, ...), skipping the broadcast address. ``from_start``:
    walk upwards from the first host. Skips the network/broadcast, the gateway,
    existing reservations and any already-assigned host addresses (gap-aware).
    """
    subnet, fam = await _resolve_subnet(session, subnet_id, family)
    if subnet is None or not subnet.network_cidr:
        raise HTTPException(status_code=404, detail="Subnet not found or has no CIDR")
    try:
        net = ipaddress.ip_network(str(subnet.network_cidr), strict=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid subnet CIDR") from exc

    if fam == "ipv4":
        used = await _used_ipv4(session)
    else:
        used = set()
        col = models.SubnetRoleAssignment.ipv6_address
        rows = (await session.execute(select(col).where(col.isnot(None)))).scalars().all()
        for v in rows:
            if v:
                used.add(str(v).split("/")[0])
        col2 = models.IpAssignment.ipv6_address
        rows2 = (await session.execute(select(col2).where(col2.isnot(None)))).scalars().all()
        for v in rows2:
            if v:
                used.add(str(v).split("/")[0])

    anchor = (subnet.reservation_anchor or "from_end").lower()
    hosts = list(net.hosts())
    if anchor == "from_end":
        hosts = list(reversed(hosts))
    for host in hosts:
        if str(host) not in used:
            return {
                "subnet_id": subnet_id,
                "family": fam,
                "network": str(net),
                "anchor": anchor,
                # `ip` is the documented key; `next_reserved_ip` retained for
                # backward compatibility with earlier callers.
                "ip": str(host),
                "next_reserved_ip": str(host),
            }
    raise HTTPException(status_code=409, detail="No free reservation IP available")


# ---------------------------------------------------------------------------
# Naming generator
# ---------------------------------------------------------------------------
@router.get("/naming/generate")
async def naming_generate(
    request: Request,
    entity_type: str = "",
    organization: str = "",
    cloud: str = "",
    region: str = "",
    campus: str = "",
    building: str = "",
    floor_section: str = "",
    rack: str = "",
    device_type: str = "",
    brand: str = "",
    role: str = "",
    os_family: str = "",
    consecutive: str = "",
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Generate the names an entity would get, without writing anything.

    Two modes:

    * **entity_type given** (UX-4) — every other query parameter is read as a
      model column (``site_id``, ``organization_id``, ``code``, …). The values
      are fed to the very same generator used on create/update, so the live
      preview shown in the UI cannot drift from what gets persisted. Levels
      outside the naming chain (floor / room) return ``null`` names plus the
      readable location ``path``.
    * **no entity_type** — the original abbreviation-joining behaviour, kept so
      existing callers keep working.
    """
    if entity_type:
        # Everything except entity_type is treated as a model column; empty
        # values are dropped so a half-filled form still previews what it can.
        values: dict[str, Any] = {
            key: raw
            for key, raw in request.query_params.items()
            if key != "entity_type" and raw != ""
        }
        try:
            return await naming.preview_names(session, entity_type, values)
        except KeyError as exc:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unknown entity_type '{entity_type}'. Known values: "
                    + ", ".join(sorted(naming.PREVIEW_MODELS))
                ),
            ) from exc

    site_long = "".join([organization, cloud, region, campus, building, floor_section]).upper()
    short = "".join([device_type, brand, role, os_family, consecutive]).lower()
    vf_long = f"{site_long}{rack.upper()}{short.upper()}"
    return {
        "site_long_name": site_long,
        "vf_short_name": short,
        "vf_long_name": vf_long,
        "tia606b_name": vf_long,
    }


# ---------------------------------------------------------------------------
# FEAT-1: automatic site code
# ---------------------------------------------------------------------------
@router.get("/naming/site-code")
async def naming_site_code(
    org_id: int | None = None,
    campus_id: int | None = None,
    region_id: int | None = None,
    site_id: int | None = None,
    cloud_id: int | None = None,
    building_id: int | None = None,
    floor_section_id: int | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Derive the automatic ``simple_name`` for a site (e.g. ``vfhmcc1``).

    Bug fix (round 4) — the code is now the exact same conformation
    ``vf_short_name`` itself uses (organization + cloud + region + campus
    + building + floor/section, greedily packed, see
    ``naming._short_name_prefix``) plus a trailing sequence number, not a
    separately-derived org+campus+region-only value. ``cloud_id``/
    ``building_id``/``floor_section_id`` are optional so an existing
    caller that only ever tracked org/campus/region keeps working — those
    two levels just don't contribute to the preview if omitted. Pass
    ``site_id`` when editing an existing site so its own code is not
    counted as taken. Nothing is written — this is a pure preview used by
    the tri-mode selector.
    """
    code = await naming.auto_site_code(
        session,
        org_id,
        campus_id,
        region_id,
        exclude_site_id=site_id,
        cloud_id=cloud_id,
        building_id=building_id,
        floor_section_id=floor_section_id,
    )
    return {
        "org_id": org_id,
        "campus_id": campus_id,
        "region_id": region_id,
        "site_code": code,
        # Which pickers still have to be filled in for a full code.
        "missing": [
            field
            for field, value in (
                ("org_id", org_id),
                ("campus_id", campus_id),
                ("region_id", region_id),
            )
            if value is None
        ],
        "complete": bool(code) and None not in (org_id, campus_id, region_id),
    }


# ---------------------------------------------------------------------------
# ADR‑002: naming‑rules dry‑run
# ---------------------------------------------------------------------------
@router.get("/naming-rules/{item_id}/dry-run")
async def dry_run_naming_rule(
    item_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Render a naming rule's template with placeholder values, without persisting."""
    rule = await session.get(models.NamingRule, item_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Naming rule not found")
    # Placeholder values for demonstration
    placeholders = {
        "class": "rk",
        "brand": "hpe",
        "sequence": 1,
        "domain": "HQ",
        "site": "vfhm",
        "rack": "A01",
        "unit": "U42",
    }
    try:
        rendered = rule.template.format(**placeholders)
    except KeyError as e:
        rendered = f"[Missing placeholder {e}]"
    return {
        "id": rule.id,
        "entity_type": rule.entity_type,
        "rule_kind": rule.rule_kind,
        "template": rule.template,
        "separator": rule.separator,
        "max_length": rule.max_length,
        "enabled": rule.enabled,
        "rendered_example": rendered,
        "placeholders_used": list(placeholders.keys()),
    }


# ---------------------------------------------------------------------------
# FEAT-3: themed fun names
# ---------------------------------------------------------------------------
@router.get("/naming/theme-names")
async def naming_theme_names(
    category: str = "",
    q: str = "",
    limit: int = 200,
) -> dict[str, Any]:
    """Search the built-in themed name catalogues.

    ``category`` is one of ``star_wars``, ``greek_mythology``,
    ``mountain_peaks`` or ``space_missions`` (omit it to search all of them);
    ``q`` filters case/accent insensitively with prefix matches ranked first.
    """
    results = themes.search(category or None, q, limit)
    return {
        "category": category or None,
        "q": q,
        "categories": themes.categories(),
        "count": len(results),
        "names": results,
    }


# ---------------------------------------------------------------------------
# FEAT-5: airport (IATA) code lookup for datacenters
# ---------------------------------------------------------------------------
@router.get("/naming/airport-code")
async def naming_airport_code(
    city: str = "",
    limit: int = 25,
    country: str = "",
) -> dict[str, Any]:
    """Resolve a city to the IATA code of its main airport.

    Returns the best match plus ``alternatives`` (cities such as London or
    Tokyo have several airports) and ``matches`` for autocomplete lists. An
    empty ``city`` returns suggestions instead of an error so the field can
    show options before the user types.

    Phase 5 Task 30 (Req 25.2) — an optional ``country`` scopes ``matches``
    (and the resolved best match) to that country only, so the frontend's
    City field can offer/accept just the cities that actually belong there.
    """
    resolved = (
        airports.lookup_city(city, country)
        if city
        else {
            "city": city,
            "iata_code": None,
            "airport": None,
            "country": None,
            "alternatives": [],
        }
    )
    return {
        "query": city,
        "city": resolved["city"],
        "iata_code": resolved["iata_code"],
        "airport": resolved["airport"],
        "country": resolved["country"],
        "alternatives": resolved["alternatives"],
        "matches": airports.search(city, limit, country),
    }


@router.get("/naming/airport-countries")
async def naming_airport_countries() -> dict[str, list[str]]:
    """List every country in the built-in airport catalogue.

    Phase 5 Task 30 (Req 25.1) — powers the "Country" selector the City
    field now requires before it will accept any input.
    """
    return {"countries": airports.countries()}


# ---------------------------------------------------------------------------
# Naming: abbreviation preview + global uniqueness check
# ---------------------------------------------------------------------------
@router.get("/naming/preview")
async def naming_preview(
    full_name: str = "",
    trim_mode: str = "manual",
    case_enforcement: str = "mixed",
) -> dict[str, str]:
    """Preview the abbreviation derived from a full name by trim mode + case."""
    return {
        "full_name": full_name,
        "trim_mode": trim_mode,
        "case_enforcement": case_enforcement,
        "abbreviation": abbrev.preview_abbreviation(full_name, trim_mode, case_enforcement),
    }


@router.get("/naming/suggest-abbreviation")
async def naming_suggest_abbreviation(
    full_name: str,
    max_length: int | None = None,
    trim_mode: str = "consonants",
    case_enforcement: str = "lowercase",
    entity_type: str = "",
    entity_id: int | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Naming-convention modifications (item 2/3) — a guaranteed-available
    abbreviation suggestion for the "Suggest from Full Name" action on any
    lookup dictionary (Organizations, Regions, Clouds, ...). Unlike
    `/naming/preview` (which only derives, never checks availability),
    this always returns a value that is free to save right now."""
    suggestion = await abbrev.suggest_abbreviation(
        session,
        full_name,
        max_length=max_length,
        trim_mode=trim_mode,
        case_enforcement=case_enforcement,
        entity_type=entity_type or None,
        entity_id=entity_id,
    )
    return {"full_name": full_name, "abbreviation": suggestion}


@router.get("/naming/check-abbreviation")
async def naming_check_abbreviation(
    value: str,
    entity_type: str = "",
    entity_id: int | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Return whether *value* is available across the global namespace."""
    owner = await abbrev.check_available(session, value, entity_type or None, entity_id)
    return {"value": value, "available": owner is None, "owner": owner}


# ---------------------------------------------------------------------------
# Naming: sequence-number gap detection
# ---------------------------------------------------------------------------
@router.get("/naming/gaps")
async def naming_gaps(
    prefix: str = Query(..., min_length=1),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Report used sequence numbers, available gaps and the next value for a prefix.

    Sequence numbers are scoped per ``name_prefix`` across all device tables and
    are plain integers (no zero padding). A gap is any missing integer between 1
    and the current maximum used sequence number.
    """
    used: set[int] = set()
    for model in _SEQUENCE_MODELS:
        result = await session.execute(
            select(model.sequence_number).where(
                model.name_prefix == prefix,
                model.sequence_number.isnot(None),
            )
        )
        for value in result.scalars().all():
            if value is not None:
                used.add(int(value))

    used_sorted = sorted(used)
    highest = used_sorted[-1] if used_sorted else 0
    gaps = [n for n in range(1, highest) if n not in used]
    next_sequential = highest + 1
    next_value = gaps[0] if gaps else next_sequential

    # Human-readable prompt, e.g. "Gaps available: RTSL2, RTSL3 -- use next gap,
    # or continue with RTSL4?"
    if gaps:
        gap_labels = ", ".join(f"{prefix}{n}" for n in gaps)
        message = (
            f"Gaps available: {gap_labels} -- use next gap, "
            f"or continue with {prefix}{next_sequential}?"
        )
    else:
        message = f"No gaps. Next available is {prefix}{next_sequential}."

    return {
        "prefix": prefix,
        "used": used_sorted,
        "gaps": gaps,
        "next_gap": gaps[0] if gaps else None,
        "next_sequential": next_sequential,
        "recommended": next_value,
        "message": message,
    }


# ---------------------------------------------------------------------------
# FEAT-7: device detail dashboard
# ---------------------------------------------------------------------------
def _device_type_or_404(device_type: str) -> devices.DeviceType:
    dt = devices.resolve(device_type)
    if dt is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Unknown device type '{device_type}'. "
                f"Known values: {', '.join(devices.known_device_types())}"
            ),
        )
    return dt


@router.get("/devices/{device_type}/{device_id}")
async def device_detail(
    device_type: str,
    device_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """One device with every column, its location and the tabs that apply.

    The record itself is also reachable through the generic
    ``GET /api/v1/{resource}/{id}``; this endpoint adds the resolved parent
    chain and the relation list so the dashboard never renders a tab that
    cannot hold data for this device type.
    """
    dt = _device_type_or_404(device_type)
    obj = await crud.get_item(session, dt.model, device_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{dt.label} {device_id} not found")

    return {
        "device_type": dt.key,
        "resource": dt.slug,
        "table": dt.table,
        "label": dt.label,
        "id": device_id,
        "display_name": devices.device_display_name(dt, obj),
        "name_fields": dt.name_fields,
        "relations": dt.relations,
        "relation_resources": {rel: devices.RELATION_RESOURCES[rel] for rel in dt.relations},
        "context": await devices.device_context(session, dt, obj),
        "record": crud.to_dict(obj),
    }


@router.get("/devices/{device_type}/{device_id}/related/{relation}")
async def device_related(
    device_type: str,
    device_id: int,
    relation: str,
    limit: int = Query(500, le=5000),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Records related to one device, filtered server-side.

    ``relation`` is one of the values in the device's ``relations`` list.
    Rows come back in the same shape the generic list endpoint uses, so the
    frontend can hand them straight to the grid and keep writing through the
    normal CRUD routes (which is what keeps audit logging intact).
    """
    dt = _device_type_or_404(device_type)
    if relation not in dt.relations:
        raise HTTPException(
            status_code=404,
            detail=(
                f"'{relation}' is not a relation of {dt.label}. "
                f"Known values: {', '.join(dt.relations)}"
            ),
        )

    obj = await crud.get_item(session, dt.model, device_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{dt.label} {device_id} not found")

    loader = devices.RELATION_LOADERS[relation]
    payload = (
        await loader(session, dt, device_id, limit=limit)
        if relation == "changelog"
        else await loader(session, dt, device_id)
    )
    payload.update(
        {
            "device_type": dt.key,
            "device_id": device_id,
            "relation": relation,
            "resource": devices.RELATION_RESOURCES[relation],
            "count": len(payload["rows"]),
        }
    )
    return payload


# ---------------------------------------------------------------------------
# FEAT-6 (6B): Visio Café stencil service (cache-first + manual upload)
# ---------------------------------------------------------------------------
# Device-type resources that carry a stencil_url column. A model slug passed to
# the stencil endpoints is looked up here to find its configured download URL.
STENCIL_RESOURCES = {
    "network-device-types": models.NetworkDeviceType,
    "compute-device-types": models.ComputeDeviceType,
    "storage-device-types": models.StorageDeviceType,
    # Phase 4 Req 17: power devices get the same stencil treatment.
    "power-device-types": models.PowerDeviceType,
    # Phase 6 Task 26 (Req 10.1/10.2) — Universal_Stencil_Override: every
    # hardcoded device/entity INSTANCE table also carries its own
    # stencil_url/stencil_url_back now, independent of its device-type's
    # columns above. Slugs are distinct strings (e.g. "network-devices" vs
    # "network-device-types") so no prefix collision in _parse_owner_slug.
    "network-devices": models.NetworkDevice,
    "physical-servers": models.PhysicalServer,
    "virtual-machines": models.VirtualMachine,
    "containers-apps": models.ContainerApp,
    "workstations": models.Workstation,
    "power-devices": models.PowerDevice,
    "patch-panels": models.PatchPanel,
    "racks": models.Rack,
}

_SVG_HEADERS = {
    "Cache-Control": "public, max-age=86400",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-XSS-Protection": "1; mode=block",
}


def _parse_owner_slug(model_slug: str) -> tuple[str, int] | None:
    """Split ``{resource}-{id}`` into (resource, id) when resource is a known
    STENCIL_RESOURCES key. Returns None for a bare resource slug (no id) or an
    unrecognised resource."""
    for resource in STENCIL_RESOURCES:
        prefix = f"{resource}-"
        if model_slug.startswith(prefix):
            tail = model_slug[len(prefix) :]
            if tail.isdigit():
                return resource, int(tail)
    return None


async def _stencil_url_for_slug(
    session: AsyncSession, model_slug: str, face: str = "front"
) -> str | None:
    """The configured stencil URL for a device-type identified by slug.

    ``model_slug`` is ``{resource}-{id}`` naming a specific device-type row.
    ``face`` selects ``stencil_url`` (front) or ``stencil_url_back`` (back).
    Returns None when no URL is configured or the row is not found.
    """
    parsed = _parse_owner_slug(model_slug)
    if parsed is None:
        return None
    resource, row_id = parsed
    model = STENCIL_RESOURCES[resource]
    row = await session.get(model, row_id)
    if row is None:
        return None
    attr = "stencil_url_back" if face == "back" else "stencil_url"
    return getattr(row, attr, None)


@router.get("/stencils/{model_slug}")
async def get_stencil(
    model_slug: str,
    face: str = Query("front", pattern="^(front|back)$"),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Serve a device model's stencil SVG, cache-first.

    1. If the SVG is already cached on disk, serve it (no network — air-gap safe).
    2. Else, if the device-type row has a stencil URL for this face and Visio
       Café is reachable, download it, cache it and serve it.
    3. Else return 404.

    Phase 4 Req 14: ``face`` selects the front (default) or back stencil —
    these are cached and served as two independent SVGs per device model.
    """
    try:
        slug = stencils.validate_slug(model_slug)
    except stencils.InvalidSlug as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    if stencils.is_cached(slug, face):
        data = stencils.cache_path(slug, face).read_bytes()
        return Response(content=data, media_type="image/svg+xml", headers=_SVG_HEADERS)

    url = await _stencil_url_for_slug(session, slug, face)
    if url:
        path = stencils.download_and_cache(slug, url, face)
        if path is not None:
            return Response(
                content=path.read_bytes(),
                media_type="image/svg+xml",
                headers=_SVG_HEADERS,
            )
    raise HTTPException(status_code=404, detail="No stencil available for this model")


@router.post("/stencils/{model_slug}")
async def upload_stencil(
    model_slug: str,
    file: UploadFile = File(...),
    face: str = Query("front", pattern="^(front|back)$"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Upload an SVG stencil for a model, overwriting any cached copy.

    Works fully offline: the uploaded SVG is stored in the cache and served by
    the GET endpoint without ever contacting Visio Café. ``face`` selects
    which of the two independent slots (front/back, Req 14) is written.
    """
    try:
        slug = stencils.validate_slug(model_slug)
    except stencils.InvalidSlug as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    data = await file.read()
    try:
        stencils.store_bytes(slug, data, file.content_type, face)
    except stencils.InvalidStencil as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    path = f"{settings.api_prefix}/stencils/{slug}?face={face}"
    # Bug fix (post-Phase-6 QA) — `store_bytes` only wrote the disk cache;
    # it never persisted anything to the owning row's own
    # `stencil_url`/`stencil_url_back` column. Every consumer that decides
    # whether to render a stencil at all (RackView, PortConfigView,
    # PowerDeviceView, the StencilField manual-upload row, the
    # StencilLibraryPicker "apply" flow — all of which call this SAME
    # endpoint) reads that column, not the disk cache, so an uploaded/
    # applied stencil silently never showed up until this was fixed.
    parsed = _parse_owner_slug(slug)
    if parsed is not None:
        resource, row_id = parsed
        model = STENCIL_RESOURCES[resource]
        attr = "stencil_url_back" if face == "back" else "stencil_url"
        await crud.update_item(session, model, row_id, {attr: path})
    return {
        "model_slug": slug,
        "face": face,
        "stored": True,
        "bytes": len(data),
        "path": path,
    }


@router.get("/stencils/{model_slug}/anchors")
async def list_stencil_anchors(
    model_slug: str,
    face: str | None = Query(None, pattern="^(front|back)$"),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """Phase 4 Req 19.3/19.4 — anchors mapped for a stencil owner.

    ``model_slug`` is ``{resource}-{id}`` (the same slug the stencil cache
    uses). Writes (create/delete) go through the generic ``stencil-anchors``
    CRUD resource — this endpoint is a read-only convenience for filtering by
    owner (+ optionally by face), which the generic list endpoint cannot do.
    """
    parsed = _parse_owner_slug(model_slug)
    if parsed is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"'{model_slug}' is not a recognised '{{resource}}-{{id}}' stencil "
                f"owner. Known resources: {', '.join(sorted(STENCIL_RESOURCES))}."
            ),
        )
    resource, owner_id = parsed
    stmt = select(models.StencilAnchor).where(
        models.StencilAnchor.owner_resource == resource,
        models.StencilAnchor.owner_id == owner_id,
    )
    if face:
        stmt = stmt.where(models.StencilAnchor.face == face)
    rows = (await session.execute(stmt.order_by(models.StencilAnchor.id))).scalars().all()
    return [crud.to_dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Phase 5 Task 22/23 — per-record photo upload (Requirements 18.1, 19.1)
# ---------------------------------------------------------------------------
_PHOTO_MEDIA_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
}
_PHOTO_HEADERS = {
    "Cache-Control": "public, max-age=86400",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-XSS-Protection": "1; mode=block",
}


def _photo_model(resource: str):
    """Resolve `resource` to an ORM model that has a `photo_url` column, or
    raise 404/400. Resource-agnostic (ENTITY_REGISTRY-driven) so this same
    function serves generic-entities today and every hardcoded device table
    Task 23 adds `photo_url` to, with no changes here."""
    model = ENTITY_REGISTRY.get(resource)
    if model is None:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{resource}'.")
    if not hasattr(model, "photo_url"):
        raise HTTPException(status_code=400, detail=f"'{resource}' records do not support a photo.")
    return model


@router.get("/photos/{slug}")
async def get_photo(slug: str) -> Response:
    """Serve a previously uploaded photo. 404 when none has been uploaded."""
    try:
        clean_slug = photos.validate_slug(slug)
    except photos.InvalidSlug as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    path = photos.existing_path(clean_slug)
    if path is None:
        raise HTTPException(status_code=404, detail="No photo uploaded for this record.")
    media_type = _PHOTO_MEDIA_TYPES.get(path.suffix.lstrip("."), "application/octet-stream")
    return Response(content=path.read_bytes(), media_type=media_type, headers=_PHOTO_HEADERS)


@router.post("/photos/{resource}/{item_id}")
async def upload_photo(
    resource: str,
    item_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Upload a photo for one record and set its `photo_url` to the URL that
    serves it back. Unlike a stencil (cached separately from the DB column),
    the photo_url column IS the pointer to the uploaded file."""
    model = _photo_model(resource)
    row = await session.get(model, item_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"'{resource}' #{item_id} not found.")

    slug = f"{resource}-{item_id}"
    data = await file.read()
    try:
        photos.store_bytes(slug, data, file.content_type)
    except photos.InvalidPhoto as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    photo_url = f"{settings.api_prefix}/photos/{slug}"
    row.photo_url = photo_url
    await session.commit()
    return {"resource": resource, "id": item_id, "photo_url": photo_url}


# ---------------------------------------------------------------------------
# Phase 5 Task 26/27 — per-record blueprint upload (Requirements 21.3, 22.3)
#
# Mirrors the photo routes exactly (same photos.py storage/validation
# helpers, generalized in Task 26 to accept a `base_dir`), but checks
# `blueprint_url` instead of `photo_url` and stores under a separate
# directory (photos.BLUEPRINT_DIR) — floor plans are a distinct asset class
# from a device photo, not a variant of it.
# ---------------------------------------------------------------------------
def _blueprint_model(resource: str):
    model = ENTITY_REGISTRY.get(resource)
    if model is None:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{resource}'.")
    if not hasattr(model, "blueprint_url"):
        raise HTTPException(
            status_code=400, detail=f"'{resource}' records do not support a blueprint."
        )
    return model


@router.get("/blueprints/{slug}")
async def get_blueprint(slug: str) -> Response:
    """Serve a previously uploaded blueprint. 404 when none has been uploaded."""
    try:
        clean_slug = photos.validate_slug(slug)
    except photos.InvalidSlug as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    path = photos.existing_path(clean_slug, base_dir=photos.BLUEPRINT_DIR)
    if path is None:
        raise HTTPException(status_code=404, detail="No blueprint uploaded for this record.")
    media_type = _PHOTO_MEDIA_TYPES.get(path.suffix.lstrip("."), "application/octet-stream")
    return Response(content=path.read_bytes(), media_type=media_type, headers=_PHOTO_HEADERS)


@router.post("/blueprints/{resource}/{item_id}")
async def upload_blueprint(
    resource: str,
    item_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Upload a blueprint for one record and set its `blueprint_url` to the
    URL that serves it back."""
    model = _blueprint_model(resource)
    row = await session.get(model, item_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"'{resource}' #{item_id} not found.")

    slug = f"{resource}-{item_id}"
    data = await file.read()
    try:
        photos.store_bytes(slug, data, file.content_type, base_dir=photos.BLUEPRINT_DIR)
    except photos.InvalidPhoto as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None

    blueprint_url = f"{settings.api_prefix}/blueprints/{slug}"
    row.blueprint_url = blueprint_url
    await session.commit()
    return {"resource": resource, "id": item_id, "blueprint_url": blueprint_url}


# ---------------------------------------------------------------------------
# Phase 5 Task 34 — default admin credential reveal/regenerate
# (Requirement 28.2/28.3). Resource-agnostic (ENTITY_REGISTRY-driven), same
# idiom as `_photo_model`/`_blueprint_model` above — today only
# `generic_entities` has `bw_secret_id` (`crud._provision_credential`), but
# nothing here is Generic_Entity-specific.
# ---------------------------------------------------------------------------
def _credential_model(resource: str):
    model = ENTITY_REGISTRY.get(resource)
    if model is None:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{resource}'.")
    if not hasattr(model, "bw_secret_id"):
        raise HTTPException(
            status_code=400,
            detail=f"'{resource}' records do not carry a managed credential.",
        )
    return model


async def _credential_row(session: AsyncSession, resource: str, item_id: int):
    model = _credential_model(resource)
    row = await session.get(model, item_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"'{resource}' #{item_id} not found.")
    if not row.bw_secret_id:
        raise HTTPException(status_code=404, detail="No credential provisioned for this record.")
    return row


@router.get("/credentials/{resource}/{item_id}/reveal")
async def reveal_credential(
    resource: str, item_id: int, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Fetch a record's default admin credential on demand (Req 28.2/28.3).
    Nothing is persisted here beyond the existing `bw_secret_id` reference —
    the plaintext password is only ever returned in this response, never
    written to this app's database (and the frontend must not persist it
    client-side either)."""
    row = await _credential_row(session, resource, item_id)
    try:
        secret = bitwarden_client.get_secrets_client().get_secret(row.bw_secret_id)
    except bitwarden_client.BitwardenNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Bitwarden is not configured.") from exc
    return {"username": row.admin_username, "password": secret["value"]}


@router.post("/credentials/{resource}/{item_id}/regenerate")
async def regenerate_credential(
    resource: str, item_id: int, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Rotate a record's default admin credential's value IN PLACE — the
    Secrets_Client reference (`bw_secret_id`) never changes, and the old
    secret is never deleted, only overwritten (Req 27.2)."""
    row = await _credential_row(session, resource, item_id)
    try:
        client = bitwarden_client.get_secrets_client()
        new_value = bitwarden_client.generate_password()
        secret = client.regenerate_secret(row.bw_secret_id, new_value)
    except bitwarden_client.BitwardenNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Bitwarden is not configured.") from exc
    return {"username": row.admin_username, "password": secret["value"]}


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Phase 5 Task 34 — Bitwarden CLI credential refs (Requirement 28+).
# ---------------------------------------------------------------------------
def _bitwarden_ref_model(resource: str):
    model = ENTITY_REGISTRY.get(resource)
    if model is None:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{resource}'.")
    if not hasattr(model, "bitwarden_collection_ref"):
        raise HTTPException(
            status_code=400,
            detail=f"'{resource}' records do not carry a Bitwarden collection reference.",
        )
    return model


async def _bitwarden_ref_row(session: AsyncSession, resource: str, item_id: int):
    model = _bitwarden_ref_model(resource)
    row = await session.get(model, item_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"'{resource}' #{item_id} not found.")
    if not row.bitwarden_collection_ref:
        raise HTTPException(status_code=404, detail="No Bitwarden collection reference for this record.")
    return row


@router.get("/bitwarden-ref/{resource}/{item_id}/resolve")
async def resolve_bitwarden_ref(
    resource: str, item_id: int, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Fetch a record's referenced Bitwarden credential on demand.

    The record must have a `bitwarden_collection_ref` field. The referenced
    collection is looked up via the `bw` CLI, and the first login item inside
    it is returned. Never stores or logs the secret.
    """
    row = await _bitwarden_ref_row(session, resource, item_id)
    try:
        credential = await bitwarden_resolver.fetch_credential(session, row)
    except bitwarden_resolver.BitwardenResolverNotConfigured:
        raise HTTPException(status_code=400, detail="Record has no usable Bitwarden reference.")
    except bitwarden_client.BitwardenNotConfigured:
        raise HTTPException(status_code=503, detail="Bitwarden Secrets Manager is not configured.")
    except bitwarden_cli_client.BitwardenCLINotConfigured:
        raise HTTPException(status_code=503, detail="Bitwarden CLI is not installed or not logged in.")
    except bitwarden_cli_client.BitwardenVaultLocked:
        raise HTTPException(status_code=503, detail="Bitwarden vault is locked.")
    except bitwarden_cli_client.BitwardenItemNotFound:
        raise HTTPException(status_code=404, detail="Referenced Bitwarden item or collection not found.")
    except bitwarden_cli_client.BitwardenCLIError as exc:
        # Never surface raw `bw` stderr (paths, arguments) to the client.
        raise HTTPException(
            status_code=500, detail="Bitwarden CLI operation failed."
        ) from exc
    return {"username": credential["username"], "password": credential["password"]}

# Phase 5 Task 39 — Automation_Tab proxy endpoints (Requirement 31).
#
# Resource-agnostic (ENTITY_REGISTRY-driven), same `hasattr` idiom as
# `_credential_model`/`_photo_model` above — today only `generic_entities`
# carries `semaphore_host_id` (Task 38's lifecycle sync), but nothing here
# is Generic_Entity-specific. Semaphore's task-launch API needs a
# `template_id` the operator picks each time (nothing in the schema stores
# a "default template" per Entity_Type_Def — design.md's Sub-phase F adds
# no new vf-cmdb tables), so `/templates` lists what's available and
# `/launch` takes the chosen one. Task "history" (Req 31.2) is intentionally
# NOT persisted server-side for the same no-new-tables reason — the frontend
# keeps a session-local list of tasks it has launched.
# ---------------------------------------------------------------------------
def _automation_model(resource: str):
    model = ENTITY_REGISTRY.get(resource)
    if model is None:
        raise HTTPException(status_code=404, detail=f"Unknown resource '{resource}'.")
    if not hasattr(model, "semaphore_host_id"):
        raise HTTPException(
            status_code=400,
            detail=f"'{resource}' records are not Ansible-managed.",
        )
    return model


async def _automation_row(session: AsyncSession, resource: str, item_id: int):
    model = _automation_model(resource)
    row = await session.get(model, item_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"'{resource}' #{item_id} not found.")
    return row


def _automation_project_id() -> int | None:
    return settings.semaphore_project_id or None


@router.get("/automation/{resource}/{item_id}")
async def automation_status(
    resource: str, item_id: int, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Req 31.1 — the record's sync status, plus what the frontend needs to
    build the "open in Semaphore" deep link (Req 31.3) without hardcoding
    non-secret config itself."""
    row = await _automation_row(session, resource, item_id)
    project_id = _automation_project_id()
    return {
        "inventory_id": int(row.semaphore_host_id) if row.semaphore_host_id else None,
        "has_credential": bool(getattr(row, "bw_secret_id", None)),
        "configured": bool(settings.semaphore_url and settings.semaphore_api_token and project_id),
        "semaphore_url": settings.semaphore_url or None,
        "project_id": project_id,
    }


@router.get("/automation/{resource}/{item_id}/templates")
async def automation_templates(
    resource: str, item_id: int, session: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    """Templates the operator can launch (Req 31.2) — Semaphore's own task
    catalogue for the configured project, unfiltered by inventory."""
    await _automation_row(session, resource, item_id)  # 404 if resource/row invalid
    project_id = _automation_project_id()
    if project_id is None:
        raise HTTPException(status_code=503, detail="Semaphore project is not configured.")
    try:
        client = semaphore_client.get_semaphore_client()
    except semaphore_client.SemaphoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Semaphore is not configured.") from exc
    return await client.list_templates(project_id)


@router.post("/automation/{resource}/{item_id}/launch")
async def automation_launch(
    resource: str,
    item_id: int,
    body: dict[str, Any] = Body(...),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Launch a job template against this record's own Semaphore inventory
    (Req 31.2) — `inventory_id` is always this record's, never whatever the
    template itself defaults to, so the job runs against the right host."""
    row = await _automation_row(session, resource, item_id)
    if not row.semaphore_host_id:
        raise HTTPException(
            status_code=400, detail="This record has no Semaphore inventory linked yet."
        )
    template_id = body.get("template_id")
    if not template_id:
        raise HTTPException(status_code=422, detail="'template_id' is required.")
    project_id = _automation_project_id()
    if project_id is None:
        raise HTTPException(status_code=503, detail="Semaphore project is not configured.")
    try:
        client = semaphore_client.get_semaphore_client()
    except semaphore_client.SemaphoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Semaphore is not configured.") from exc
    return await client.launch_task(
        project_id, int(template_id), inventory_id=int(row.semaphore_host_id)
    )


@router.get("/automation/{resource}/{item_id}/tasks/{task_id}")
async def automation_task_status(
    resource: str, item_id: int, task_id: int, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Poll a launched task's status (Req 31.2)."""
    await _automation_row(session, resource, item_id)
    project_id = _automation_project_id()
    if project_id is None:
        raise HTTPException(status_code=503, detail="Semaphore project is not configured.")
    try:
        client = semaphore_client.get_semaphore_client()
    except semaphore_client.SemaphoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Semaphore is not configured.") from exc
    return await client.get_task(project_id, task_id)


@router.get("/automation/{resource}/{item_id}/tasks/{task_id}/output")
async def automation_task_output(
    resource: str, item_id: int, task_id: int, session: AsyncSession = Depends(get_session)
) -> list[dict[str, Any]]:
    """A launched task's live output lines (Req 31.2)."""
    await _automation_row(session, resource, item_id)
    project_id = _automation_project_id()
    if project_id is None:
        raise HTTPException(status_code=503, detail="Semaphore project is not configured.")
    try:
        client = semaphore_client.get_semaphore_client()
    except semaphore_client.SemaphoreNotConfigured as exc:
        raise HTTPException(status_code=503, detail="Semaphore is not configured.") from exc
    return await client.get_task_output(project_id, task_id)


# ---------------------------------------------------------------------------
# Phase 4 Sub-phase E — Stencil Library Import (Requirement 22)
# ---------------------------------------------------------------------------
_STENCIL_FETCH_TIMEOUT = 30.0


@router.get("/stencil-library/categories")
async def stencil_library_categories(
    source: str = Query(..., pattern="^(github|visiocafe)$"),
) -> list[dict[str, str]]:
    """Requirement 22.1 — categories available from a stencil source."""
    try:
        return stencil_sources.list_categories(source)
    except stencil_sources.UnknownSource as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except stencil_sources.SourceUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.get("/stencil-library/categories/{category}/files")
async def stencil_library_files(
    category: str,
    source: str = Query(..., pattern="^(github|visiocafe)$"),
) -> list[dict[str, Any]]:
    """Requirement 22.2 — .vss/.vssx files available in a category."""
    try:
        files = stencil_sources.list_files(source, category)
    except stencil_sources.UnknownSource as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except stencil_sources.UnknownCategory as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except stencil_sources.SourceUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return [{"name": f.name, "size": f.size} for f in files]


def _convert_and_save_previews(raw_path: Path) -> tuple[str, list[dict[str, str]]]:
    """Shared tail of every stencil source's fetch flow (github/visiocafe's
    ``stencil_library_fetch`` below AND Task 23's vendor ZIP flow): convert
    ``raw_path`` into one SVG per shape master and cache them as previews.
    Raises the same HTTPException shapes (503/422) either flow already
    surfaced before this helper existed."""
    try:
        shapes = stencil_library.convert_stencil(raw_path)
    except stencil_library.ConversionUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except stencil_library.ConversionFailed as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    token = stencil_library.new_preview_token()
    try:
        saved = stencil_library.save_previews(token, shapes)
    finally:
        shutil.rmtree(shapes[0].svg_path.parent, ignore_errors=True)

    return token, [
        {
            "title": s["title"],
            "preview_url": f"{settings.api_prefix}/stencil-library/previews/{token}/{s['filename']}",
        }
        for s in saved
    ]


@router.post("/stencil-library/fetch")
async def stencil_library_fetch(
    source: str = Body(..., embed=True),
    category: str = Body(..., embed=True),
    file: str = Body(..., embed=True),
) -> dict[str, Any]:
    """Requirement 22.3/22.5 — fetch a chosen stencil file, convert every
    shape master it contains into a standalone SVG, and return a preview
    (thumbnail URL + title) for each. Nothing here touches the permanent
    per-device-type stencil cache (Task 14) — a failed fetch/convert leaves
    no trace there; the administrator applies exactly one preview afterward
    through the EXISTING upload endpoint (POST /stencils/{model_slug}).
    """
    try:
        entry = stencil_sources.resolve_file(source, category, file)
    except (stencil_sources.UnknownSource, stencil_sources.UnknownCategory, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except stencil_sources.SourceUnavailable as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None

    download_dir = Path(tempfile.mkdtemp(prefix="stencil_fetch_"))
    try:
        try:
            resp = httpx.get(
                entry.download_url, timeout=_STENCIL_FETCH_TIMEOUT, follow_redirects=True
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Could not download '{entry.name}': {exc}") from None
        raw_path = download_dir / Path(entry.name).name
        raw_path.write_bytes(resp.content)

        token, shapes_out = _convert_and_save_previews(raw_path)
    finally:
        shutil.rmtree(download_dir, ignore_errors=True)

    return {
        "token": token,
        "source": source,
        "category": category,
        "file": entry.name,
        "shapes": shapes_out,
    }


# ---------------------------------------------------------------------------
# Phase 6 Task 23 (Requirements 9.2/9.3) — Vendor_Stencil_Source: a vendor +
# product line maps to a ZIP of many stencils, downloaded/extracted/cached
# only on explicit selection (never a vendor's whole catalogue up front),
# then handed to the SAME convert/preview pipeline as above.
# ---------------------------------------------------------------------------
@router.get("/stencil-library/vendors")
async def stencil_library_vendors() -> list[dict[str, str]]:
    """Requirement 9.2 — vendors available in the curated ZIP registry."""
    return vendor_stencils.list_vendors()


@router.get("/stencil-library/vendors/{vendor}/product-lines")
async def stencil_library_vendor_product_lines(vendor: str) -> list[dict[str, str]]:
    """Requirement 9.2 — product lines (each its own ZIP) for one vendor."""
    try:
        return vendor_stencils.list_product_lines(vendor)
    except vendor_stencils.UnknownVendor as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/stencil-library/vendors/{vendor}/product-lines/{product_line}/files")
async def stencil_library_vendor_files(vendor: str, product_line: str) -> list[str]:
    """Requirement 9.3 — download+extract ONLY this product line's ZIP (a
    cache hit on repeat calls, no further network access) and list the
    .vss/.vssx files found inside it."""
    try:
        return vendor_stencils.fetch_and_extract(vendor, product_line)
    except (vendor_stencils.UnknownVendor, vendor_stencils.UnknownProductLine) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except vendor_stencils.DownloadFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@router.post("/stencil-library/vendors/{vendor}/product-lines/{product_line}/convert")
async def stencil_library_vendor_convert(
    vendor: str,
    product_line: str,
    file: str = Body(..., embed=True),
) -> dict[str, Any]:
    """Requirement 9.2 — convert one already-extracted file from a vendor
    ZIP through the SAME preview pipeline as the github/visiocafe flow.
    Call the `files` endpoint above first (it triggers the download+extract
    if this is the first time this product line was selected)."""
    try:
        raw_path = vendor_stencils.resolve_extracted_file(vendor, product_line, file)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    token, shapes_out = _convert_and_save_previews(raw_path)
    return {
        "token": token,
        "vendor": vendor,
        "product_line": product_line,
        "file": file,
        "shapes": shapes_out,
    }


@router.get("/stencil-library/previews/{token}/{filename}")
async def stencil_library_preview(token: str, filename: str) -> Response:
    """Serves one converted shape preview, ahead of it being applied as a
    real stencil. Token+filename are validated against a strict charset plus
    a resolved-path containment check (stencil_library.preview_path) — no
    path-traversal is possible."""
    try:
        path = stencil_library.preview_path(token, filename)
    except stencil_library.InvalidPreviewRef as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Preview not found")
    return Response(content=path.read_bytes(), media_type="image/svg+xml", headers=_SVG_HEADERS)


# ---------------------------------------------------------------------------
# FEAT-6 (6C): connectable destination ports for a source port
# ---------------------------------------------------------------------------
@router.get("/ports/candidates")
async def port_candidates(
    source_type: str = Query(..., description="kebab-case device slug of the source port owner"),
    source_id: int = Query(...),
    source_port_kind: str = Query("interface", pattern="^(interface|outlet|patch_panel_port)$"),
    source_port_id: int = Query(...),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """List ports the source port may be cabled to.

    Scope is same rack, else same datacenter, else same site, else same rack
    only (fallback), so a legitimately-placed rack always yields candidates.
    Returns 404 only when the source device cannot be located to any rack.
    """
    try:
        return await ports.candidate_ports(
            session, source_type, source_id, source_port_kind, source_port_id
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Facts ingestion (Ansible -> DB)
# ---------------------------------------------------------------------------
FACT_TABLES = {
    "physical-servers": models.PhysicalServer,
    "virtual-machines": models.VirtualMachine,
    "network-devices": models.NetworkDevice,
    "workstations": models.Workstation,
    "containers-apps": models.ContainerApp,
}

# Phase 4 Req 21.2 — incoming keys that get their OWN typed column in
# addition to living in the ansible_facts JSONB blob, for fast/typed access
# without having to reach into JSON on every read.
PROMOTED_FACT_KEYS = {"cpu_cores", "memory_mb", "os_distribution"}


def build_facts_payload(
    existing_ansible_facts: dict | None, facts: dict[str, Any]
) -> dict[str, Any]:
    """Requirement 21.1/21.2/21.3 — split an incoming facts payload into the
    update dict `ingest_facts` hands to `crud.update_item`.

    Requirement 21.1: EVERY incoming key is merged into the `ansible_facts`
    blob (a partial payload never erases facts a previous run already
    recorded — only the keys present in THIS payload are overwritten).
    Requirement 21.2: promoted keys (PROMOTED_FACT_KEYS) ALSO get written to
    their own dedicated column, IN ADDITION TO staying in the blob.
    Requirement 21.3: `last_fact_sync_at` is always stamped to the current
    time. Pure function, no DB access, so it's directly unit-testable
    without a session.
    """
    merged_blob = dict(existing_ansible_facts or {})
    merged_blob.update(facts)
    payload: dict[str, Any] = {k: v for k, v in facts.items() if k in PROMOTED_FACT_KEYS}
    payload["ansible_facts"] = merged_blob
    payload["last_fact_sync_at"] = datetime.now(UTC)
    return payload


@router.post("/devices/{device_type}/{device_id}/facts")
async def ingest_facts(
    device_type: str,
    device_id: int,
    facts: dict[str, Any],
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    model = FACT_TABLES.get(device_type)
    if model is None:
        raise HTTPException(status_code=404, detail="Unknown device type")
    existing = await session.get(model, device_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Device not found")
    payload = build_facts_payload(existing.ansible_facts, facts)
    obj = await crud.update_item(session, model, device_id, payload, source="ansible_callback")
    if obj is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return crud.to_dict(obj)


# ---------------------------------------------------------------------------
# Phase 6 Task 38 (Requirement 13.4) — Gather_Facts_Sync ingestion for
# ansible_managed Generic_Entity records.
#
# The 5 hardcoded device tables above have no capability system at all —
# every row of PhysicalServer/etc is implicitly fact-collectable, so
# `ingest_facts` needs no gate beyond "does this row exist". A
# Generic_Entity's own Entity_Type_Def might NOT carry the ansible_managed
# Capability though, so this dedicated endpoint checks that before writing
# anything — reusing the exact same `build_facts_payload` merge semantics
# and `ansible_callback` change-source as `ingest_facts` otherwise. The
# Semaphore template convention for reaching this endpoint (which host
# variable a gather-facts playbook reads to know its target, and the exact
# callback URL shape) is documented in `ansible/README.md` section 3; the
# `cmdb_id` hostvar it relies on is written by
# `lifecycle_sync._inventory_content` into the record's own single-host
# Semaphore Inventory (design.md Key Decision 11 — no new automation
# transport, this reuses Phase 5 Sub-phase F's template/task launch path).
# ---------------------------------------------------------------------------
@router.post("/generic-entities/{entity_id}/facts")
async def ingest_generic_entity_facts(
    entity_id: int,
    facts: dict[str, Any],
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    existing = await session.get(models.GenericEntity, entity_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Record not found")
    entity_type = await session.get(models.EntityTypeDef, existing.entity_type_id)
    caps = (entity_type.capabilities if entity_type else None) or []
    if "ansible_managed" not in caps:
        raise HTTPException(
            status_code=400,
            detail="Record's entity type does not carry the ansible_managed capability",
        )
    payload = build_facts_payload(existing.ansible_facts, facts)
    obj = await crud.update_item(
        session, models.GenericEntity, entity_id, payload, source="ansible_callback"
    )
    if obj is None:
        raise HTTPException(status_code=404, detail="Record not found")
    return crud.to_dict(obj)


# ---------------------------------------------------------------------------
# Phase 6 Task 30 (Requirement 12.1) — endoflife.date sync: manual trigger.
# The automatic side (seed-time, first-run-only) lives in seed.py; this is
# the "manual trigger" half of Requirement 12.1's "at seed time and via a
# manual trigger" wording, for refreshing OsFamily/OsVersion data on demand
# (new product releases, or a product added to CURATED_PRODUCTS later)
# without needing to wipe and re-seed the database.
# ---------------------------------------------------------------------------
@router.post("/os-data/sync")
async def sync_os_data(
    products: list[str] | None = Body(None, embed=True),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Populate OsFamily/OsVersion from endoflife.date. ``products`` lets an
    administrator resync just one or a few slugs; omitted/null defaults to
    the full curated list (`endoflife_client.CURATED_PRODUCTS`)."""
    result = await endoflife_client.sync_products(session, products)
    await session.commit()
    return result.as_dict()


# ---------------------------------------------------------------------------
# Phase 6 Task 36 (Requirement 13.3) — Hardware_Spec_Lookup: Icecat first,
# Brave Search fallback. NEVER saves anything itself — every value here is
# a PROPOSAL the caller (Task 37's detail page) shows the operator, who
# must explicitly confirm before it's PATCHed onto a device-type row
# through the ordinary generic CRUD endpoint.
# ---------------------------------------------------------------------------
@router.post("/hardware-specs/lookup")
async def lookup_hardware_specs(
    brand: str = Body(..., embed=True),
    model: str = Body(..., embed=True),
) -> dict[str, Any]:
    """Req 13.3 — query Icecat first; fall back to a Brave Search result
    (links + snippets, never auto-parsed values) when Icecat has no or
    incomplete data, or isn't configured, or fails outright."""
    try:
        icecat = icecat_client.get_icecat_client()
    except icecat_client.IcecatNotConfigured:
        icecat = None

    if icecat is not None:
        try:
            result = await icecat.lookup_by_brand_model(brand, model)
        except icecat_client.IcecatLookupFailed:
            result = None
        if result is not None and result.found:
            return {"source": "icecat", "icecat": result.as_dict(), "brave_results": []}

    try:
        brave = search_client.get_brave_search_client()
    except search_client.BraveSearchNotConfigured:
        return {"source": "none", "icecat": None, "brave_results": []}

    try:
        results = await brave.search(f"{brand} {model} specifications")
    except search_client.BraveSearchFailed:
        return {"source": "none", "icecat": None, "brave_results": []}

    return {
        "source": "brave" if results else "none",
        "icecat": None,
        "brave_results": [r.as_dict() for r in results],
    }
