"""SQLAlchemy ORM models for the Virtualfactor IT CMDB."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CIDR, INET, JSONB
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from .database import Base

# ---------------------------------------------------------------------------
# Shared enum value sets and validation helpers
# ---------------------------------------------------------------------------
# Case-enforcement is configured per record-type / category. It controls how
# abbreviation/code values (and relevant name fields) are normalised.
CASE_ENFORCEMENT_VALUES = ("uppercase", "lowercase", "mixed")

# Trim modes control how a short code is auto-derived from a full name on the
# naming-convention records.
TRIM_MODE_VALUES = (
    "manual",
    "first_1",
    "first_2",
    "first_3",
    "first_4",
    "acronym",
    "consonants",
)

# Domain-name charset for all abbreviation/code columns:
#   - only [A-Za-z0-9-]
#   - no leading hyphen, no trailing hyphen, no consecutive hyphens ("--")
# Expressed as a POSIX regular expression usable in a Postgres CHECK.
DOMAIN_NAME_REGEX = r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$"

# FEAT-1: how a site's short "simple_name" code is produced.
#   auto   -> derived from organization + campus + region + sequence
#   custom -> free text typed by the user
#   theme  -> picked from a themed name catalogue (FEAT-3)
SITE_CODE_TYPE_VALUES = ("auto", "custom", "theme")

# Phase 5 Task 14 — the fixed set of value representations a FieldTypeDef can
# be backed by. An administrator can name new FieldTypeDefs (e.g. "MAC
# Address") but every one of them still resolves to one of these six storage
# primitives, which is what lets the generic form/grid layer (Task 20) render
# and validate any field type without new code per type.
STORAGE_KIND_VALUES = ("text", "number", "boolean", "date", "reference", "file")

# Phase 5 Task 16 — the fixed set of integrations an EntityTypeDef can opt
# into. Each corresponds to a real code path elsewhere in the app (rack
# elevation, power/network port diagrams, cabling, IP assignment, Ansible
# lifecycle sync, photo upload, stencil/anchor diagrams, blueprint upload) —
# unlike field types and entity types, this list is NOT itself user-
# definable, since every entry has to have actual integration code behind it.
CAPABILITY_VALUES = (
    "rack_placement",
    "power_ports",
    "network_ports",
    "ip_assignment",
    "ansible_managed",
    "cabling",
    "photo",
    "stencil_diagram",
    "blueprint",
)


def _case_enum(name: str) -> Enum:
    """A non-native (VARCHAR + CHECK) enum for case enforcement."""
    return Enum(*CASE_ENFORCEMENT_VALUES, name=name, native_enum=False)


# Phase 5 Task 28 (Req 23.1) — every naming-engine-computed field's manual/
# auto override state (see naming.py's `_is_auto()`). Scoped to the 5 tables
# whose naming.py generator actually sets a field (sites/datacenters/racks/
# patch_panels/power_devices) — DatacenterFloor/Room/Section have no
# generator at all to gate, so adding this column there would be inert.
NAMING_MODE_VALUES = ("auto", "manual")


def _naming_mode_enum(name: str) -> Enum:
    """A non-native (VARCHAR + CHECK) enum for naming_mode. Explicit length
    (longer than "manual") for the same reason `_storage_kind_enum` needs
    one — see that helper's comment for the auto-sizing pitfall."""
    return Enum(
        *NAMING_MODE_VALUES, name=name, native_enum=False, create_constraint=True, length=10
    )


def _trim_enum(name: str) -> Enum:
    """A non-native (VARCHAR + CHECK) enum for trim modes."""
    return Enum(*TRIM_MODE_VALUES, name=name, native_enum=False)


def _site_code_type_enum(name: str) -> Enum:
    """A non-native (VARCHAR + CHECK) enum for the site code mode.

    ``create_constraint=True`` so the database itself rejects any value outside
    the tri-mode set — the mode drives how ``simple_name`` is written, so a bad
    value must never reach a row.
    """
    return Enum(
        *SITE_CODE_TYPE_VALUES, name=name, native_enum=False, create_constraint=True
    )


def _storage_kind_enum(name: str) -> Enum:
    """A non-native (VARCHAR + CHECK) enum for FieldTypeDef.storage_kind.

    ``length=20`` is deliberately wider than the longest value ("reference",
    9 chars) — SQLAlchemy defaults a non-native Enum's VARCHAR to exactly the
    longest member's length, which means an invalid, longer value gets
    rejected by a raw string-truncation error instead of the intended CHECK
    constraint. Widening the column lets the CHECK do the actual validation.
    """
    return Enum(
        *STORAGE_KIND_VALUES,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
    )


def _charset_check(column: str, constraint_name: str) -> CheckConstraint:
    """Domain-name charset CHECK constraint for an abbreviation/code column.

    NULL values are allowed so nullable code columns remain optional.
    """
    return CheckConstraint(
        f"{column} IS NULL OR {column} ~ '{DOMAIN_NAME_REGEX}'",
        name=constraint_name,
    )


# ---------------------------------------------------------------------------
# Lookup / reference tables (naming-convention dictionaries)
# ---------------------------------------------------------------------------
class LookupMixin:
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    abbreviation: Mapped[str] = mapped_column(String(20), nullable=False)
    max_length: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Phase 6 Task 2 (Req 2.1) — renamed from `notes`; every registry now
    # calls this "Description" for consistent terminology.
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Per record-type case enforcement applied to abbreviation + name fields.
    # Bug fix (post-Phase-6 QA) — defaults to "lowercase", not "mixed":
    # forced derivation (crud.py's `_auto_abbreviate`) otherwise preserves
    # whatever casing `full_name` happens to be typed in (e.g.
    # "Virtualfactor" -> "Vrtlfctr"), which reads nothing like the
    # conventional lowercase domain-style codes ("vf") every seeded
    # abbreviation in this app already uses.
    case_enforcement: Mapped[str] = mapped_column(
        _case_enum("case_enforcement"), nullable=False, default="lowercase",
        server_default="lowercase",
    )
    # How the abbreviation is auto-derived from the full name. Bug fix
    # (post-Phase-6 QA) — defaults to "consonants" (Hoymeaseguro -> hm),
    # not "manual": crud.py's `_auto_abbreviate` now forces derivation on
    # every lookup regardless of this value, and treats an existing
    # "manual" row (the old default) the same as "consonants" too — see
    # that function's docstring.
    trim_mode: Mapped[str] = mapped_column(
        _trim_enum("trim_mode"), nullable=False, default="consonants",
        server_default="consonants",
    )

    @declared_attr.directive
    def __table_args__(cls):
        # Domain-name charset CHECK on the shared abbreviation column.
        return (
            _charset_check(
                "abbreviation", f"ck_{cls.__tablename__}_abbreviation_charset"
            ),
        )


class Organization(LookupMixin, Base):
    __tablename__ = "organizations"

    # Phase 6 Task 9 (Req 4.1) — lucide-react icon name, same shape as the
    # 4 device-type lookups' own `icon` column below.
    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class Cloud(LookupMixin, Base):
    __tablename__ = "clouds"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class Region(LookupMixin, Base):
    __tablename__ = "regions"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Phase 6 Task 17 (Req 7.1) — an optional real-world point for this
    # region, so Region_Map can plot a marker instead of only highlighting
    # a whole country (the country-level approximation in regionGeo.ts).
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)


class Campus(LookupMixin, Base):
    __tablename__ = "campuses"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class Building(LookupMixin, Base):
    __tablename__ = "buildings"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Post-Phase-6 QA (round 4) — structured composition instead of
    # guessing the abbreviation from `full_name` text: "Main Building 1"
    # (building_type="Main", number=1) -> abbreviation "m1", deterministic
    # via crud.py's `_auto_abbreviate` (Building-specific branch), not
    # consonant-derived like every other LookupMixin lookup. Both optional
    # so an existing/legacy row without them keeps working (falls back to
    # the generic full_name-derived path).
    building_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)


class FloorSection(LookupMixin, Base):
    __tablename__ = "floor_sections"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class ComputeDeviceType(LookupMixin, Base):
    __tablename__ = "compute_device_types"

    # FEAT-6 (6B): optional Visio Café stencil for this device model. When set,
    # the rack diagram embeds the cached SVG instead of a plain rectangle.
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Phase 4 Req 14: a separate stencil for the back face.
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Phase 5 Req 6.2/7.1: a lucide-react icon name, rendered per row in the
    # owning device's grid (e.g. "Server"). Free text, not FK-constrained —
    # the frontend falls back to a generic icon for an unrecognised name.
    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Phase 6 Task 33 (Req 13.1) — Hardware_Spec fields, populated manually
    # or via the Icecat/Brave Search lookup flow (Tasks 34-37). All nullable
    # — a device-type row with no confirmed specs yet shows blanks, not
    # zeros/placeholders.
    rack_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cpu_sockets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_cpu_cores: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_memory_gb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    drive_bays: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_power_watts: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Brand(LookupMixin, Base):
    __tablename__ = "brands"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class DeviceRole(LookupMixin, Base):
    __tablename__ = "device_roles"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class NetworkDeviceType(LookupMixin, Base):
    __tablename__ = "network_device_types"

    # FEAT-6 (6B): optional Visio Café stencil for this device model.
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Phase 4 Req 14: a separate stencil for the back face.
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Phase 5 Req 6.2/7.1: lucide-react icon name rendered per device row.
    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Phase 6 Task 33 (Req 13.1) — Hardware_Spec fields; see
    # ComputeDeviceType's own comment above for the full rationale.
    rack_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    port_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    port_speed_gbps: Mapped[float | None] = mapped_column()
    poe_supported: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    max_power_watts: Mapped[int | None] = mapped_column(Integer, nullable=True)


class NetworkSubtype(LookupMixin, Base):
    __tablename__ = "network_subtypes"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class OsFamily(LookupMixin, Base):
    __tablename__ = "os_families"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class OsVersion(LookupMixin, Base):
    __tablename__ = "os_versions"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class AppType(LookupMixin, Base):
    __tablename__ = "app_types"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class ClusterType(LookupMixin, Base):
    __tablename__ = "cluster_types"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class StorageDeviceType(LookupMixin, Base):
    __tablename__ = "storage_device_types"

    # FEAT-6 (6B): optional Visio Café stencil for this device model.
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Phase 4 Req 14: a separate stencil for the back face.
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Phase 5 Req 6.2/7.1: lucide-react icon name rendered per device row.
    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Phase 6 Task 33 (Req 13.1) — Hardware_Spec fields; see
    # ComputeDeviceType's own comment above for the full rationale.
    rack_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capacity_tb: Mapped[float | None] = mapped_column()
    drive_bays: Mapped[int | None] = mapped_column(Integer, nullable=True)
    interface_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    max_power_watts: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PowerDeviceType(LookupMixin, Base):
    """Phase 4 Req 17 — UPS/PDU models, so power devices can carry a stencil.

    Mirrors NetworkDeviceType/ComputeDeviceType/StorageDeviceType exactly:
    ``LookupMixin`` gives it full_name/abbreviation, and it carries the same
    front/back stencil pair.
    """

    __tablename__ = "power_device_types"

    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Phase 5 Req 6.2/7.1: lucide-react icon name rendered per device row.
    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Phase 6 Task 33 (Req 13.1) — Hardware_Spec fields; see
    # ComputeDeviceType's own comment above for the full rationale. A power
    # device's own "capacity" is what it SUPPLIES, not draws (unlike the
    # other 3 categories' max_power_watts), so it gets its own field names —
    # this is the literal "a UPS's max capacity and output count" example
    # from Requirement 13's user story.
    rack_units: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capacity_va: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_voltage: Mapped[str | None] = mapped_column(String(20), nullable=True)


class NetworkIdType(LookupMixin, Base):
    __tablename__ = "network_id_types"

    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


# ---------------------------------------------------------------------------
# Reference data (NON-naming lookup lists: addresses, etc.)
#
# These tables are deliberately kept separate from the naming-convention
# dictionaries above. They hold real-world reference values (e.g. postal
# addresses) that are looked up / referenced by other records but play no
# part in the auto-generated naming engine.
# ---------------------------------------------------------------------------
class SiteAddress(Base):
    __tablename__ = "site_addresses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    street: Mapped[str | None] = mapped_column(String(200))
    city: Mapped[str | None] = mapped_column(String(120))
    state_region: Mapped[str | None] = mapped_column(String(120))
    postal_code: Mapped[str | None] = mapped_column(String(40))
    country: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Physical layer
# ---------------------------------------------------------------------------
class Site(Base):
    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    organization_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id"))
    cloud_id: Mapped[int | None] = mapped_column(ForeignKey("clouds.id"))
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"))
    campus_id: Mapped[int | None] = mapped_column(ForeignKey("campuses.id"))
    building_id: Mapped[int | None] = mapped_column(ForeignKey("buildings.id"))
    floor_section_id: Mapped[int | None] = mapped_column(ForeignKey("floor_sections.id"))
    # Physical address — reference data, NOT a naming convention.
    site_address_id: Mapped[int | None] = mapped_column(ForeignKey("site_addresses.id"))
    simple_name: Mapped[str | None] = mapped_column(String(120))
    # FEAT-1: how simple_name is produced — "auto" (derived from
    # org+campus+region+sequence), "custom" (typed by the user) or "theme"
    # (picked from a themed name list, see theme_name / theme_category).
    site_code_type: Mapped[str] = mapped_column(
        _site_code_type_enum("site_code_type"), nullable=False,
        default="auto", server_default="auto",
    )
    # FEAT-3: themed fun name chosen for this site (when site_code_type=theme).
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    vf_long_name: Mapped[str | None] = mapped_column(String(200))
    vf_short_name: Mapped[str | None] = mapped_column(String(120))
    tia606b_name: Mapped[str | None] = mapped_column(String(200))
    # Phase 5 Task 28 (Req 23.1/23.2/23.3) — gates vf_long_name/vf_short_name/
    # tia606b_name only; site_code_type above already has its own separate
    # auto/custom/theme mode for simple_name, untouched by this column.
    naming_mode: Mapped[str] = mapped_column(
        _naming_mode_enum("site_naming_mode"), nullable=False,
        default="auto", server_default="auto",
    )
    # Arbitrary user-defined columns (dynamic column feature). Stored as JSON.
    custom_fields: Mapped[dict | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Physical hierarchy: Site > Datacenter > Floor > Room > Rack
# ---------------------------------------------------------------------------
class Datacenter(Base):
    __tablename__ = "datacenters"
    __table_args__ = (
        _charset_check("code", "ck_datacenters_code_charset"),
        _charset_check("iata_code", "ck_datacenters_iata_code_charset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str | None] = mapped_column(String(16))  # abbreviation
    description: Mapped[str | None] = mapped_column(Text)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    # FEAT-5: geographic identity. The IATA airport code of the nearest major
    # airport is the industry-standard city component for datacenter names.
    city: Mapped[str | None] = mapped_column(String(120))
    iata_code: Mapped[str | None] = mapped_column(String(10))
    # Generated from the parent site + IATA code (see naming.generate_datacenter).
    vf_long_name: Mapped[str | None] = mapped_column(String(200))
    # Post-Phase-6 QA (round 3) — "fantastic"/themed nickname, alongside
    # (not instead of) the real coded `code`, mirroring DatacenterFloor's
    # existing shape (migration 0033_datacenter_theme_name).
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    # Per record-type case enforcement for this hierarchy level.
    case_enforcement: Mapped[str] = mapped_column(
        _case_enum("dc_case_enforcement"), nullable=False, default="mixed",
        server_default="mixed",
    )
    # Phase 5 Task 28 (Req 23.1/23.2/23.3) — gates vf_long_name.
    naming_mode: Mapped[str] = mapped_column(
        _naming_mode_enum("datacenter_naming_mode"), nullable=False,
        default="auto", server_default="auto",
    )
    notes: Mapped[str | None] = mapped_column(Text)


class DatacenterFloor(Base):
    __tablename__ = "datacenter_floors"
    __table_args__ = (
        _charset_check("code", "ck_datacenter_floors_code_charset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str | None] = mapped_column(String(16))
    floor_number: Mapped[int | None] = mapped_column(Integer)
    datacenter_id: Mapped[int | None] = mapped_column(ForeignKey("datacenters.id"))
    # FEAT-3: optional themed fun name for this floor.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    case_enforcement: Mapped[str] = mapped_column(
        _case_enum("floor_case_enforcement"), nullable=False, default="mixed",
        server_default="mixed",
    )
    description: Mapped[str | None] = mapped_column(Text)
    # Phase 5 Task 26 (Req 21.3) — an uploaded floor-plan image, set by
    # POST /blueprints/datacenter-floors/{id} (backend/app/routers/special.py).
    blueprint_url: Mapped[str | None] = mapped_column(String(500))
    # Phase 6 Task 13 (Req 6.1/6.3) — gates the new auto-generated `code`
    # (F{n}), same toggle shape as every other naming-engine field.
    naming_mode: Mapped[str] = mapped_column(
        _naming_mode_enum("floor_naming_mode"), nullable=False,
        default="auto", server_default="auto",
    )


class Room(Base):
    __tablename__ = "rooms"
    __table_args__ = (
        _charset_check("code", "ck_rooms_code_charset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str | None] = mapped_column(String(16))
    datacenter_floor_id: Mapped[int | None] = mapped_column(
        ForeignKey("datacenter_floors.id")
    )
    # FEAT-3: optional themed fun name for this room.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    case_enforcement: Mapped[str] = mapped_column(
        _case_enum("room_case_enforcement"), nullable=False, default="mixed",
        server_default="mixed",
    )
    description: Mapped[str | None] = mapped_column(Text)
    # Phase 5 Task 26 (Req 21.3) — an uploaded floor-plan image, set by
    # POST /blueprints/rooms/{id}.
    blueprint_url: Mapped[str | None] = mapped_column(String(500))


class Section(Base):
    """Phase 5 Task 27 — an optional subdivision within a Room (Req 22.1).

    Unlike Room's ``datacenter_floor_id`` (nullable — a Room always has a
    Floor conceptually, but the column stayed nullable for the same
    backward-compatibility reason every other hierarchy FK on these tables
    is nullable), ``room_id`` here is NOT NULL: a Section always belongs to
    exactly one Room (Req 22.1's "Section... within a Room").
    """

    __tablename__ = "sections"
    __table_args__ = (
        _charset_check("code", "ck_sections_code_charset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str | None] = mapped_column(String(16))
    room_id: Mapped[int] = mapped_column(ForeignKey("rooms.id"), nullable=False)
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    case_enforcement: Mapped[str] = mapped_column(
        _case_enum("section_case_enforcement"), nullable=False, default="mixed",
        server_default="mixed",
    )
    description: Mapped[str | None] = mapped_column(Text)
    # Phase 5 Task 27 (Req 22.3) — an uploaded floor-plan image, set by
    # POST /blueprints/sections/{id}.
    blueprint_url: Mapped[str | None] = mapped_column(String(500))
    # Phase 6 Task 13 (Req 6.2/6.3) — gates the new auto-generated `code`
    # (S{n}), same toggle shape as every other naming-engine field.
    naming_mode: Mapped[str] = mapped_column(
        _naming_mode_enum("section_naming_mode"), nullable=False,
        default="auto", server_default="auto",
    )


class RackType(Base):
    """Reference table of standard rack heights / categories (e.g. 42U)."""

    __tablename__ = "rack_types"
    __table_args__ = (
        _charset_check("code", "ck_rack_types_code_charset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    code: Mapped[str | None] = mapped_column(String(16))
    total_units: Mapped[int] = mapped_column(Integer, default=42)
    case_enforcement: Mapped[str] = mapped_column(
        _case_enum("rack_type_case_enforcement"), nullable=False, default="mixed",
        server_default="mixed",
    )
    description: Mapped[str | None] = mapped_column(Text)
    # Phase 6 Task 9 (Req 4.1) — lucide-react icon name.
    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class Rack(Base):
    __tablename__ = "racks"
    __table_args__ = (
        _charset_check("code", "ck_racks_code_charset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    # Physical hierarchy links (nullable for backward compatibility).
    datacenter_floor_id: Mapped[int | None] = mapped_column(
        ForeignKey("datacenter_floors.id")
    )
    room_id: Mapped[int | None] = mapped_column(ForeignKey("rooms.id"))
    # Phase 5 Task 27 (Req 22.2) — a Rack may belong to a Floor, a Room, or a
    # Section, but only one of the three (enforced at the app layer, see
    # crud._validate_rack — the three columns are independently nullable at
    # the schema level, consistent with every other hierarchy FK here).
    section_id: Mapped[int | None] = mapped_column(ForeignKey("sections.id"))
    rack_type_id: Mapped[int | None] = mapped_column(ForeignKey("rack_types.id"))
    code: Mapped[str | None] = mapped_column(String(16))  # abbreviation
    grid_coordinates: Mapped[str | None] = mapped_column(String(20))
    total_units: Mapped[int] = mapped_column(Integer, default=42)
    description: Mapped[str | None] = mapped_column(Text)
    vf_long_name: Mapped[str | None] = mapped_column(String(200))
    simple_name: Mapped[str | None] = mapped_column(String(120))
    # Round 6 QA — a real, catalogue-backed "fantastic name", same shape as
    # Site.theme_name/theme_category (migration 0037_physical_asset_theme_
    # names). Independent of `simple_name`: naming.generate_rack never
    # touches either.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    # Phase 5 Task 28 (Req 23.1/23.2/23.3) — gates vf_long_name.
    naming_mode: Mapped[str] = mapped_column(
        _naming_mode_enum("rack_naming_mode"), nullable=False,
        default="auto", server_default="auto",
    )
    # Phase 6 Task 26 (Req 10.1) — Universal_Stencil_Override: an optional
    # per-RECORD stencil, distinct from every device-TYPE lookup's own
    # stencil_url above (ComputeDeviceType etc.). When set, diagrams render
    # THIS device's own graphic instead of falling back to its type's
    # stencil (Req 10.2). Added to every hardcoded device/entity table that
    # can be stored in the CMDB, per the user's explicit "apply to
    # everything" scope decision — including Rack, even though nothing
    # currently draws a Rack itself as a stencil target (it's the elevation
    # frame the diagram is drawn INTO, not a mounted item); the column
    # exists for schema completeness and future use, not wired into
    # RackDiagramSVG's own rendering.
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)


class RackUnit(Base):
    __tablename__ = "rack_units"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rack_id: Mapped[int] = mapped_column(ForeignKey("racks.id"))
    unit_number: Mapped[int] = mapped_column(Integer)
    device_type: Mapped[str] = mapped_column(String(20), default="empty")  # server/switch/pdu/patchpanel/ups/empty
    device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    device_table: Mapped[str | None] = mapped_column(String(50), nullable=True)
    label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    height_units: Mapped[int] = mapped_column(Integer, default=1)
    side: Mapped[str] = mapped_column(String(10), default="front")  # front/rear/both
    notes: Mapped[str | None] = mapped_column(Text)


class PowerDevice(Base):
    __tablename__ = "power_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    rack_id: Mapped[int | None] = mapped_column(ForeignKey("racks.id"))
    device_type: Mapped[str] = mapped_column(String(10), default="pdu")  # ups/pdu
    # Phase 4 Req 17: optional link to a PowerDeviceType lookup row, so a
    # power device can carry a stencil. Additive — brand/model stay free text.
    device_type_id: Mapped[int | None] = mapped_column(ForeignKey("power_device_types.id"))
    device_number: Mapped[int | None] = mapped_column(Integer)
    brand: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(120))
    serial_number: Mapped[str | None] = mapped_column(String(120))
    vf_long_name: Mapped[str | None] = mapped_column(String(200))
    # Round 6 QA — a real, catalogue-backed "fantastic name" (migration
    # 0037_physical_asset_theme_names); PowerDevice had no nickname field
    # at all before this.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    # Phase 5 Task 23 (Req 19.1) — an uploaded photo of this specific unit,
    # set by POST /photos/power-devices/{id} (backend/app/photos.py).
    photo_url: Mapped[str | None] = mapped_column(String(500))
    # Phase 5 Task 28 (Req 23.1/23.2/23.3) — gates vf_long_name.
    naming_mode: Mapped[str] = mapped_column(
        _naming_mode_enum("power_device_naming_mode"), nullable=False,
        default="auto", server_default="auto",
    )
    # Phase 6 Task 26 (Req 10.1/10.2) — per-record Stencil_Override; see
    # Rack's own comment above for the full rationale. Wins over
    # PowerDeviceType.stencil_url when set (PowerDeviceView.tsx).
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)


class PowerOutlet(Base):
    __tablename__ = "power_outlets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    power_device_id: Mapped[int | None] = mapped_column(ForeignKey("power_devices.id"))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    rack_id: Mapped[int | None] = mapped_column(ForeignKey("racks.id"))
    # Post-Phase-6 QA (round 4) — "Treat wall section as section, according
    # to TIA": a real reference to the `Section` hierarchy level (which
    # already carries a TIA-606-derived `code`, naming.generate_section's
    # "S{n}" per room), replacing the old free-text `wall_section`. That
    # column is kept (not dropped) for backward compatibility with any
    # existing hand-typed data, but the frontend no longer edits it.
    section_id: Mapped[int | None] = mapped_column(ForeignKey("sections.id"))
    wall_section: Mapped[str | None] = mapped_column(String(40))
    port_number: Mapped[int | None] = mapped_column(Integer)
    outlet_type: Mapped[str | None] = mapped_column(String(20))
    label: Mapped[str | None] = mapped_column(String(120))
    # Round 6 QA — a real, catalogue-backed "fantastic name" (migration
    # 0037_physical_asset_theme_names); PowerOutlet had no nickname field
    # of its own before this (`label` is a plain free-text field).
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))

    load_type: Mapped[str | None] = mapped_column(String(60))
    load_id: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)


class PatchPanel(Base):
    __tablename__ = "patch_panels"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rack_id: Mapped[int | None] = mapped_column(ForeignKey("racks.id"))
    rack_unit: Mapped[int | None] = mapped_column(Integer)
    port_count: Mapped[int] = mapped_column(Integer, default=24)
    panel_id_label: Mapped[str | None] = mapped_column(String(40))
    # Round 6 QA — a real, catalogue-backed "fantastic name" (migration
    # 0037_physical_asset_theme_names); PatchPanel had no nickname field
    # at all before this.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    side: Mapped[str] = mapped_column(String(10), default="front")
    # Phase 5 Task 23 (Req 19.1) — an uploaded photo of this specific panel.
    photo_url: Mapped[str | None] = mapped_column(String(500))
    # Phase 5 Task 28 (Req 23.1/23.2/23.3) — gates panel_id_label.
    naming_mode: Mapped[str] = mapped_column(
        _naming_mode_enum("patch_panel_naming_mode"), nullable=False,
        default="auto", server_default="auto",
    )
    # Phase 6 Task 26 (Req 10.1/10.2) — per-record Stencil_Override; see
    # Rack's own comment above. PatchPanel never had a device-TYPE stencil
    # concept at all (no Device_Type_Lookup for it), so this is the ONLY
    # stencil source for a patch panel going forward (PatchPanelDiagramSVG).
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)


class PatchPanelPort(Base):
    __tablename__ = "patch_panel_ports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patch_panel_id: Mapped[int] = mapped_column(ForeignKey("patch_panels.id"))
    port_number: Mapped[int] = mapped_column(Integer)
    label: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)


class Cable(Base):
    __tablename__ = "cables"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cable_type: Mapped[str] = mapped_column(String(20), default="patchcord")  # structured/patchcord
    port_a_type: Mapped[str | None] = mapped_column(String(40))
    port_a_id: Mapped[int | None] = mapped_column(Integer)
    port_b_type: Mapped[str | None] = mapped_column(String(40))
    port_b_id: Mapped[int | None] = mapped_column(Integer)
    label_a: Mapped[str | None] = mapped_column(String(120))
    label_b: Mapped[str | None] = mapped_column(String(120))
    media_type: Mapped[str | None] = mapped_column(String(40))
    length_meters: Mapped[float | None] = mapped_column()
    # FEAT-6 (6C): auto-generated Cable_Label ({from}-{a}->{to}-{b}), produced
    # by naming.generate_cable. Additive — the a/b shape above is preserved.
    label: Mapped[str | None] = mapped_column(String(200))
    # Phase 4 Req 20 — true when this row was created/maintained by the
    # Cable_Sync_Service from a DeviceInterface's connected-* fields, rather
    # than by an operator through the Connect panel or a direct cable CRUD
    # call. Only auto-generated rows are ever auto-updated/auto-deleted.
    auto_generated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    notes: Mapped[str | None] = mapped_column(Text)
    # ADR-002 §4 / TIA-606-D — a cable's own record fields. The legacy
    # port_a_*/port_b_* columns above stay (deprecated) for existing rows.
    code: Mapped[str | None] = mapped_column(String(20), unique=True)
    media: Mapped[str | None] = mapped_column(String(40))
    a_port_id: Mapped[int | None] = mapped_column(ForeignKey("ports.id"))
    b_port_id: Mapped[int | None] = mapped_column(ForeignKey("ports.id"))
    media_category: Mapped[str | None] = mapped_column(String(60))
    pair_or_fiber_count: Mapped[int | None] = mapped_column(Integer)
    fiber_color: Mapped[str | None] = mapped_column(String(30))
    termination_hardware: Mapped[str | None] = mapped_column(String(60))
    pathway: Mapped[str | None] = mapped_column(String(120))
    service_status: Mapped[str | None] = mapped_column(String(30))
    test_reference: Mapped[str | None] = mapped_column(String(120))
    install_date: Mapped[date | None] = mapped_column(Date)
    work_order: Mapped[str | None] = mapped_column(String(60))
    bundle_id: Mapped[str | None] = mapped_column(String(60))
    label_printed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    reprint_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))


class Domain(Base):
    __tablename__ = "domains"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    region: Mapped[str | None] = mapped_column(String(60))
    account_id: Mapped[str | None] = mapped_column(String(60))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    deprecated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_id: Mapped[int | None] = mapped_column(ForeignKey("domains.id"))
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("kind IN ('premises', 'cloud', 'cloud_account', 'onprem')", name="ck_domains_kind"),
    )


class NamingRule(Base):
    __tablename__ = "naming_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    rule_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    template: Mapped[str] = mapped_column(Text, nullable=False)
    separator: Mapped[str] = mapped_column(String(10), default="")
    max_length: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("rule_kind IN ('short_name', 'long_name', 'tia_path', 'label')", name="ck_naming_rules_rule_kind"),
        UniqueConstraint("entity_type", "rule_kind", name="uq_naming_rules_entity_type_rule_kind"),
    )


class LabelTemplate(Base):
    __tablename__ = "label_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    media_code: Mapped[str] = mapped_column(String(20), nullable=False)
    object_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    lines: Mapped[list] = mapped_column(JSONB, nullable=False)
    qr_field: Mapped[str | None] = mapped_column(String(60))
    max_lines: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    __table_args__ = (
        CheckConstraint("media_code IN ('tze-18', 'tze-fx-12', 'dymo-25x54', 'hse')", name="ck_label_templates_media_code"),
        CheckConstraint("object_kind IN ('device', 'port', 'cable', 'asset')", name="ck_label_templates_object_kind"),
        UniqueConstraint("media_code", "object_kind", name="uq_label_templates_media_object"),
    )


class UniqueClaim(Base):
    __tablename__ = "unique_claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    field_key: Mapped[str] = mapped_column(String(60), nullable=False)
    value: Mapped[str] = mapped_column(String(200), nullable=False)
    domain_id: Mapped[int | None] = mapped_column(ForeignKey("domains.id"))
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("status IN ('active', 'retired')", name="ck_unique_claims_status"),
        Index("ix_unique_claims_entity_type_field_key_value_coalesce_domain", "entity_type", "field_key", "value", text("COALESCE(domain_id, 0)"), unique=True),
    )


class Port(Base):
    __tablename__ = "ports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(40), nullable=False)
    owner_id: Mapped[int] = mapped_column(Integer, nullable=False)
    port_name: Mapped[str] = mapped_column(String(40), nullable=False)
    port_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint("port_kind IN ('rj45', 'sfp', 'hdmi', 'dp', 'usbc', 'tb', 'power', 'other')", name="ck_ports_port_kind"),
        UniqueConstraint("owner_type", "owner_id", "port_name", name="uq_ports_owner_port"),
    )



class StencilAnchor(Base):
    """Phase 4 Req 19 — a precise port/U join point mapped onto a stencil.

    ``owner_resource``/``owner_id`` identify the device-type lookup row the
    stencil belongs to (the same ``{resource}-{id}`` pair the stencil cache
    already keys on). ``x``/``y`` are normalized 0..1 fractions of the
    rendered stencil box, so one mapping works at any render scale. When no
    matching row exists for a (owner, face, port_key), rendering falls back to
    the computed Convention_Layout — mapping is optional per port.
    """

    __tablename__ = "stencil_anchors"
    __table_args__ = (
        UniqueConstraint(
            "owner_resource", "owner_id", "face", "port_key",
            name="uq_stencil_anchor_owner_face_port",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_resource: Mapped[str] = mapped_column(String(40), nullable=False)
    owner_id: Mapped[int] = mapped_column(Integer, nullable=False)
    face: Mapped[str] = mapped_column(String(10), nullable=False, default="front")
    port_key: Mapped[str] = mapped_column(String(80), nullable=False)
    x: Mapped[float] = mapped_column(nullable=False)
    y: Mapped[float] = mapped_column(nullable=False)
    label: Mapped[str | None] = mapped_column(String(120))


# ---------------------------------------------------------------------------
# Network layer
# ---------------------------------------------------------------------------
RESERVATION_ANCHOR_VALUES = ("from_end", "from_start")


class Vlan(Base):
    __tablename__ = "vlans"
    __table_args__ = (
        # Unique within a site (issue #33 multi-site): each site keeps its own
        # VLAN numbering plan, so the same number may exist on two sites.
        UniqueConstraint("site_id", "vlan_id", name="uq_vlan_site_vlanid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # VLAN number, unique per site (not globally — see uq_vlan_site_vlanid).
    # The old global UNIQUE was dropped by migration 0040.
    vlan_id: Mapped[int | None] = mapped_column(Integer)
    name: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    zone: Mapped[str | None] = mapped_column(String(20))
    # Every VLAN belongs to exactly one site.
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"), nullable=False)


class SubnetIpv4(Base):
    __tablename__ = "subnets_ipv4"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vlan_id: Mapped[int | None] = mapped_column(ForeignKey("vlans.id"))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    network_cidr: Mapped[str | None] = mapped_column(CIDR)
    gateway: Mapped[str | None] = mapped_column(INET)
    range_from: Mapped[str | None] = mapped_column(INET)
    range_to: Mapped[str | None] = mapped_column(INET)
    expansion_ceiling: Mapped[str | None] = mapped_column(INET)
    # Reservation pool: number of IPs reserved for special devices/services and
    # the direction reservations are auto-assigned from.
    reserved_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reservation_anchor: Mapped[str] = mapped_column(
        String(10), nullable=False, default="from_end", server_default="from_end"
    )
    description: Mapped[str | None] = mapped_column(Text)


class SubnetIpv6(Base):
    __tablename__ = "subnets_ipv6"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vlan_id: Mapped[int | None] = mapped_column(ForeignKey("vlans.id"))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    network_cidr: Mapped[str | None] = mapped_column(CIDR)
    range_from: Mapped[str | None] = mapped_column(INET)
    range_to: Mapped[str | None] = mapped_column(INET)
    reserved_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reservation_anchor: Mapped[str] = mapped_column(
        String(10), nullable=False, default="from_end", server_default="from_end"
    )
    description: Mapped[str | None] = mapped_column(Text)


class SubnetRoleAssignment(Base):
    __tablename__ = "subnet_role_assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subnet_ipv4_id: Mapped[int | None] = mapped_column(ForeignKey("subnets_ipv4.id"))
    subnet_ipv6_id: Mapped[int | None] = mapped_column(ForeignKey("subnets_ipv6.id"))
    role: Mapped[str] = mapped_column(String(30))
    slot_number: Mapped[int | None] = mapped_column(Integer)
    ipv4_address: Mapped[str | None] = mapped_column(INET)
    ipv6_address: Mapped[str | None] = mapped_column(INET)
    # Free-text reservation label (distinct from the structured `role`).
    label: Mapped[str | None] = mapped_column(String(80))
    # Locked reservations (e.g. the gateway) are protected from deletion.
    is_locked: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    assigned_device_id: Mapped[int | None] = mapped_column(Integer)
    assigned_device_table: Mapped[str | None] = mapped_column(String(50))
    notes: Mapped[str | None] = mapped_column(Text)


class NetworkDevice(Base):
    __tablename__ = "network_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    rack_id: Mapped[int | None] = mapped_column(ForeignKey("racks.id"))
    rack_unit: Mapped[int | None] = mapped_column(Integer)
    device_type_id: Mapped[int | None] = mapped_column(ForeignKey("network_device_types.id"))
    subtype_id: Mapped[int | None] = mapped_column(ForeignKey("network_subtypes.id"))
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id"))
    model: Mapped[str | None] = mapped_column(String(120))
    serial_number: Mapped[str | None] = mapped_column(String(120))
    consecutive: Mapped[int | None] = mapped_column(Integer)
    # Naming: base convention prefix + per-prefix auto-assigned sequence.
    name_prefix: Mapped[str | None] = mapped_column(String(40))
    sequence_number: Mapped[int | None] = mapped_column(Integer)
    os_version: Mapped[str | None] = mapped_column(String(60))
    description: Mapped[str | None] = mapped_column(Text)
    management_ipv4: Mapped[str | None] = mapped_column(INET)
    management_ipv6: Mapped[str | None] = mapped_column(INET)
    management_fqdn: Mapped[str | None] = mapped_column(String(200))
    default_ip: Mapped[str | None] = mapped_column(String(60))
    bitwarden_collection_ref: Mapped[str | None] = mapped_column(String(120))
    vf_long_name: Mapped[str | None] = mapped_column(String(200))
    # Phase 4 Req 10: the "Simple Name" shown in the UI. Free text, or set from
    # the networking-themed picker (theme_name/theme_category record which
    # catalogue entry was chosen, mirroring the FEAT-3 columns on sites).
    alternative_name: Mapped[str | None] = mapped_column(String(120))
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    vf_friendly_name: Mapped[str | None] = mapped_column(String(120))
    # Phase 5 Task 23 (Req 19.1) — an uploaded photo of this specific device.
    photo_url: Mapped[str | None] = mapped_column(String(500))
    # Phase 6 Task 26 (Req 10.1/10.2) — per-record Stencil_Override; see
    # Rack's own comment above. Wins over NetworkDeviceType.stencil_url when
    # set (RackView.tsx's stencilHrefByUnit).
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)
    # Phase 4 Req 21 — Ansible-depth facts (see PhysicalServer for the
    # rationale; identical shape on every fact-collectable device type).
    ansible_facts: Mapped[dict | None] = mapped_column(JSONB)
    cpu_cores: Mapped[int | None] = mapped_column(Integer)
    memory_mb: Mapped[int | None] = mapped_column(Integer)
    os_distribution: Mapped[str | None] = mapped_column(String(80))
    last_fact_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeviceInterface(Base):
    __tablename__ = "device_interfaces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # FEAT-6 (6C): relaxed to nullable so a data port can be owned by any device
    # class, not only a network device. Legacy rows keep this FK set.
    network_device_id: Mapped[int | None] = mapped_column(
        ForeignKey("network_devices.id"), nullable=True
    )
    # FEAT-6 (6C): polymorphic physical owner of this port. Holds the kebab-case
    # ENTITY_REGISTRY slug (e.g. "network-devices", "physical-servers") + id.
    # This answers "which device owns this port" (rack membership / back face);
    # it is DISTINCT from connected_device_* below, which is the far end of a
    # link. Resolution rule: use (owner_device_type, owner_device_id) when set,
    # else fall back to network_device_id.
    owner_device_type: Mapped[str | None] = mapped_column(String(40))
    owner_device_id: Mapped[int | None] = mapped_column(Integer)
    port_number: Mapped[int | None] = mapped_column(Integer)
    port_mode: Mapped[str | None] = mapped_column(String(20))  # access/trunk/aggregation/disabled
    portgroup: Mapped[str | None] = mapped_column(String(60))
    aggregation_id: Mapped[str | None] = mapped_column(String(60))
    pvid_vlan_id: Mapped[int | None] = mapped_column(ForeignKey("vlans.id"))
    description: Mapped[str | None] = mapped_column(Text)
    objective: Mapped[str | None] = mapped_column(String(120))
    speed: Mapped[str | None] = mapped_column(String(20))
    connected_device_type: Mapped[str | None] = mapped_column(String(40))
    connected_device_id: Mapped[int | None] = mapped_column(Integer)
    connected_port: Mapped[str | None] = mapped_column(String(40))
    admin_status: Mapped[str] = mapped_column(String(10), default="up")
    notes: Mapped[str | None] = mapped_column(Text)


class InterfaceVlanMembership(Base):
    __tablename__ = "interface_vlan_memberships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    interface_id: Mapped[int] = mapped_column(ForeignKey("device_interfaces.id"))
    vlan_id: Mapped[int] = mapped_column(ForeignKey("vlans.id"))
    tagged: Mapped[bool] = mapped_column(Boolean, default=True)


# ---------------------------------------------------------------------------
# Compute layer
# ---------------------------------------------------------------------------
class PhysicalServer(Base):
    __tablename__ = "physical_servers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    rack_id: Mapped[int | None] = mapped_column(ForeignKey("racks.id"))
    rack_unit: Mapped[int | None] = mapped_column(Integer)
    device_type_id: Mapped[int | None] = mapped_column(ForeignKey("compute_device_types.id"))
    cluster_type_id: Mapped[int | None] = mapped_column(ForeignKey("cluster_types.id"))
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id"))
    model: Mapped[str | None] = mapped_column(String(120))
    serial_number: Mapped[str | None] = mapped_column(String(120))
    part_number: Mapped[str | None] = mapped_column(String(120))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("device_roles.id"))
    os_family_id: Mapped[int | None] = mapped_column(ForeignKey("os_families.id"))
    os_version_id: Mapped[int | None] = mapped_column(ForeignKey("os_versions.id"))
    consecutive: Mapped[int | None] = mapped_column(Integer)
    # Naming: base convention prefix + per-prefix auto-assigned sequence.
    name_prefix: Mapped[str | None] = mapped_column(String(40))
    sequence_number: Mapped[int | None] = mapped_column(Integer)
    vf_long_name: Mapped[str | None] = mapped_column(String(200))
    vf_short_name: Mapped[str | None] = mapped_column(String(120))
    alternative_name: Mapped[str | None] = mapped_column(String(120))
    # Round 6 QA — a real, catalogue-backed "fantastic name" (migration
    # 0037_physical_asset_theme_names). `alternative_name` above used to be
    # the only stand-in for this ("Fantastic Name" in the grid) since there
    # was no theme_name column; it stays as a plain free-text alias field
    # now that theme_name is the real catalogue-picked one.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    management_ipv4: Mapped[str | None] = mapped_column(INET)
    management_ipv6: Mapped[str | None] = mapped_column(INET)
    management_fqdn: Mapped[str | None] = mapped_column(String(200))
    ilo_ipmi_ipv4: Mapped[str | None] = mapped_column(INET)
    ilo_ipmi_fqdn: Mapped[str | None] = mapped_column(String(200))
    ilo_ipmi_user: Mapped[str | None] = mapped_column(String(80))
    bitwarden_collection_ref: Mapped[str | None] = mapped_column(String(120))
    domain: Mapped[str | None] = mapped_column(String(120))
    bios_settings: Mapped[dict | None] = mapped_column(JSONB)
    # Phase 5 Task 23 (Req 19.1) — an uploaded photo of this specific server.
    photo_url: Mapped[str | None] = mapped_column(String(500))
    # Phase 6 Task 26 (Req 10.1/10.2) — per-record Stencil_Override; see
    # Rack's own comment above. Wins over ComputeDeviceType.stencil_url when
    # set (RackView.tsx's stencilHrefByUnit).
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)
    # Phase 4 Req 21 — Ansible-depth facts. `ansible_facts` is the catch-all
    # blob for whatever a fact-gathering run reports; a handful of common
    # keys are ALSO promoted to their own column for fast, typed access.
    ansible_facts: Mapped[dict | None] = mapped_column(JSONB)
    cpu_cores: Mapped[int | None] = mapped_column(Integer)
    memory_mb: Mapped[int | None] = mapped_column(Integer)
    os_distribution: Mapped[str | None] = mapped_column(String(80))
    last_fact_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VirtualMachine(Base):
    __tablename__ = "virtual_machines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host_server_id: Mapped[int | None] = mapped_column(ForeignKey("physical_servers.id"))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    cluster_type_id: Mapped[int | None] = mapped_column(ForeignKey("cluster_types.id"))
    os_family_id: Mapped[int | None] = mapped_column(ForeignKey("os_families.id"))
    os_version_id: Mapped[int | None] = mapped_column(ForeignKey("os_versions.id"))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("device_roles.id"))
    consecutive: Mapped[int | None] = mapped_column(Integer)
    # Naming: base convention prefix + per-prefix auto-assigned sequence.
    name_prefix: Mapped[str | None] = mapped_column(String(40))
    sequence_number: Mapped[int | None] = mapped_column(Integer)
    vf_short_name: Mapped[str | None] = mapped_column(String(120))
    friendly_name: Mapped[str | None] = mapped_column(String(120))
    # Round 6 QA — a real, catalogue-backed "fantastic name" (migration
    # 0037_physical_asset_theme_names); `friendly_name` above stays a plain
    # free-text alias field now that theme_name is the real catalogue-
    # picked one.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    management_ipv4: Mapped[str | None] = mapped_column(INET)
    management_ipv6: Mapped[str | None] = mapped_column(INET)
    management_fqdn: Mapped[str | None] = mapped_column(String(200))
    # Phase 6 Task 26 (Req 10.1/10.2) — per-record Stencil_Override; see
    # Rack's own comment above. VirtualMachine has no device-TYPE stencil
    # concept at all (hosted, no own Device_Type_Lookup), so this is the
    # only stencil source for a VM going forward.
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)
    # Phase 4 Req 21 — Ansible-depth facts (see PhysicalServer for the
    # rationale; identical shape on every fact-collectable device type).
    ansible_facts: Mapped[dict | None] = mapped_column(JSONB)
    cpu_cores: Mapped[int | None] = mapped_column(Integer)
    memory_mb: Mapped[int | None] = mapped_column(Integer)
    os_distribution: Mapped[str | None] = mapped_column(String(80))
    last_fact_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContainerApp(Base):
    __tablename__ = "containers_apps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host_vm_id: Mapped[int | None] = mapped_column(ForeignKey("virtual_machines.id"))
    host_server_id: Mapped[int | None] = mapped_column(ForeignKey("physical_servers.id"))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    container_type: Mapped[str] = mapped_column(String(10), default="cn")  # cn/ap
    app_type_id: Mapped[int | None] = mapped_column(ForeignKey("app_types.id"))
    version: Mapped[str | None] = mapped_column(String(30))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("device_roles.id"))
    consecutive: Mapped[int | None] = mapped_column(Integer)
    # Naming: base convention prefix + per-prefix auto-assigned sequence.
    name_prefix: Mapped[str | None] = mapped_column(String(40))
    sequence_number: Mapped[int | None] = mapped_column(Integer)
    vf_short_name: Mapped[str | None] = mapped_column(String(120))
    friendly_name: Mapped[str | None] = mapped_column(String(120))
    # Round 6 QA — a real, catalogue-backed "fantastic name" (migration
    # 0037_physical_asset_theme_names); `friendly_name` above stays a plain
    # free-text alias field now that theme_name is the real catalogue-
    # picked one.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)
    ipv4_address: Mapped[str | None] = mapped_column(INET)
    ipv6_address: Mapped[str | None] = mapped_column(INET)
    # Phase 6 Task 26 (Req 10.1/10.2) — per-record Stencil_Override; see
    # Rack's own comment above. ContainerApp has no device-TYPE stencil
    # concept at all and no rack/graphical diagram surface today either —
    # added for schema completeness per the "apply to everything" scope
    # decision, exposed via its own detail page (Req 10.4) even without a
    # diagram consumer yet.
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)
    # Phase 4 Req 21 — Ansible-depth facts (see PhysicalServer for the
    # rationale; identical shape on every fact-collectable device type).
    ansible_facts: Mapped[dict | None] = mapped_column(JSONB)
    cpu_cores: Mapped[int | None] = mapped_column(Integer)
    memory_mb: Mapped[int | None] = mapped_column(Integer)
    os_distribution: Mapped[str | None] = mapped_column(String(80))
    last_fact_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workstation(Base):
    __tablename__ = "workstations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"))
    device_type_id: Mapped[int | None] = mapped_column(ForeignKey("compute_device_types.id"))
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id"))
    serial_number: Mapped[str | None] = mapped_column(String(120))
    role_id: Mapped[int | None] = mapped_column(ForeignKey("device_roles.id"))
    os_family_id: Mapped[int | None] = mapped_column(ForeignKey("os_families.id"))
    os_version_id: Mapped[int | None] = mapped_column(ForeignKey("os_versions.id"))
    consecutive: Mapped[int | None] = mapped_column(Integer)
    # Naming: base convention prefix + per-prefix auto-assigned sequence.
    name_prefix: Mapped[str | None] = mapped_column(String(40))
    sequence_number: Mapped[int | None] = mapped_column(Integer)
    vf_long_name: Mapped[str | None] = mapped_column(String(200))
    vf_short_name: Mapped[str | None] = mapped_column(String(120))
    alternative_name: Mapped[str | None] = mapped_column(String(120))
    # Round 6 QA — a real, catalogue-backed "fantastic name" (migration
    # 0037_physical_asset_theme_names); `alternative_name` above stays a
    # plain free-text alias field now that theme_name is the real
    # catalogue-picked one.
    theme_name: Mapped[str | None] = mapped_column(String(120))
    theme_category: Mapped[str | None] = mapped_column(String(40))
    management_ipv4: Mapped[str | None] = mapped_column(INET)
    management_fqdn: Mapped[str | None] = mapped_column(String(200))
    bitwarden_collection_ref: Mapped[str | None] = mapped_column(String(120))
    # Phase 5 Task 23 (Req 19.1) — an uploaded photo of this specific unit.
    photo_url: Mapped[str | None] = mapped_column(String(500))
    # Phase 6 Task 26 (Req 10.1/10.2) — per-record Stencil_Override; see
    # Rack's own comment above. Wins over ComputeDeviceType.stencil_url when
    # set — Workstation isn't rack-mounted in this app's diagrams today, but
    # DeviceOverviewForm.tsx exposes the same control as the other 3
    # DeviceDashboard-covered types (Req 10.4).
    stencil_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    stencil_url_back: Mapped[str | None] = mapped_column(String(500), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text)
    # Phase 4 Req 21 — Ansible-depth facts (see PhysicalServer for the
    # rationale; identical shape on every fact-collectable device type).
    ansible_facts: Mapped[dict | None] = mapped_column(JSONB)
    cpu_cores: Mapped[int | None] = mapped_column(Integer)
    memory_mb: Mapped[int | None] = mapped_column(Integer)
    os_distribution: Mapped[str | None] = mapped_column(String(80))
    last_fact_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------------------
# IPAM
# ---------------------------------------------------------------------------
class IpAssignment(Base):
    """
    ``auto_generated`` (Phase 6 Task 39, Req 14) — set on any row
    ``ip_auto_sync.py`` itself created from a hardcoded device's own
    IP-bearing column(s) (e.g. ``PhysicalServer.management_ipv4``).
    Mirrors ``Cable.auto_generated``'s exact role/rationale: ONLY a row
    with this flag set is ever auto-updated or auto-deleted by that sync,
    so an operator's own manually-created IpAssignment row is never
    silently touched even if it happens to match the same
    (assigned_to_type, assigned_to_id, interface_name) tuple.
    """

    __tablename__ = "ip_assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subnet_ipv4_id: Mapped[int | None] = mapped_column(ForeignKey("subnets_ipv4.id"))
    subnet_ipv6_id: Mapped[int | None] = mapped_column(ForeignKey("subnets_ipv6.id"))
    ipv4_address: Mapped[str | None] = mapped_column(INET)
    ipv6_address: Mapped[str | None] = mapped_column(INET)
    assigned_to_type: Mapped[str | None] = mapped_column(String(50))
    assigned_to_id: Mapped[int | None] = mapped_column(Integer)
    interface_name: Mapped[str | None] = mapped_column(String(60))
    dns_name: Mapped[str | None] = mapped_column(String(200))
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active/reserved/deprecated
    notes: Mapped[str | None] = mapped_column(Text)
    auto_generated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
class ChangeLog(Base):
    __tablename__ = "change_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_name: Mapped[str] = mapped_column(String(60))
    record_id: Mapped[int | None] = mapped_column(Integer)
    field_name: Mapped[str | None] = mapped_column(String(80))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    change_source: Mapped[str] = mapped_column(String(30), default="web_ui")

# Alerting
class AlertRule(Base):
    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    entity_types: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    change_actions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    filter: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    channels: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AlertDelivery(Base):
    __tablename__ = "alert_deliveries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("alert_rules.id"), nullable=False)
    change_log_id: Mapped[int | None] = mapped_column(ForeignKey("change_log.id"))
    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------------
# Global abbreviation registry
#
# Every abbreviation / code used anywhere in the system is mirrored here so a
# single case-insensitive UNIQUE index guarantees global uniqueness across ALL
# record types. Rows are kept in sync by the CRUD layer (and the seeder).
# ---------------------------------------------------------------------------
class AbbreviationRegistry(Base):
    __tablename__ = "abbreviation_registry"
    __table_args__ = (
        # Case-insensitive global uniqueness on the abbreviation value.
        Index(
            "uq_abbreviation_registry_lower",
            text("lower(abbreviation)"),
            unique=True,
        ),
        _charset_check("abbreviation", "ck_abbreviation_registry_charset"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    abbreviation: Mapped[str] = mapped_column(String(40), nullable=False)
    # Which table + row currently owns this abbreviation.
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    field_name: Mapped[str] = mapped_column(String(40), nullable=False, default="abbreviation")


# ---------------------------------------------------------------------------
# Generic Entity Framework (Phase 5, Sub-phase C)
#
# A reference-data-driven layer on top of the hardcoded models above: an
# administrator can define new entity types (EntityTypeDef, Task 16) with
# custom fields (EntityFieldDef, Task 17) backed by named field types
# (FieldTypeDef, this table), and manage records of those types
# (GenericEntity, Task 18) without any code change. See design.md's "Key
# Decisions" for why this is JSONB-backed rather than dynamic DDL.
# ---------------------------------------------------------------------------
class FieldTypeDef(Base):
    """Phase 5 Task 14 — a named field type available when defining custom
    Entity_Field_Defs on an Entity_Type_Def.

    ``builtin`` rows (the 6 seeded storage kinds themselves, used verbatim)
    are protected from deletion by the API layer, not the schema — an
    administrator can still add further NAMED types on top of the same 6
    storage kinds (e.g. "MAC Address" -> storage_kind="text").
    """

    __tablename__ = "field_type_defs"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_field_type_defs_slug"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    storage_kind: Mapped[str] = mapped_column(
        _storage_kind_enum("field_type_def_storage_kind"), nullable=False
    )
    builtin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    description: Mapped[str | None] = mapped_column(Text)
    # Phase 6 Task 9 (Req 4.1) — lucide-react icon name.
    icon: Mapped[str | None] = mapped_column(String(60), nullable=True)


class EntityTypeDef(Base):
    """Phase 5 Task 16 — an admin-defined kind of managed asset.

    ``capabilities`` is a JSONB array of strings drawn from
    ``CAPABILITY_VALUES`` (validated at the application layer in
    ``crud._validate_entity_type_def`` — Postgres has no cheap way to CHECK
    "every element of this JSON array is one of N strings" the way a scalar
    CHECK constrains a single column). Not every type needs every
    capability: a "Monitor" custom type might enable ``photo`` +
    ``power_ports`` without ``ansible_managed``, for example.
    """

    __tablename__ = "entity_type_defs"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_entity_type_defs_slug"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(60), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    icon: Mapped[str | None] = mapped_column(String(60))
    capabilities: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    description: Mapped[str | None] = mapped_column(Text)


class EntityFieldDef(Base):
    """Phase 5 Task 17 — a custom field on an Entity_Type_Def.

    ``field_type_id`` names which Field_Type_Def (and therefore storage
    kind) backs this field's values inside a Generic_Entity's ``attributes``
    JSONB (Task 18). ``reference_target_type`` only applies when the field
    type's storage_kind is "reference" — it names the entity-registry slug
    the value points at (kept nullable/free here; not enforced at the DB
    layer, same rationale as EntityTypeDef.capabilities).

    ``sort_order`` drives display order in the generic dynamic form/grid
    (Task 20) — administrators can reorder fields without changing `key`.
    """

    __tablename__ = "entity_field_defs"
    __table_args__ = (
        UniqueConstraint(
            "entity_type_id", "key", name="uq_entity_field_defs_entity_type_key"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type_id: Mapped[int] = mapped_column(
        ForeignKey("entity_type_defs.id"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(60), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    field_type_id: Mapped[int] = mapped_column(
        ForeignKey("field_type_defs.id"), nullable=False
    )
    required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    reference_target_type: Mapped[str | None] = mapped_column(String(60))
    max_len: Mapped[int | None] = mapped_column(Integer)
    regex: Mapped[str | None] = mapped_column(String(300))
    enum_values: Mapped[list | None] = mapped_column(JSONB)
    default_value: Mapped[Any | None] = mapped_column(JSONB)
    unique_scope: Mapped[str] = mapped_column(String(10), nullable=False, default="none", server_default="none")
    visible_in: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default="[]")
    immutable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")


class FieldVisibilityOverride(Base):
    """Phase 5 Task 24 — administrator control over whether a named field
    (column) appears on a named hardcoded entity's grid, without a code
    change (Req 20.1/20.2).

    The absence of a row for an (``entity_slug``, ``field_key``) pair means
    "visible" (the field's normal/default state); a row only needs to exist
    when an administrator wants to deviate from that default. ``entity_slug``
    is an ``ENTITY_REGISTRY`` slug (e.g. ``"network-devices"``), ``field_key``
    a model field/column name (e.g. ``"serial_number"``) — neither is FK/
    enum-constrained, since the set of valid (slug, field) pairs spans every
    registered resource's columns and would be expensive to enumerate and
    keep in sync here; the frontend grid simply ignores an override that
    doesn't name one of its own columns.
    """

    __tablename__ = "field_visibility_overrides"
    __table_args__ = (
        UniqueConstraint(
            "entity_slug", "field_key", name="uq_field_visibility_overrides_entity_field"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_slug: Mapped[str] = mapped_column(String(60), nullable=False)
    field_key: Mapped[str] = mapped_column(String(80), nullable=False)
    visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class GenericEntity(Base):
    """Phase 5 Task 18 — a record of an admin-defined Entity_Type_Def.

    ``attributes`` is a JSONB object holding this record's custom field
    values, keyed by each EntityFieldDef's ``key`` (validated as a JSON
    object, not e.g. a list, at the application layer — see
    ``crud._validate_generic_entity``; per-field/required-field validation
    against the type's EntityFieldDefs belongs to the generic form layer,
    Task 20). GIN-indexed for efficient containment queries (``@>``).

    The handful of plain columns below back specific capability
    integrations that need real relational columns elsewhere in the app
    (rack elevation, stencil rendering) instead of being read out of JSONB:
    ``rack_id``/``rack_unit`` (``rack_placement`` capability), ``photo_url``
    (``photo``), ``stencil_url``/``stencil_url_back`` (``stencil_diagram``),
    ``ip_id``/``management_ip_id`` (``ip_assignment`` — Phase 5 Task 32,
    Req 26.1/26.2). Unlike every other capability hook here, ``ip_assignment``
    is enforced at the CRUD layer (``crud._validate_generic_entity_ip_assignment``):
    a record whose Entity_Type_Def carries this capability must have BOTH
    ``ip_id`` and ``management_ip_id`` set, on every create and update.
    ``admin_username``/``bw_secret_id`` (``ansible_managed`` — Phase 5
    Task 34, Req 28.1): a default admin credential, auto-provisioned via
    ``crud._provision_credential`` on creation only. The plaintext password
    is never stored here — only the username and the Bitwarden Secrets
    Manager's own reference to it. ``semaphore_host_id`` (``ansible_managed``
    — Phase 5 Task 38, Req 30.1/30.2): the id of the Semaphore Inventory
    ``lifecycle_sync.py`` upserts for this record on every create/update, and
    removes (without touching ``bw_secret_id``/Bitwarden) on delete.

    ``ansible_facts``/``cpu_cores``/``memory_mb``/``os_distribution``/
    ``last_fact_sync_at`` (``ansible_managed`` — Phase 6 Task 38, Req 13.4):
    the Gather_Facts_Sync mechanism's targets, identical in shape to the
    same-named columns on PhysicalServer/VirtualMachine/NetworkDevice/
    Workstation/ContainerApp (Phase 4 Req 21) — a Semaphore-run playbook
    reports back via ``POST /generic-entities/{id}/facts``
    (``routers.special.ingest_generic_entity_facts``), which is gated on
    this record's Entity_Type_Def actually carrying the ansible_managed
    Capability (unlike the hardcoded device tables, which have no
    capability system and so need no such gate).
    """

    __tablename__ = "generic_entities"
    __table_args__ = (
        Index(
            "ix_generic_entities_attributes_gin",
            "attributes",
            postgresql_using="gin",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entity_type_id: Mapped[int] = mapped_column(
        ForeignKey("entity_type_defs.id"), nullable=False
    )
    domain_id: Mapped[int | None] = mapped_column(ForeignKey("domains.id"))
    attributes: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    # rack_placement capability hook — same relational shape hardcoded
    # device types (NetworkDevice, PhysicalServer, ...) use.
    rack_id: Mapped[int | None] = mapped_column(ForeignKey("racks.id"))
    rack_unit: Mapped[int | None] = mapped_column(Integer)
    # photo capability hook.
    photo_url: Mapped[str | None] = mapped_column(String(500))
    # stencil_diagram capability hook.
    stencil_url: Mapped[str | None] = mapped_column(String(500))
    stencil_url_back: Mapped[str | None] = mapped_column(String(500))
    # ip_assignment capability hook — usage IP vs. management IP, each its
    # own IpAssignment row (Phase 5 Task 32).
    ip_id: Mapped[int | None] = mapped_column(ForeignKey("ip_assignments.id"))
    management_ip_id: Mapped[int | None] = mapped_column(ForeignKey("ip_assignments.id"))
    # ansible_managed capability hook — default admin credential. Only the
    # username and the Bitwarden Secrets Manager reference are stored here;
    # the plaintext password lives only in Bitwarden (Phase 5 Task 34).
    admin_username: Mapped[str | None] = mapped_column(String(100))
    bw_secret_id: Mapped[str | None] = mapped_column(String(64))
    semaphore_host_id: Mapped[str | None] = mapped_column(String(64))
    # Phase 6 Task 38 (Req 13.4) — Gather_Facts_Sync targets. Identical
    # shape to PhysicalServer/VirtualMachine/etc's own facts columns
    # (Phase 4 Req 21); see the class docstring above.
    ansible_facts: Mapped[dict | None] = mapped_column(JSONB)
    cpu_cores: Mapped[int | None] = mapped_column(Integer)
    memory_mb: Mapped[int | None] = mapped_column(Integer)
    os_distribution: Mapped[str | None] = mapped_column(String(80))
    last_fact_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------------------
# Unattended netboot provisioning (issue #24 slice B — ADR-003 §5)
#
# Two kernel tables per ADR-002 §1 (run history is referenced by other
# records and must not be hand-editable JSONB). Shapes mirror the
# polymorphic-owner convention already accepted for ``ports``
# (``Port.owner_type``/``Port.owner_id``) and ``device_interfaces``
# (kebab-case ENTITY_REGISTRY slug + id).
#
# The MAC is NOT a kernel column anywhere — owner decision for ADR-003 open
# question (a), issue #24 slice B: it lives as a generic-entity attribute
# (an ``entity_field_defs`` text field), read from
# ``GenericEntity.attributes["mac_address"]`` at boot time (see
# ``provision.py`` for the exact lookup). ``claimed_mac`` below is the
# denormalized snapshot of that attribute taken when the operator claims the
# MAC for a device — the unique boot identity the serve container logs
# against (ADR-003 §3).
# ---------------------------------------------------------------------------
class NetbootConfig(Base):
    """ADR-003 §5 — the claim binding: MAC → provisionable device.

    ``device_type``/``device_id`` are polymorphic (kebab-case
    ENTITY_REGISTRY slug + row id), like ``Port.owner_type``/``owner_id`` —
    today the boot-time MAC lookup only reaches records that are
    ``generic_entities`` (the MAC attribute lives there), but the shape
    keeps any future provisionable table open without a schema change.
    ``claimed_mac`` is globally UNIQUE: one MAC boots one device.

    An ``enabled=False`` row keeps the claim visible in the UI but the boot
    path treats the MAC as unknown (stock netboot.xyz fallback) — an
    unclaimed/disabled MAC must never reach a hosted installer (ADR-003 §3).
    """

    __tablename__ = "netboot_configs"
    __table_args__ = (
        UniqueConstraint("claimed_mac", name="uq_netboot_configs_claimed_mac"),
        Index("ix_netboot_configs_owner", "device_type", "device_id"),
        CheckConstraint(
            "claimed_mac ~* '^[0-9a-f]{2}(:[0-9a-f]{2}){5}$'",
            name="ck_netboot_configs_claimed_mac_format",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_type: Mapped[str] = mapped_column(String(40), nullable=False)
    device_id: Mapped[int] = mapped_column(Integer, nullable=False)
    claimed_mac: Mapped[str] = mapped_column(String(17), nullable=False)
    # ADR-003 §4 — rendered from existing inventory fields; no new inventory
    # schema. ``os_profile`` selects the menu section / autoinstall profile,
    # ``menu_entry`` the human-facing entry label.
    os_profile: Mapped[str | None] = mapped_column(String(80))
    menu_entry: Mapped[str | None] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    notes: Mapped[str | None] = mapped_column(Text)


class NetbootRun(Base):
    """ADR-003 §5 — one boot/install run per claimed config.

    ``outcome`` is the fixed ADR-003 value set (claimed | installed |
    semaphore_ok | failed); ``log_excerpt`` carries a bounded tail of the
    serve container's boot log — never credentials (the app's no-secret rule,
    ADR-003 §4). ``steps`` (migration 0042) is the per-step workflow record
    the Provisioning UI renders: a JSONB list of ``{"name", "status"}``
    objects, written incrementally by the run writer
    (POST/PATCH on ``/provision/.../runs``) as the Ansible role reports
    progress; ``outcome`` stays the run-level summary.
    """

    __tablename__ = "netboot_runs"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('claimed', 'installed', 'semaphore_ok', 'failed')",
            name="ck_netboot_runs_outcome",
        ),
        Index("ix_netboot_runs_config_id", "config_id"),
        Index("ix_netboot_runs_started_at", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    config_id: Mapped[int] = mapped_column(
        ForeignKey("netboot_configs.id"), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(12), nullable=False)
    # Issue #24 slice B2 — per-step status list ([{"name": ..., "status": ...},
    # ...]), JSONB so the writer appends steps without a schema change.
    steps: Mapped[list | None] = mapped_column(JSONB)
    log_excerpt: Mapped[str | None] = mapped_column(Text)
