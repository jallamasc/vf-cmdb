"""FastAPI application entrypoint for the Virtualfactor IT CMDB."""

from __future__ import annotations

import json
import re

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.datastructures import Headers
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import settings
from .crud import humanize_field
from .registry import ENTITY_REGISTRY, LOOKUP_SLUGS, REFERENCE_SLUGS
from .routers import alerts, ansible, generic, imports, special, topology
from .version import get_version_info

app = FastAPI(title=settings.app_name, version=get_version_info().version)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    # Phase 5 Task 5 (Req 4) — this API has no cookie/session auth anywhere
    # (confirmed: no set_cookie, no SessionMiddleware, no Authorization
    # header usage), so there is no real credentialed cross-origin flow.
    # `allow_credentials=True` together with a wildcard `allow_origins=["*"]`
    # is an invalid CORS combination per the Fetch spec — Starlette's
    # CORSMiddleware only avoids emitting the literal `*` when the *request*
    # carries a Cookie header, so a credentialed request with no cookie still
    # got back `Access-Control-Allow-Origin: *` PLUS
    # `Access-Control-Allow-Credentials: true` together, which a strict
    # browser is entitled to reject. Since nothing here needs credentialed
    # cross-origin requests, turning this off removes the invalid
    # combination outright rather than trying to pin origins.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        return response

app.add_middleware(SecurityHeadersMiddleware)

# Issue #40 — RequestBodySizeLimitMiddleware is added (outermost) right after
# its class definition below.


class RequestBodySizeLimitMiddleware:
    """Reject request bodies larger than ``settings.max_request_body_bytes``.

    Issue #40 — pure ASGI middleware (no BaseHTTPMiddleware): it must be able
    to abort *before* the body is ever read into memory, which a dispatch-style
    middleware cannot do safely (consuming the stream there would starve the
    downstream handler).

    - Bodies announcing a Content-Length over the cap get an immediate 413 —
      nothing is read at all.
    - Bodies without Content-Length (chunked transfer) are buffered and
      counted as they arrive; as soon as the cap is exceeded the request is
      aborted with 413 and the buffered body is never handed to the app.
    - GET/HEAD/OPTIONS have no body and pass straight through, so CORS
      preflights and ordinary reads are untouched. Nothing is exempt: any
      request type with an oversized body is rejected.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @property
    def max_bytes(self) -> int:
        # Read per-request (not cached in __init__): the stack is built once at
        # startup, but settings can change (env reload in tests, operators
        # tuning MAX_REQUEST_BODY_BYTES without restarts).
        return settings.max_request_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        content_length = headers.get("content-length")

        if content_length is not None:
            try:
                if int(content_length) > self.max_bytes:
                    await self._reject(send, content_length)
                    return
            except ValueError:
                pass  # malformed header — let the app/framework deal with it
            await self.app(scope, receive, send)
            return

        # No Content-Length: only buffer-stream requests that can actually
        # carry a body. Empty-bodied methods skip the buffering entirely.
        if scope["method"] in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        buffered = b""
        too_large = False
        while True:
            message = await receive()
            if message["type"] == "http.request":
                buffered += message.get("body", b"")
                if len(buffered) > self.max_bytes:
                    too_large = True
                    break
                if not message.get("more_body"):
                    break
            elif message["type"] == "http.disconnect":
                return

        if too_large:
            await self._reject(send)
            # Drain whatever is left so the client isn't left mid-upload on a
            # reset connection, then stop. The buffered bytes are discarded.
            while True:
                message = await receive()
                if message["type"] != "http.request" or not message.get("more_body"):
                    break
            return

        # Replay the fully-read body downstream; it already fits under the cap.
        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _reject(self, send: Send, content_length: str | None = None) -> None:
        body = json.dumps(
            {
                "detail": (
                    f"Request body too large — the limit is {self.max_bytes} bytes "
                    "(MAX_REQUEST_BODY_BYTES)."
                )
            }
        ).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        if content_length is not None:
            # Explicitly close the connection: the client is mid-upload of a
            # body we are refusing to read.
            headers.append((b"connection", b"close"))
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": headers,
            }
        )
        await send({"type": "http.response.body", "body": body})


# Issue #40 — outermost (added last = runs first): oversized bodies are
# rejected before CORS or any route ever reads them. Preflights and empty-
# bodied methods pass straight through, so CORS behaviour is unchanged.
app.add_middleware(RequestBodySizeLimitMiddleware)



def _friendly_integrity_error(message: str) -> tuple[int, str]:
    """Translate a raw Postgres constraint error into an operator-friendly one.

    Returns ``(status_code, detail)``. Anything unrecognised keeps the original
    (trimmed) message so nothing is silently swallowed.
    """
    # null value in column "site_id" of relation "vlans" violates not-null...
    not_null = re.search(
        r'null value in column "([^"]+)".*?violates not-null constraint',
        message,
        re.S,
    )
    if not_null:
        field = humanize_field(not_null.group(1))
        return 422, (f"'{field}' is required — pick a value for it before saving this row.")

    # Key (vlan_id)=(10) already exists.
    dup = re.search(r"Key \(([^)]+)\)=\(([^)]*)\) already exists", message)
    if dup:
        fields = " + ".join(f"'{humanize_field(f.strip())}'" for f in dup.group(1).split(","))
        return 409, (f"{fields} value '{dup.group(2)}' is already in use — it must be unique.")
    if "duplicate key value violates unique constraint" in message:
        return 409, "That value is already in use — it must be unique."

    # insert or update on table "vlans" violates foreign key constraint ...
    # DETAIL:  Key (site_id)=(99) is not present in table "sites".
    if "violates foreign key constraint" in message:
        columns: str | None = None
        detail = re.search(r"Key \(([^)]+)\)=\([^)]*\) is not present", message)
        if detail:
            columns = detail.group(1)
        else:
            # Fall back to the constraint name: "vlans_site_id_fkey" -> site_id.
            named = re.search(r'foreign key constraint "(\w+)_fkey"', message)
            if named:
                columns = named.group(1)
                table = re.search(r'on table "(\w+)"', message)
                if table and columns.startswith(f"{table.group(1)}_"):
                    columns = columns[len(table.group(1)) + 1 :]
        if columns:
            fields = " + ".join(f"'{humanize_field(f.strip())}'" for f in columns.split(","))
            return 409, (
                f"{fields} points at a record that no longer exists — pick an existing value."
            )
        return 409, ("A referenced record no longer exists — refresh and pick an existing value.")

    check = re.search(r'violates check constraint "([^"]+)"', message)
    if check:
        name = check.group(1)
        # The abbreviation/code charset rule is the one operators hit most, so
        # spell out what it expects; other rules only get their name.
        if re.search(r"abbrev|code|charset|slug", name, re.I):
            return 422, (
                f"Value rejected by rule '{name}' — codes may only contain "
                "letters, digits and single hyphens."
            )
        return 422, (f"Value rejected by database rule '{name}' — check the values on this row.")

    return 409, f"Database rejected the change: {message.strip()[:300]}"


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_: Request, exc: IntegrityError) -> JSONResponse:
    """Return a readable ``detail`` for constraint violations (BUG-C).

    The React grid shows ``detail`` directly, so a raw psycopg traceback string
    here becomes an unusable error message in the UI.
    """
    raw = str(getattr(exc, "orig", None) or exc)
    status_code, detail = _friendly_integrity_error(raw)
    return JSONResponse(status_code=status_code, content={"detail": detail})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get(f"{settings.api_prefix}/meta/entities")
async def list_entities() -> dict:
    """Expose the resource catalogue so the frontend can discover endpoints."""
    return {
        "entities": sorted(ENTITY_REGISTRY.keys()),
        "lookups": LOOKUP_SLUGS,
        "reference_tables": REFERENCE_SLUGS,
    }


# Router registration order matters: FastAPI matches routes first-come-first-
# served, so every concrete path (including the "/meta/entities" route defined
# above) MUST be registered BEFORE the generic "/{resource}/{item_id}" catch-all
# router — otherwise "GET /meta/entities" is captured by "/{resource}/{item_id}"
# and fails with 422 (trying to parse "entities" as an int item_id).
app.include_router(special.router, prefix=settings.api_prefix)
app.include_router(imports.router, prefix=settings.api_prefix)
app.include_router(topology.router, prefix=settings.api_prefix)
app.include_router(alerts.router, prefix=settings.api_prefix)
app.include_router(ansible.router, prefix=settings.api_prefix)
app.include_router(generic.router, prefix=settings.api_prefix)
