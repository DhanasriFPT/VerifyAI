"""Health checks, problem-details errors, request IDs and security headers."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.integration


def test_health_endpoints(client: TestClient) -> None:
    assert client.get("/api/v1/health").json() == {"status": "ok"}
    ready = client.get("/api/v1/health/ready")
    assert ready.status_code == 200 and ready.json()["database"] == "up"


def test_unknown_route_returns_problem_details(client: TestClient) -> None:
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    body = r.json()
    assert body["type"] == "urn:verifyai:problem:not_found"
    assert body["request_id"] == r.headers["x-request-id"]


def test_security_headers_present(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "no-referrer"


def test_request_id_is_propagated_or_generated(client: TestClient) -> None:
    given = client.get("/api/v1/health", headers={"X-Request-ID": "trace-abc-12345"})
    assert given.headers["x-request-id"] == "trace-abc-12345"
    unsafe = client.get("/api/v1/health", headers={"X-Request-ID": "bad id\r\ninjected"})
    assert unsafe.headers["x-request-id"] != "bad id\r\ninjected"
    assert len(unsafe.headers["x-request-id"]) == 32


def test_validation_error_shape(client: TestClient) -> None:
    r = client.post("/api/v1/auth/login", json={"email": "not-an-email"})
    assert r.status_code == 422
    body = r.json()
    assert body["type"] == "urn:verifyai:problem:validation_error"
    assert {tuple(e["loc"]) for e in body["errors"]} >= {("body", "email"), ("body", "password")}
