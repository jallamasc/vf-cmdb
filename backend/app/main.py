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
from .routers import (
    alerts,
    ansible,
    exports,
    generic,
    imports,
    provision,
    special,
    topology,
)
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

# Issue #40 — single source of truth for the security-header set so that BOTH
# response paths carry it: SecurityHeadersMiddleware (normal routes) and
# RequestBodySizeLimitMiddleware._reject (which answers straight to the ASGI
# server and therefore never passes through SecurityHeadersMiddleware).
SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("X-XSS-Protection", "1; mode=block"),
)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS:
            response.headers[name] = value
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
    - Bodies using Transfer-Encoding (chunked transfer) are always buffered
      and counted as they arrive, regardless of any Content-Length: uvicorn's
      h11 lets Transfer-Encoding win over Content-Length, so an announced
      length is not trustworthy and the only safe path is counting the real
      bytes. As soon as the cap is exceeded the request is aborted with 413
      and the buffered body is never handed to the app.
    - A request carrying BOTH Transfer-Encoding and Content-Length is refused
      with 400 outright: that combination is a classic request-smuggling
      signal (RFC 7230 §3.3.3 tells proxies to reject it) because downstream
      stacks disagree on which header defines the body.
    - GET/HEAD/OPTIONS without Transfer-Encoding have no body and pass
      straight through, so CORS preflights and ordinary reads are untouched.
      Nothing is exempt: any request type with an oversized body is rejected.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    @property
    def max_bytes(self) -> int:
        # Read per-request (not cached in __init__): MAX_REQUEST_BODY_BYTES is
        # read from the environment once at startup, but reading it live (not
        # binding it in __init__) keeps tests that monkeypatch settings honest
        # and costs nothing.
        return settings.max_request_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        content_length = headers.get("content-length")
        transfer_encoding = headers.get("transfer-encoding")

        if transfer_encoding is not None:
            # Transfer-Encoding present: the announced Content-Length (if any)
            # is a lie — uvicorn's h11 lets T-E win over C-L — so the fast
            # path must NEVER be taken on the strength of Content-Length.
            # Fall through to the buffered path below, for every method.
            if content_length is not None:
                # Explicit T-E + C-L together: a request-smuggling signal
                # (RFC 7230 §3.3.3 — a proxy MUST treat it as an error, since
                # implementations disagree on which header wins). Refuse
                # without reading the body at all.
                await self._reject(send, scope, status=400, smuggling=True)
                return
        elif content_length is not None:
            try:
                if int(content_length) > self.max_bytes:
                    await self._reject(send, scope, content_length)
                    return
            except ValueError:
                pass  # malformed header — let the app/framework deal with it
            await self.app(scope, receive, send)
            return
        elif scope["method"] in ("GET", "HEAD", "OPTIONS"):
            # No Transfer-Encoding and no Content-Length: empty-bodied methods
            # cannot carry a body, skip the buffering entirely. (A chunked
            # GET — T-E present — does NOT hit this branch; it is buffered.)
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
            await self._reject(send, scope)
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

    async def _reject(
        self,
        send: Send,
        scope: Scope,
        content_length: str | None = None,
        status: int = 413,
        smuggling: bool = False,
    ) -> None:
        if smuggling:
            detail = (
                "Request carries both Transfer-Encoding and Content-Length — "
                "rejected as a request-smuggling signal."
            )
        else:
            detail = (
                f"Request body too large — the limit is {self.max_bytes} bytes "
                "(MAX_REQUEST_BODY_BYTES)."
            )
        body = json.dumps({"detail": detail}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ]
        # This response goes straight to the ASGI server and never passes
        # through SecurityHeadersMiddleware, so the security-header set is
        # attached here (same source of truth: SECURITY_HEADERS above).
        for name, value in SECURITY_HEADERS:
            headers.append((name.encode("ascii"), value.encode("ascii")))
        # CORS: because this middleware is outermost, a cross-origin upload
        # rejected here would otherwise get a response with no
        # Access-Control-Allow-Origin, and the browser would report the CORS
        # failure instead of our 413/400 to the frontend's fetch handler. Echo
        # the same allow-origin CORSMiddleware would have emitted (this
        # mirrors — does not change — the configured CORS policy; no
        # credentials flag, matching allow_credentials=False above).
        request_headers = Headers(scope=scope)
        origin = request_headers.get("origin")
        if origin is not None:
            allowed = settings.cors_origin_list
            if "*" in allowed:
                allow: str | None = "*"
            elif origin in allowed:
                allow = origin
            else:
                allow = None
            if allow is not None:
                headers.append((b"access-control-allow-origin", allow.encode("ascii")))
                # Match CORSMiddleware: Vary: Origin so caches don't serve one
                # origin's error to another.
                headers.append((b"vary", b"Origin"))
        if content_length is not None:
            # Explicitly close the connection: the client is mid-upload of a
            # body we are refusing to read.
            headers.append((b"connection", b"close"))
        await send(
            {
                "type": "http.response.start",
                "status": status,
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
# Issue #29 — inventory export. MUST stay before the generic catch-all (same
# first-come-first-served rule as "/meta/entities" above).
app.include_router(exports.router, prefix=settings.api_prefix)
# Issue #24 slice B — the unauthenticated boot-script endpoint
# (/provision/boot, text/plain). MUST stay before the generic catch-all:
# "/{resource}/{item_id}" would otherwise swallow "provision" as a resource
# slug and try to parse "boot" as an int item_id (same first-come-first-
# served trap as "/meta/entities" above).
app.include_router(provision.router, prefix=settings.api_prefix)
app.include_router(generic.router, prefix=settings.api_prefix)
