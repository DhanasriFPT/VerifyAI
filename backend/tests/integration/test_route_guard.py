"""Default-deny guard: every API route except the explicit public allowlist requires a session.

This test enumerates the live route table, so any endpoint added later is covered automatically.
"""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from verifyai.main import API_PREFIX, PUBLIC_ROUTES

pytestmark = pytest.mark.integration


HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def _api_routes(app: FastAPI) -> list[tuple[str, str]]:
    # Enumerate via the OpenAPI schema (public contract) rather than router internals.
    paths: dict[str, dict[str, object]] = app.openapi()["paths"]
    return sorted(
        (method.upper(), path)
        for path, ops in paths.items()
        if path.startswith(API_PREFIX)
        for method in ops
        if method in HTTP_METHODS
    )


def test_public_allowlist_is_minimal(app: FastAPI) -> None:
    assert set(_api_routes(app)) >= PUBLIC_ROUTES
    assert {p for _, p in PUBLIC_ROUTES} == {
        f"{API_PREFIX}/health",
        f"{API_PREFIX}/health/ready",
        f"{API_PREFIX}/auth/login",
        # Candidate invitation acceptance (single-use token in the body; Milestone 3).
        f"{API_PREFIX}/candidate/invitations/accept",
        # Candidate link check before continuing (token in the body, rate-limited, read-only).
        f"{API_PREFIX}/candidate/invitations/status",
        # Organization registration, password reset and staff invitation acceptance: each is
        # rate-limited per IP; reset/accept need a single-use token in the body.
        f"{API_PREFIX}/auth/register-organization",
        f"{API_PREFIX}/auth/password/forgot",
        f"{API_PREFIX}/auth/password/reset",
        f"{API_PREFIX}/auth/invitations/accept",
        # Zoho People webhook: authenticated by a per-organisation secret header (Milestone 11).
        f"{API_PREFIX}/integrations/zoho/webhook",
    }
    assert all(method == "POST" for method, path in PUBLIC_ROUTES if "/auth/" in path)


def test_every_non_public_route_requires_authentication(app: FastAPI, client: TestClient) -> None:
    protected = [r for r in _api_routes(app) if r not in PUBLIC_ROUTES]
    assert len(protected) >= 8  # sanity: the scan actually found the protected surface
    failures = []
    for method, path in protected:
        concrete = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)
        resp = client.request(method, concrete, json={})
        if resp.status_code != 401:
            failures.append(f"{method} {path} -> {resp.status_code}")
    assert not failures, failures
