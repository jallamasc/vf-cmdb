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
        body = await request.body()
        return JSONResponse({"bytes": len(body)})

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
        resp = await client.post("/_test_body_echo", content=stream())
    assert resp.status_code == 413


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
