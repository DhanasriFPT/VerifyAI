from __future__ import annotations

import pytest
from pydantic import ValidationError

from verifyai.core.config import Settings
from verifyai.core.errors import AppError
from verifyai.core.pagination import decode_cursor, encode_cursor
from verifyai.core.rate_limit import SlidingWindowLimiter
from verifyai.core.security import (
    digest_matches,
    hash_password,
    new_token,
    token_digest,
    verify_password,
)
from verifyai.modules.identity.permissions import (
    ROLE_PERMISSIONS,
    STAFF_ROLES,
    Permission,
    RoleCode,
    permissions_for,
)


def test_password_hash_roundtrip_and_argon2id() -> None:
    h = hash_password("Synthetic-Pass-1234")
    assert h.startswith("$argon2id$")
    assert verify_password("Synthetic-Pass-1234", h)
    assert not verify_password("wrong", h)
    assert not verify_password("anything", None)
    assert not verify_password("anything", "not-a-hash")


def test_token_digest_and_compare() -> None:
    t = new_token()
    assert len(t) >= 43 and digest_matches(t, token_digest(t))
    assert not digest_matches("other", token_digest(t))
    assert not digest_matches(None, token_digest(t))


def test_production_requires_secure_cookies() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(
            _env_file=None,
            database_url="postgresql://x",
            environment="production",
            cookie_secure=False,
            # Everything else production requires is valid, so only the cookie rule can fire.
            malware_scanner="clamd",
            notifier="smtp",
            smtp_host="smtp.example.com",
            smtp_from="noreply@example.com",
        )


def test_cursor_roundtrip_and_rejection() -> None:
    assert decode_cursor(encode_cursor([5, "a"])) == [5, "a"]
    with pytest.raises(AppError):
        decode_cursor("%%%")
    with pytest.raises(AppError):
        decode_cursor(encode_cursor({"x": 1}))  # type: ignore[arg-type]


def test_rate_limiter_window() -> None:
    limiter = SlidingWindowLimiter(max_events=2, window_seconds=60)
    assert limiter.hit("ip") and limiter.hit("ip") and not limiter.hit("ip")
    assert limiter.hit("other-ip")


def test_every_role_has_a_permission_entry() -> None:
    assert set(ROLE_PERMISSIONS) == set(RoleCode)


def test_role_permission_boundaries() -> None:
    assert Permission.USERS_MANAGE in permissions_for({"ADMIN"})
    assert Permission.USERS_READ not in permissions_for({"AUDITOR"})
    assert Permission.AUDIT_READ in permissions_for({"AUDITOR"})
    assert Permission.USERS_READ not in permissions_for({"HR_RECRUITER"})
    assert permissions_for({"CANDIDATE"}) == frozenset()
    assert permissions_for({"NOT_A_ROLE"}) == frozenset()
    assert RoleCode.CANDIDATE not in STAFF_ROLES
