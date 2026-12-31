"""Boot-time provisioning brain (issue #24 slice B — ADR-003 §4/§5).

Answers the one question a booting host asks the CMDB: "who is this, and
what do they get?" Resolves a booting MAC to a device record, decides
known vs unknown, and renders the iPXE chain script. Pure logic — the
router (``routers.provision``) only wires HTTP on top; keep rendering out
of the router so it stays directly unit-testable.

**Where the MAC lives (owner decision, ADR-003 open question (a), issue #24
slice B):** as a GENERIC-ENTITY ATTRIBUTE — an ``entity_field_defs`` text
field — NOT a new kernel column. ADR-002 §2's freeze on the typed asset
tables stays intact and ``DeviceInterface`` gains nothing. The attribute
key is ``mac_address``, conventionally surfaced as an Entity_Field_Def
named "MAC Address" with storage kind ``text``; the claim UI (slice D)
reads and writes that attribute.

**Boot resolution order (issue #24 slice B3, ADR-003 §3):** the MAC is the
boot identity and an explicit operator claim binds a MAC to a CMDB device,
so ``netboot_configs.claimed_mac`` — the row ``POST /provision/claim``
creates, for typed assets (physical servers / VMs) and generic entities
alike — is the AUTHORITATIVE path, checked FIRST. The
``GenericEntity.attributes["mac_address"]`` lookup is the SECONDARY
fallback for hosts that were never explicitly claimed; it is kept, not
replaced, so the stock-netboot behaviour for an unknown MAC is unchanged.
An ENABLED claim always beats a matching attribute (the operator's
explicit decision beats an inferred one); a DISABLED claim stays unknown.

**Boot URL ports (owner decision on open question (b)):** proxyDHCP is the
accepted fallback if a firmware rejects a port in the boot URL, so nothing
here hardcodes or appends a port — the base URL is passed in whole (see
``boot_base_for``), and its form is entirely the operator's choice.

**known vs unknown:** a MAC is known only when an ENABLED
``netboot_configs`` row claims it — found via the claim path (step 1) or,
for a never-claimed host, via the generic attribute (step 2). Anything
else — unparseable MAC, no attribute, unclaimed, or a disabled claim — is
unknown and gets the stock netboot.xyz fallback. An unknown MAC is NEVER
served a hosted installer (ADR-003 §3).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import models

# The attribute key inside ``GenericEntity.attributes`` the boot lookup
# reads the MAC from (an ``entity_field_defs`` text field — see module
# docstring). The claim flow (slice D) must use exactly this key.
MAC_ATTRIBUTE_KEY = "mac_address"

# ``device_type`` value used for ``netboot_configs`` rows bound to a
# Generic_Entity record — the kebab-case ENTITY_REGISTRY slug, matching the
# polymorphic-owner convention of ``ports``/``device_interfaces``.
GENERIC_ENTITY_DEVICE_TYPE = "generic-entities"

# Asset path the serve-container slice (slice C) publishes the generic
# netboot.xyz menu at. Referred to, not served, by this module — the backend
# never serves binaries (ADR-003 §2).
NETBOOT_XYZ_MENU_PATH = "/netboot/netboot.xyz/menu.ipxe"

_MAC_CLEAN = re.compile(r"[:\-. ]+")
_MAC_HEX = re.compile(r"^[0-9a-f]{12}$")

# Issue #24 slice B2 — the device types a claim may bind to, mapped to their
# ORM models: the two typed assets the Provisioning UI offers plus the
# generic-entity records the boot-time MAC attribute lives on. Keys are the
# ``device_type`` values stored in ``netboot_configs`` (what the UI sends —
# underscored typed-asset slugs, kebab-case ``generic-entities``).
PROVISIONABLE_DEVICE_TYPES: dict[str, type] = {
    "physical_servers": models.PhysicalServer,
    "virtual_machines": models.VirtualMachine,
    GENERIC_ENTITY_DEVICE_TYPE: models.GenericEntity,
}

# Attribute/column order used to resolve ``device_label`` server-side
# (mirrors the frontend's ``deviceLabel`` fallback chain; the UI falls back
# to ``<type> #<id>`` when this resolves to None).
_LABEL_COLUMNS: dict[type, tuple[str, ...]] = {
    models.PhysicalServer: (
        "theme_name", "vf_short_name", "alternative_name", "model",
    ),
    models.VirtualMachine: ("theme_name", "vf_short_name", "friendly_name"),
}


async def resolve_device_label(
    session: AsyncSession, device_type: str | None, device_id: int | None
) -> str | None:
    """The owning device's human label, resolved server-side.

    Mirrors the label chain the Provisioning UI uses when it lists devices
    (theme name, then the short/alias names). ``None`` means "unknown" —
    deleted owner, unresolvable type, or no label-bearing attribute — and
    the UI falls back to ``<type> #<id>``. Never raises.
    """
    if device_type is None or device_id is None:
        return None
    model = PROVISIONABLE_DEVICE_TYPES.get(device_type)
    if model is None:
        return None
    row = (await session.execute(
        select(model).where(model.id == device_id)
    )).scalars().first()
    if row is None:
        return None
    if model is models.GenericEntity:
        # Same attribute chain ``BootHost.label`` uses for generic records.
        attrs = getattr(row, "attributes", None) or {}
        for key in ("vf_short_name", "hostname"):
            value = attrs.get(key)
            if value:
                return str(value)
        return None
    for column in _LABEL_COLUMNS[model]:
        value = getattr(row, column, None)
        if value:
            return str(value)
    return None


# The fixed ADR-003 §5 run-outcome value set — enforced by the
# ``ck_netboot_runs_outcome`` CHECK constraint and re-checked by the run
# writer's PATCH handler with a readable 422.
RUN_OUTCOMES = ("claimed", "installed", "semaphore_ok", "failed")

# Statuses a per-step record may carry (UI tints: failed / running|pending /
# success). Free-form strings would defeat the UI's colour logic, so the run
# writer validates each step against this set.
RUN_STEP_STATUSES = ("pending", "running", "done", "failed")


def validate_run_steps(steps: Any) -> list[dict[str, str]] | None:
    """Validate a ``steps`` payload: a list of ``{"name", "status"}`` pairs.

    Returns the validated list (new plain dicts), or ``None`` if the caller
    sent nothing — so PATCH can distinguish "not provided" from "clear it".
    Raises ``ValueError`` with a readable message on malformed input; the
    router turns that into a 422.
    """
    if steps is None:
        return None
    if not isinstance(steps, list):
        raise ValueError("steps must be a list of {name, status} objects")
    validated: list[dict[str, str]] = []
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            raise ValueError(f"steps[{i}] must be an object with name and status")
        name = step.get("name")
        status = step.get("status")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"steps[{i}].name must be a non-empty string")
        if status not in RUN_STEP_STATUSES:
            raise ValueError(
                f"steps[{i}].status must be one of "
                f"{', '.join(RUN_STEP_STATUSES)} (got {status!r})"
            )
        validated.append({"name": name.strip(), "status": status})
    return validated


def normalize_mac(raw: Any) -> str | None:
    """Canonicalize any common MAC spelling to ``aa:bb:cc:dd:ee:ff``.

    Accepts colon/hyphen/dot/space separators, any case, bare 12-hex-digit
    strings. Returns ``None`` for anything that is not recognisably a MAC
    (including empty/None) — callers treat ``None`` as "unknown host", never
    as an error: firmware on the wire cannot deal with a 422.
    """
    if raw is None:
        return None
    digits = _MAC_CLEAN.sub("", str(raw)).lower()
    if not _MAC_HEX.match(digits):
        return None
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2))


@dataclass(frozen=True)
class BootHost:
    """What the boot endpoint knows about the machine that just booted."""

    mac: str | None  # normalized, or None when the query carried no usable MAC
    entity: models.GenericEntity | None
    config: models.NetbootConfig | None
    # Server-side human label of the owning device (resolve_device_label).
    # Typed assets have no ``attributes`` dict for ``label`` to read, so the
    # claim path resolves their inventory label eagerly (slice B2 helper).
    resolved_label: str | None = None

    @property
    def known(self) -> bool:
        # Only an ENABLED claim makes a MAC known. A disabled row keeps the
        # claim's audit trail but boots the stock fallback (ADR-003 §3).
        return self.config is not None and bool(self.config.enabled)

    @property
    def os_profile(self) -> str | None:
        return self.config.os_profile if self.config else None

    @property
    def menu_entry(self) -> str | None:
        return self.config.menu_entry if self.config else None

    @property
    def device_type(self) -> str | None:
        return self.config.device_type if self.config else None

    @property
    def device_id(self) -> int | None:
        return self.config.device_id if self.config else None

    @property
    def label(self) -> str:
        """Human-facing host label rendered into the script (ADR-003 §4).

        Identity comes from existing inventory fields only: the claim
        path's server-side ``resolve_device_label`` (which covers typed
        assets — theme/short/alias names), then the generic attribute
        ``attributes["vf_short_name"]`` (the ADR's hostname field), falling
        back to ``attributes["hostname"]``, then the polymorphic owner ref.
        """
        if self.resolved_label:
            return self.resolved_label
        attrs = getattr(self.entity, "attributes", None) or {}
        for key in ("vf_short_name", "hostname"):
            value = attrs.get(key)
            if value:
                return str(value)
        if self.device_type and self.device_id is not None:
            return f"{self.device_type}#{self.device_id}"
        return "unknown device"


async def resolve_booting_host(session: AsyncSession, raw_mac: Any) -> BootHost:
    """Resolve a booting MAC to its claimed device — or an unknown host.

    Resolution order (issue #24 slice B3, ADR-003 §3 — an explicit
    operator claim binds a MAC to a CMDB device, so the claim row is
    authoritative and typed assets resolve without a generic attribute):

    1. ``netboot_configs.claimed_mac`` — the row ``POST /provision/claim``
       creates, bound to a physical server, VM or generic entity via the
       polymorphic owner columns. The SQL normalizes both sides (lowercased,
       separators stripped) inside the comparison, exactly as the attribute
       path does, so a claim stored as ``AA-BB-CC-DD-EE-FF`` still matches a
       booting ``aa:bb:cc:dd:ee:ff`` (and bare-hex spellings).
    2. The GENERIC-ENTITY ATTRIBUTE fallback
       (``attributes["mac_address"]``) for hosts that were never explicitly
       claimed — kept so the static-fallback behaviour for an unknown MAC
       is unchanged.

    Step 1 short-circuits step 2: when a MAC is BOTH claimed and present as
    a generic attribute, the claim wins — the operator's explicit decision
    beats an inferred one. A DISABLED claim also returns here and stays
    unknown (``BootHost.known`` checks ``config.enabled``), so it keeps the
    claim's audit trail but boots the stock netboot.xyz fallback.

    A host with NO ``mac_address`` attribute can never match via step 2 —
    it resolves as unknown instead of crashing (required behaviour, issue
    #24 slice B).
    """
    mac = normalize_mac(raw_mac)
    if mac is None:
        return BootHost(mac=None, entity=None, config=None)

    digits = mac.replace(":", "")

    # --- Step 1: the operator's explicit claim (typed assets included) -----
    config = (
        await session.execute(
            select(models.NetbootConfig).where(
                func.replace(
                    func.replace(
                        func.lower(
                            func.coalesce(models.NetbootConfig.claimed_mac, "")
                        ),
                        ":",
                        "",
                    ),
                    "-",
                    "",
                )
                == digits
            )
            .order_by(models.NetbootConfig.id)
        )
    ).scalars().first()

    if config is not None:
        # Claim wins over a conflicting generic attribute: resolve the
        # claimed device directly and never consult the attribute path.
        entity = None
        if config.device_type == GENERIC_ENTITY_DEVICE_TYPE:
            entity = (
                await session.execute(
                    select(models.GenericEntity).where(
                        models.GenericEntity.id == config.device_id
                    )
                )
            ).scalars().first()
        label = await resolve_device_label(
            session, config.device_type, config.device_id
        )
        return BootHost(
            mac=mac, entity=entity, config=config, resolved_label=label
        )

    # --- Step 2: fallback for hosts that were never explicitly claimed -----
    entity = (
        await session.execute(
            select(models.GenericEntity).where(
                func.replace(
                    func.replace(
                        func.lower(
                            func.coalesce(
                                models.GenericEntity.attributes.op("->>")(
                                    MAC_ATTRIBUTE_KEY
                                ),
                                "",
                            )
                        ),
                        ":",
                        "",
                    ),
                    "-",
                    "",
                )
                == digits
            )
        )
    ).scalars().first()

    config = None
    if entity is not None:
        config = (
            await session.execute(
                select(models.NetbootConfig)
                .where(
                    models.NetbootConfig.device_type == GENERIC_ENTITY_DEVICE_TYPE,
                    models.NetbootConfig.device_id == entity.id,
                )
                .order_by(models.NetbootConfig.id)
            )
        ).scalars().first()

    return BootHost(mac=mac, entity=entity, config=config)


def boot_base_for(base_url: str | None) -> str:
    """The URL base scripts chain back to, without inventing a port.

    ``base_url`` comes from the caller (the router derives it from
    ``settings.netboot_base_url`` or the live request, see
    ``routers.provision``). No port is ever appended here: firmware that
    rejects a port in the boot URL is a serve-layer concern (proxyDHCP
    fallback — owner decision on ADR-003 open question (b)).
    """
    return (base_url or "").rstrip("/")


def render_boot_script(host: BootHost, base_url: str | None) -> str:
    """Render the iPXE script for this booting host — the only renderer.

    Known host → chain straight at its claimed OS profile's payload from the
    serve container's asset cache. Unknown host → the stock netboot.xyz
    menu. ``base_url`` must be provided (empty string is a caller bug — the
    router always has a request to fall back on); it is used verbatim, no
    port appended (see ``boot_base_for``).
    """
    base = boot_base_for(base_url)
    if host.known:
        return _render_known(host, base)
    return _render_unknown(host, base)


def _render_known(host: BootHost, base: str) -> str:
    profile = (host.os_profile or "netboot.xyz").strip()
    menu = (host.menu_entry or "").strip()
    label = host.label
    return "\n".join(
        [
            "#!ipxe",
            "# vf-cmdb — KNOWN host chain (ADR-003 §1, issue #24 slice B)",
            f"# mac        : {host.mac}",
            f"# device     : {host.device_type}#{host.device_id} ({label})",
            f"# os profile : {profile}",
            f"# menu entry : {menu or '(default)'}",
            f"# claimed_at : {getattr(host.config, 'claimed_at', None)}",
            "# No credentials are ever baked into a boot payload (ADR-003 §4):",
            "# admin credentials are injected later by Semaphore/Bitwarden.",
            f"set vf-base {base}",
            f"set vf-mac {host.mac}",
            f"set vf-os {profile}",
            f"echo vf-cmdb: {label} — {profile} (claimed MAC ${{vf-mac}})",
            "# The URL carries no port of its own: firmware that rejects a",
            "# non-standard port falls back to proxyDHCP at the serve layer",
            "# (owner decision on ADR-003 open question (b)).",
            f"kernel ${{vf-base}}/netboot/${{vf-os}}/kernel hostname={label} ---",
            "initrd ${vf-base}/netboot/${vf-os}/initrd",
            "boot",
            "# Failure above stops here — an error NEVER auto-chains a hosted",
            "# installer; only the generic menu below is a safe fallback.",
            f"chain --autofree ${{vf-base}}{NETBOOT_XYZ_MENU_PATH} || reboot",
            "",
        ]
    )


def _render_unknown(host: BootHost, base: str) -> str:
    shown = host.mac if host.mac else "(no MAC supplied)"
    return "\n".join(
        [
            "#!ipxe",
            "# vf-cmdb — UNKNOWN host: stock netboot.xyz fallback (ADR-003 §3)",
            f"# mac: {shown}",
            "# This MAC has no enabled claim in vf-cmdb, so the generic",
            "# netboot.xyz menu is served. A hosted installer is NEVER served",
            "# to an unclaimed MAC — claim it in the CMDB UI first.",
            f"set vf-base {base}",
            f"echo vf-cmdb: unclaimed MAC {shown} — generic netboot.xyz menu",
            f"chain --autofree ${{vf-base}}{NETBOOT_XYZ_MENU_PATH} || reboot",
            "",
        ]
    )
