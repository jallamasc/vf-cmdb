"""ADR-002 kernel/generic boundary (migration 0038) — acceptance tests.

Covers the deliverables of GitHub issue #23 / docs/adr/ADR-002-metadata-driven-core.md
§3-§4: the new kernel resources served through generic CRUD + ENTITY_REGISTRY,
the ``entity_field_defs`` constraint columns, the ``unique_claims`` semantics
(collision -> 409 naming the next free sequence, retired values stay blocked),
and the naming-rule dry-run endpoint rendering without persisting.
"""
import httpx
import pytest
from sqlalchemy import func, select

from app import crud, models
from app.main import app
from app.registry import ENTITY_REGISTRY


async def _make_entity_type(session, slug: str, **field_kwargs) -> models.EntityTypeDef:
    """An Entity_Type_Def plus one EntityFieldDef with the given constraints."""
    entity_type = models.EntityTypeDef(
        slug=slug,
        label=slug.replace("-", " ").title(),
        description="",
        capabilities=[],
    )
    session.add(entity_type)
    await session.flush()
    return entity_type


async def _add_field(session, entity_type, key: str, **kwargs) -> models.EntityFieldDef:
    field_type = await crud.create_item(
        session,
        models.FieldTypeDef,
        {"slug": f"{key}-type", "label": f"{key} type", "storage_kind": "text"},
    )
    field_def = models.EntityFieldDef(
        entity_type_id=entity_type.id, key=key, label=key.replace("_", " ").title(),
        field_type_id=field_type.id, sort_order=1, **kwargs,
    )
    session.add(field_def)
    await session.flush()
    return field_def


@pytest.mark.parametrize(
    "slug", ["domains", "naming-rules", "label-templates", "unique-claims", "ports"]
)
def test_new_kernel_resources_are_registered(slug):
    """Every new 0038 resource is served by the generic CRUD layer."""
    assert slug in ENTITY_REGISTRY


@pytest.mark.asyncio
async def test_domain_crud(session):
    domain = await crud.create_item(
        session,
        models.Domain,
        {"code": "HQ", "kind": "onprem", "label": "Headquarters", "region": "co-cun"},
    )
    assert domain.id is not None
    fetched = await crud.get_item(session, models.Domain, domain.id)
    assert fetched is not None and fetched.label == "Headquarters"

    updated = await crud.update_item(session, models.Domain, domain.id, {"label": "HQ Site"})
    assert updated.label == "HQ Site"


@pytest.mark.asyncio
async def test_naming_rule_crud(session):
    rule = await crud.create_item(
        session,
        models.NamingRule,
        {
            "entity_type": "generic-entities",
            "rule_kind": "short_name",
            "template": "{class}-{brand}-{sequence}",
            "separator": "-",
            "max_length": 9,
            "enabled": True,
        },
    )
    assert rule.id is not None
    assert rule.template == "{class}-{brand}-{sequence}"


@pytest.mark.asyncio
async def test_label_template_and_port_crud(session):
    template = await crud.create_item(
        session,
        models.LabelTemplate,
        {"media_code": "tze-18", "object_kind": "device", "name": "TZe 18mm device", "lines": ["{name}"]},
    )
    assert template.id is not None

    port = await crud.create_item(
        session,
        models.Port,
        {"owner_type": "physical-servers", "owner_id": 1, "port_name": "eth0", "port_kind": "rj45"},
    )
    assert port.id is not None
    assert port.port_name == "eth0"


@pytest.mark.asyncio
async def test_naming_rule_dry_run_renders_without_persisting(session):
    rule = await crud.create_item(
        session,
        models.NamingRule,
        {
            "entity_type": "generic-entities",
            "rule_kind": "label",
            "template": "{site}-{rack}-{sequence}",
            "separator": "-",
            "enabled": True,
        },
    )
    before = (await session.execute(select(func.count(models.NamingRule.id)))).scalar_one()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(f"/api/v1/naming-rules/{rule.id}/dry-run")

    assert resp.status_code == 200
    body = resp.json()
    assert body["template"] == "{site}-{rack}-{sequence}"
    assert body["rendered_example"] == "vfhm-A01-1"

    after = (await session.execute(select(func.count(models.NamingRule.id)))).scalar_one()
    assert after == before  # dry-run never persists


@pytest.mark.asyncio
async def test_required_max_len_and_enum_are_enforced(session):
    entity_type = await _make_entity_type(session, "test-constraints")
    await _add_field(session, entity_type, "serial", required=True, max_len=5)
    await _add_field(session, entity_type, "state", enum_values=["staged", "active"])

    with pytest.raises(Exception) as missing:
        await crud.create_item(
            session, models.GenericEntity, {"entity_type_id": entity_type.id, "attributes": {}}
        )
    assert "422" in str(missing.value)

    with pytest.raises(Exception) as too_long:
        await crud.create_item(
            session,
            models.GenericEntity,
            {"entity_type_id": entity_type.id, "attributes": {"serial": "123456"}},
        )
    assert "maximum length" in str(too_long.value)

    with pytest.raises(Exception) as bad_enum:
        await crud.create_item(
            session,
            models.GenericEntity,
            {"entity_type_id": entity_type.id, "attributes": {"serial": "12345", "state": "nope"}},
        )
    assert "must be one of" in str(bad_enum.value)


@pytest.mark.asyncio
async def test_default_value_is_applied(session):
    entity_type = await _make_entity_type(session, "test-default")
    await _add_field(session, entity_type, "status", default_value="active")

    created = await crud.create_item(
        session, models.GenericEntity, {"entity_type_id": entity_type.id, "attributes": {}}
    )
    assert created.attributes["status"] == "active"


@pytest.mark.asyncio
async def test_immutable_field_rejects_update(session):
    entity_type = await _make_entity_type(session, "test-immutable")
    await _add_field(session, entity_type, "asset_tag", required=True, immutable=True)

    entity = await crud.create_item(
        session,
        models.GenericEntity,
        {"entity_type_id": entity_type.id, "attributes": {"asset_tag": "TAG001"}},
    )

    with pytest.raises(Exception) as err:
        await crud.update_item(
            session,
            models.GenericEntity,
            entity.id,
            {"attributes": {"asset_tag": "TAG002"}},
        )
    assert "422" in str(err.value) and "immutable" in str(err.value)


@pytest.mark.asyncio
async def test_unique_scope_collision_names_next_free_sequence(session):
    entity_type = await _make_entity_type(session, "test-unique")
    await _add_field(session, entity_type, "serial_number", required=True, unique_scope="global")

    first = await crud.create_item(
        session,
        models.GenericEntity,
        {"entity_type_id": entity_type.id, "attributes": {"serial_number": "SN123"}},
    )
    claim = (
        await session.execute(
            select(models.UniqueClaim).where(
                models.UniqueClaim.entity_type == entity_type.slug,
                models.UniqueClaim.field_key == "serial_number",
                models.UniqueClaim.value == "SN123",
            )
        )
    ).scalar_one_or_none()
    assert claim is not None
    assert claim.status == "active"
    assert claim.entity_id == first.id

    with pytest.raises(Exception) as collision:
        await crud.create_item(
            session,
            models.GenericEntity,
            {"entity_type_id": entity_type.id, "attributes": {"serial_number": "SN123"}},
        )
    detail = str(collision.value)
    assert "409" in detail and "Next free sequence: 'SN1232'" in detail


@pytest.mark.asyncio
async def test_retired_claim_stays_blocked(session):
    entity_type = await _make_entity_type(session, "test-retired")
    await _add_field(session, entity_type, "serial_number", required=True, unique_scope="global")

    await crud.create_item(
        session,
        models.GenericEntity,
        {"entity_type_id": entity_type.id, "attributes": {"serial_number": "OLD1"}},
    )
    claim = (
        await session.execute(
            select(models.UniqueClaim).where(models.UniqueClaim.value == "OLD1")
        )
    ).scalar_one()
    claim.status = "retired"
    await session.flush()

    with pytest.raises(Exception) as blocked:
        await crud.create_item(
            session,
            models.GenericEntity,
            {"entity_type_id": entity_type.id, "attributes": {"serial_number": "OLD1"}},
        )
    assert "409" in str(blocked.value)
