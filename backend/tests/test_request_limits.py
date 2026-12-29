"""Issue #40 hardening follow-ups.

Covers the new ``RequestBodySizeLimitMiddleware`` (413 over the body cap,
untouched under it) and the CORS-preflight × SecurityHeadersMiddleware
interaction: an OPTIONS preflight must come back with BOTH the
``access-control-allow-*`` headers from CORSMiddleware and the security
headers, proving SecurityHeadersMiddleware (registered after CORSMiddleware)
does not break preflight handling.

Tests hit the real ASGI app via httpx's ASGITransport (same pattern as
``test_cors_headers.py``) — no database is needed because the middleware
rejects before any route runs.
"""
from __future__ import annotations

import pytest
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from fastapi import Request
from app.config import settings
from app.main import app


@pytest.fixture
def body_echo_route(monkeypatch):
    """A throwaway POST route that echoes the body length.

    Needed because every real POST endpoint wants the database; the middleware
    must be exercised against the real app, so we register a tiny route BEFORE
    the generic ``/{resource}/{item_id}`` catch-all (insert at index 0) and
    remove it again after the test.
    """
    async def _echo(request: Request):  # pragma: no cover - trivial handler
        _echo.calls += 1
        body = await request.body()
        return JSONResponse({"bytes": len(body)})

    _echo.calls = 0

    route = APIRoute("/_test_body_echo", _echo, methods=["POST"])
    app.routes.insert(0, route)
    yield route
    app.routes.remove(route)


async def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_body_over_limit_gets_413(body_echo_route, monkeypatch):
    monkeypatch.setattr(settings, "max_request_body_bytes", 64)
    async with await _client() as client:
        resp = await client.post("/_test_body_echo", content=b"x" * 100)
    assert resp.status_code == 413
    detail = resp.json()["detail"]
    assert "too large" in detail.lower()
    assert "MAX_REQUEST_BODY_BYTES" in detail


async def test_body_under_limit_is_untouched(body_echo_route, monkeypatch):
    monkeypatch.setattr(settings, "max_request_body_bytes", 1024)
    async with await _client() as client:
        resp = await client.post("/_test_body_echo", content=b"x" * 100)
    assert resp.status_code == 200
    assert resp.json() == {"bytes": 100}


async def test_chunked_body_over_limit_gets_413(body_echo_route, monkeypatch):
    """No Content-Length (chunked transfer-encoding) — buffered and aborted."""
    monkeypatch.setattr(settings, "max_request_body_bytes", 64)

    async def stream():
        yield b"x" * 60
        yield b"x" * 60

    async with await _client() as client:
        resp = await client.post(
            "/_test_body_echo",
            content=stream(),
            headers={"Transfer-Encoding": "chunked"},
        )
    assert resp.status_code == 413
    assert body_echo_route.endpoint.calls == 0


async def test_chunked_with_lying_content_length_is_refused(body_echo_route, monkeypatch):
    """HIGH bypass (issue #40 review): Transfer-Encoding chunked + a small
    LYING Content-Length.

    uvicorn's h11 lets Transfer-Encoding win over Content-Length, so the
    announced C-L ("8") does NOT bound the real body ("x" * 120). Before the
    fix the middleware trusted the C-L, took the fast path, and the app read
    the unbounded chunked body. Now the T-E + C-L combination is refused
    outright (400, request-smuggling signal per RFC 7230 §3.3.3) and the app
    handler never runs.
    """
    monkeypatch.setattr(settings, "max_request_body_bytes", 64)

    async def stream():
        yield b"x" * 120

    async with await _client() as client:
        resp = await client.post(
            "/_test_body_echo",
            content=stream(),
            headers={"Transfer-Encoding": "chunked", "Content-Length": "8"},
        )
    assert resp.status_code == 400
    assert "smuggling" in resp.json()["detail"].lower()
    # The app handler must never have run: the request was rejected upstream.
    assert body_echo_route.endpoint.calls == 0


async def test_413_carries_security_and_cors_headers(body_echo_route, monkeypatch):
    """The 413 answers straight to the ASGI server (bypassing
    SecurityHeadersMiddleware), so it must attach the security headers itself
    — and, for cross-origin uploads, the CORS allow-origin CORSMiddleware
    would have echoed, so the browser surfaces the 413 and not a CORS error.
    """
    monkeypatch.setattr(settings, "max_request_body_bytes", 64)
    async with await _client() as client:
        resp = await client.post(
            "/_test_body_echo",
            content=b"x" * 100,
            headers={"Origin": "http://example.com"},
        )
    assert resp.status_code == 413
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert resp.headers["access-control-allow-origin"] == "*"


def test_zero_max_request_body_bytes_is_refused():
    """A cap of 0 (or negative) would refuse every request body — refuse the
    configuration instead (pydantic Field ge=1)."""
    from pydantic import ValidationError

    from app.config import Settings

    with pytest.raises(ValidationError):
        Settings(max_request_body_bytes=0)


async def test_default_limit_is_10_mib():
    assert settings.max_request_body_bytes == 10_485_760


async def test_preflight_gets_cors_and_security_headers():
    """OPTIONS preflight must survive SecurityHeadersMiddleware (issue #40).

    SecurityHeadersMiddleware is registered after CORSMiddleware, so it wraps
    it; it must still attach its headers to the preflight response that
    CORSMiddleware answers itself without touching any route.
    """
    async with await _client() as client:
        resp = await client.options(
            "/health",
            headers={
                "Origin": "http://example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
    assert resp.status_code == 200
    # CORSMiddleware's preflight answer...
    assert resp.headers.get("access-control-allow-origin") == "*"
    assert "GET" in resp.headers.get("access-control-allow-methods", "")
    # ...combined with the security headers on the same response.
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    assert resp.headers.get("referrer-policy") == "strict-origin-when-cross-origin"
