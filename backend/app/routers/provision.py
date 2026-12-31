"""Provision endpoints — unauthenticated boot + claim/run APIs.

Issue #24 slices B/B2 (ADR-003 §4/§5). The Provisioning UI (slice D) calls
the configs/claim/runs endpoints; the Ansible provisioning role (slice C)
drives the run writer. NO AUTHENTICATION anywhere on this router — hard
project rule, inherited from the app's trust model (``docs/OPERATIONS.md``
§7): boot services are unauthenticated on the private home LAN by design
(ADR-003 §4). No credentials are stored, resolved or logged by anything on
this path.

Endpoints
---------

``GET /api/v1/provision/boot?mac=AA-BB-CC-DD-EE-FF``
    The rendered iPXE chain script as ``text/plain`` — iPXE requires plain
    text, never a JSON error envelope, so this endpoint is deliberately
    exception-free for boot-shaped input: an unparseable/absent MAC resolves
    to an unknown host and gets the stock fallback script, not a 422.

``GET /api/v1/provision/configs``
    All ``netboot_configs`` rows as
    ``NetbootConfig[]``: ``{id, device_type, device_id, device_label
    (resolved server-side, null when unresolvable — the UI then shows
    ``<type> #<id>``), claimed_mac, os_profile, menu_entry, enabled,
    claimed_at, notes}``.

``POST /api/v1/provision/claim``
    Body ``{device_type, device_id, claimed_mac, os_profile?}``. The MAC is
    normalized and validated server-side (a malformed MAC is a 422 with the
    reason — the UI's client-side check is only a convenience). Answers
    ``409`` with a helpful message when the MAC is already claimed (the
    UNIQUE constraint surfaced, never a 500), ``404`` when the device row
    does not exist, ``422`` on an unknown ``device_type``. Returns the new
    ``NetbootConfig`` (same shape as the list above).

``GET /api/v1/provision/configs/{config_id}/runs``
    That config's runs as ``NetbootRun[]``:
    ``{id, config_id, started_at, finished_at (null while in flight),
    outcome (claimed | installed | semaphore_ok | failed — ADR-003 §5),
    steps ([{name, status}]), log_excerpt}``. 404 for an unknown config.

``POST /api/v1/provision/configs/{config_id}/runs`` — open a run (slice C)
    Body (all optional): ``{steps?: [{name, status}], log_excerpt?: str}``.
    A step's ``status`` is one of ``pending | running | done | failed``.
    Opens a run with ``outcome="claimed"``, ``finished_at=null`` and returns
    it as a ``NetbootRun``; the caller then PATCHes progress. 404 for an
    unknown config, 422 for malformed steps.

``PATCH /api/v1/provision/runs/{run_id}`` — update a run (slice C)
    Body (all optional): ``{steps?: [{name, status}], outcome?: str,
    finished_at?: ISO-8601 datetime | null, log_excerpt?: str}``. Invalid
    ``outcome`` / step payloads are 422 with the reason; a non-null
    ``finished_at`` ends the run. Returns the updated ``NetbootRun``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .. import models, provision
from ..config import settings
from ..database import get_session

router = APIRouter(tags=["provision"])


def _boot_base(request: Request) -> str:
    """The URL base boot scripts chain back to.

    ``settings.netboot_base_url`` wins when set (the deployment knows its own
    name); otherwise the live request's own scheme://host — which is whatever
    the firmware actually dialed, port included only if the operator reached
    us on one. Nothing here appends a port: firmware that rejects a port in
    the boot URL is the serve container's proxyDHCP fallback problem (owner
    decision on ADR-003 open question (b), issue #24 slice B).
    """
    configured = provision.boot_base_for(settings.netboot_base_url)
    if configured:
        return configured
    return provision.boot_base_for(f"{request.url.scheme}://{request.url.netloc}")


# ---------------------------------------------------------------------------
# Serialization — the exact shapes the Provisioning UI's api.ts declares
# ---------------------------------------------------------------------------


async def serialize_config(
    session: AsyncSession, config: models.NetbootConfig
) -> dict[str, Any]:
    """One ``NetbootConfig`` row in the UI's shape, ``device_label`` resolved
    from the owning device (null when unresolvable — the UI falls back to
    ``<type> #<id>``)."""
    label = await provision.resolve_device_label(
        session, config.device_type, config.device_id
    )
    return {
        "id": config.id,
        "device_type": config.device_type,
        "device_id": config.device_id,
        "device_label": label,
        "claimed_mac": config.claimed_mac,
        "os_profile": config.os_profile,
        "menu_entry": config.menu_entry,
        "enabled": bool(config.enabled),
        "claimed_at": config.claimed_at,
        "notes": config.notes,
    }


def serialize_run(run: models.NetbootRun) -> dict[str, Any]:
    """One ``NetbootRun`` row in the UI's shape. ``steps`` is always a list
    (empty when none recorded yet); ``finished_at`` stays null while the run
    is in flight."""
    return {
        "id": run.id,
        "config_id": run.config_id,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "outcome": run.outcome,
        "steps": list(run.steps or []),
        "log_excerpt": run.log_excerpt,
    }


@router.get("/provision/configs")
async def list_configs(
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """All claims — the Provisioning page's table."""
    configs = (
        await session.execute(
            select(models.NetbootConfig).order_by(models.NetbootConfig.id)
        )
    ).scalars().all()
    return [await serialize_config(session, c) for c in configs]


@router.post("/provision/claim")
async def claim(
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Bind a MAC to a device — the Provisioning page's claim form.

    The server is the authority on MAC shape (the UI's client-side check is
    a convenience): ``normalize_mac`` must succeed or the claim is a 422. A
    duplicate is a 409 naming the config that already owns the MAC.
    """
    device_type = payload.get("device_type")
    device_id = payload.get("device_id")
    os_profile = payload.get("os_profile")

    if device_type not in provision.PROVISIONABLE_DEVICE_TYPES:
        raise HTTPException(
            422,
            detail=(
                f"device_type must be one of "
                f"{', '.join(provision.PROVISIONABLE_DEVICE_TYPES)} "
                f"(got {device_type!r})"
            ),
        )
    if not isinstance(device_id, int):
        raise HTTPException(
            422, detail=f"device_id must be an integer (got {device_id!r})"
        )
    mac = provision.normalize_mac(payload.get("claimed_mac"))
    if mac is None:
        raise HTTPException(
            422,
            detail=(
                f"claimed_mac is not a recognisable MAC address "
                f"(got {payload.get('claimed_mac')!r}); expected something like "
                f"AA:BB:CC:DD:EE:FF"
            ),
        )
    if os_profile is not None and not isinstance(os_profile, str):
        raise HTTPException(422, detail="os_profile must be a string or null")

    owner = (await session.execute(
        select(provision.PROVISIONABLE_DEVICE_TYPES[device_type]).where(
            provision.PROVISIONABLE_DEVICE_TYPES[device_type].id == device_id
        )
    )).scalars().first()
    if owner is None:
        raise HTTPException(
            404, detail=f"{device_type} #{device_id} does not exist"
        )

    # Readable duplicate answer first (the UNIQUE constraint is the backstop,
    # caught below for the race).
    existing = (await session.execute(
        select(models.NetbootConfig).where(models.NetbootConfig.claimed_mac == mac)
    )).scalars().first()
    if existing is not None:
        raise HTTPException(
            409,
            detail=(
                f"MAC {mac} is already claimed by {existing.device_type} "
                f"#{existing.device_id} (config #{existing.id}); one MAC boots "
                f"one device — disable or delete that claim first"
            ),
        )

    config = models.NetbootConfig(
        device_type=device_type,
        device_id=device_id,
        claimed_mac=mac,
        os_profile=os_profile,
        enabled=True,
    )
    session.add(config)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            409,
            detail=f"MAC {mac} is already claimed — one MAC boots one device",
        ) from None
    await session.refresh(config)
    return await serialize_config(session, config)


@router.get("/provision/configs/{config_id}/runs")
async def list_runs(
    config_id: int,
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, Any]]:
    """One config's run history — the Provisioning page's run table."""
    config = (await session.execute(
        select(models.NetbootConfig).where(models.NetbootConfig.id == config_id)
    )).scalars().first()
    if config is None:
        raise HTTPException(
            404, detail=f"netboot config #{config_id} does not exist"
        )
    runs = (
        await session.execute(
            select(models.NetbootRun)
            .where(models.NetbootRun.config_id == config_id)
            .order_by(models.NetbootRun.id.desc())
        )
    ).scalars().all()
    return [serialize_run(r) for r in runs]


@router.post("/provision/configs/{config_id}/runs")
async def open_run(
    config_id: int,
    payload: dict[str, Any] | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Open a run for a config — the run writer's first half (slice C calls
    this at the start of an install; see the module docstring for the
    payload). Body is optional."""
    config = (await session.execute(
        select(models.NetbootConfig).where(models.NetbootConfig.id == config_id)
    )).scalars().first()
    if config is None:
        raise HTTPException(
            404, detail=f"netboot config #{config_id} does not exist"
        )
    body = payload or {}
    try:
        steps = provision.validate_run_steps(body.get("steps"))
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    log_excerpt = body.get("log_excerpt")
    if log_excerpt is not None and not isinstance(log_excerpt, str):
        raise HTTPException(422, detail="log_excerpt must be a string")
    run = models.NetbootRun(
        config_id=config_id,
        outcome="claimed",  # the opening state; PATCH moves it forward
        steps=steps or [],
        log_excerpt=log_excerpt,
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)
    return serialize_run(run)


@router.patch("/provision/runs/{run_id}")
async def update_run(
    run_id: int,
    payload: dict[str, Any],
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Report progress on a run — the run writer's second half (slice C
    PATCHes step statuses as the Ansible role advances and sets
    ``finished_at`` when done; see the module docstring for the payload)."""
    run = (await session.execute(
        select(models.NetbootRun).where(models.NetbootRun.id == run_id)
    )).scalars().first()
    if run is None:
        raise HTTPException(404, detail=f"netboot run #{run_id} does not exist")

    try:
        steps = provision.validate_run_steps(payload.get("steps"))
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from None

    outcome = payload.get("outcome")
    if outcome is not None:
        if outcome not in provision.RUN_OUTCOMES:
            raise HTTPException(
                422,
                detail=(
                    f"outcome must be one of "
                    f"{', '.join(provision.RUN_OUTCOMES)} (got {outcome!r})"
                ),
            )
        run.outcome = outcome

    if "finished_at" in payload:
        raw = payload["finished_at"]
        if raw is None:
            run.finished_at = None
        elif isinstance(raw, str):
            try:
                run.finished_at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(
                    422, detail=f"finished_at is not a valid ISO-8601 datetime: {raw!r}"
                ) from None
        else:
            raise HTTPException(422, detail="finished_at must be an ISO-8601 string or null")

    if steps is not None:
        run.steps = steps
    if "log_excerpt" in payload:
        value = payload["log_excerpt"]
        if value is not None and not isinstance(value, str):
            raise HTTPException(422, detail="log_excerpt must be a string or null")
        run.log_excerpt = value

    await session.commit()
    await session.refresh(run)
    return serialize_run(run)


@router.get("/provision/boot")
async def boot(
    request: Request,
    mac: str = "",
    session: AsyncSession = Depends(get_session),
) -> Response:
    """The iPXE boot chain for the booting host identified by ``mac``.

    Resolution and rendering live in ``app.provision`` (pure logic); this
    handler is HTTP plumbing only. Always 200 ``text/plain``.
    """
    host = await provision.resolve_booting_host(session, mac)
    script = provision.render_boot_script(host, base_url=_boot_base(request))
    # no-store: a claim flip (known↔unknown) must reach the next boot
    # immediately — no intermediary may cache a boot decision.
    return Response(
        content=script,
        media_type="text/plain",
        headers={"Cache-Control": "no-store"},
    )
