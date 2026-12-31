"""Provision endpoints — the unauthenticated boot script API.

Issue #24 slice B (ADR-003 §4/§5). One endpoint:

    GET /api/v1/provision/boot?mac=AA-BB-CC-DD-EE-FF

Returns the rendered iPXE chain script as ``text/plain`` — iPXE requires
plain text, never a JSON error envelope, so this endpoint is deliberately
exception-free for boot-shaped input: an unparseable/absent MAC resolves to
an unknown host and gets the stock fallback script, not a 422.

NO AUTHENTICATION — hard project rule, inherited from the app's trust model
(``docs/OPERATIONS.md`` §7): boot services are unauthenticated on the private
home LAN by design (ADR-003 §4). No credentials are stored, resolved or
logged by anything on this path.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from .. import provision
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
