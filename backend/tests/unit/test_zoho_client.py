"""Zoho OAuth / People client: URLs, error mapping and secret handling (no network)."""

from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from tests.zoho_fake import FakeZoho
from verifyai.core.config import Settings
from verifyai.modules.documents.storage import generate_key
from verifyai.modules.integrations.service import TokenCache, open_token, seal_token
from verifyai.modules.integrations.zoho import (
    TokenSet,
    ZohoClient,
    ZohoError,
    missing_settings,
    normalize_accounts_server,
)

SECRET = "synthetic-client-secret"


def _settings(**over: object) -> Settings:
    base = Settings(environment="test", database_url="postgresql://unused/unused")
    values: dict[str, object] = {
        "zoho_client_id": "1000.SYNTHETICCLIENT",
        "zoho_client_secret": SecretLike(SECRET),
        "zoho_redirect_uri": "http://127.0.0.1:5193/integrations/zoho/callback",
        "zoho_accounts_url": "https://accounts.zoho.in",
        "zoho_api_base_url": "https://people.zoho.in",
        "document_encryption_key": SecretLike(generate_key()),
    }
    values.update(over)
    return base.model_copy(update=values)


def SecretLike(value: str) -> object:  # noqa: N802 - mirrors pydantic's SecretStr
    from pydantic import SecretStr

    return SecretStr(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://accounts.zoho.in", "https://accounts.zoho.in"),
        ("https://accounts.zoho.com/", "https://accounts.zoho.com"),
        ("https://ACCOUNTS.ZOHO.EU", "https://accounts.zoho.eu"),
        ("https://accounts.zohocloud.ca", "https://accounts.zohocloud.ca"),
        ("http://accounts.zoho.com", None),  # not https
        ("https://accounts.zoho.com.evil.example", None),
        ("https://evil.example/accounts.zoho.com", None),
        ("https://accounts.zoho.com:8443", None),
        ("https://user@accounts.zoho.com", None),
        ("https://accounts.zoho.com/oauth", None),
        ("", None),
        (None, None),
    ],
)
def test_only_known_zoho_accounts_servers_are_accepted(
    value: str | None, expected: str | None
) -> None:
    assert normalize_accounts_server(value) == expected


def test_missing_settings_are_named() -> None:
    s = _settings(zoho_client_id=None, zoho_client_secret=None, zoho_redirect_uri=None)
    assert missing_settings(s) == ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REDIRECT_URI"]
    assert missing_settings(_settings()) == []
    with pytest.raises(ZohoError) as e:
        ZohoClient(s).authorize_url("state")
    assert e.value.code == "not_configured"


def test_env_aliases_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOHO_CLIENT_ID", "from-zoho-name")
    monkeypatch.setenv("VERIFYAI_ZOHO_API_BASE_URL", "https://people.zoho.eu")
    s = Settings(environment="test", database_url="postgresql://unused/unused")
    assert s.zoho_client_id == "from-zoho-name"
    assert s.zoho_api_base_url == "https://people.zoho.eu"


def test_authorize_url_requests_offline_consent_without_the_secret() -> None:
    url = ZohoClient(_settings()).authorize_url("state-123")
    parts = urlsplit(url)
    q = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert (
        f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://accounts.zoho.in/oauth/v2/auth"
    )
    assert q == {
        "response_type": "code",
        "client_id": "1000.SYNTHETICCLIENT",
        "scope": "ZOHOPEOPLE.forms.READ",
        "redirect_uri": "http://127.0.0.1:5193/integrations/zoho/callback",
        "access_type": "offline",
        "prompt": "consent",
        "state": "state-123",
    }
    assert SECRET not in url


def test_token_calls_send_secrets_only_in_the_post_body() -> None:
    fake = FakeZoho()
    client = ZohoClient(_settings(), transport=fake.transport)
    tokens = client.exchange_code("good-code", "https://accounts.zoho.in")
    assert tokens.refresh_token and tokens.access_token and tokens.expires_in == 3600
    refreshed = client.refresh(tokens.refresh_token, "https://accounts.zoho.in")
    assert refreshed.refresh_token is None and refreshed.access_token != tokens.access_token
    for req in fake.calls("/oauth/v2/token"):
        assert req.method == "POST"
        assert not req.url.query  # nothing secret in the URL
        assert SECRET in req.content.decode()
    # The repr never shows a token.
    assert tokens.access_token not in repr(tokens) and tokens.refresh_token not in repr(tokens)


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"error": "invalid_code"}, "invalid_code"),
        ({"error": "invalid_client"}, "invalid_client"),
        ({"error": "invalid_client_secret"}, "invalid_client"),
        ({"error": "invalid_redirect_uri"}, "invalid_redirect_uri"),
        ({"error": "something_new"}, "invalid_code"),
        ({"no": "token"}, "bad_response"),
    ],
)
def test_token_errors_are_reduced_to_safe_codes(body: dict[str, str], code: str) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=body))
    with pytest.raises(ZohoError) as e:
        ZohoClient(_settings(), transport=transport).refresh("rt", "https://accounts.zoho.in")
    assert e.value.code == code
    assert "rt" not in e.value.message


@pytest.mark.parametrize(
    ("status", "body", "code", "zoho_code"),
    [
        (
            401,
            {"response": {"status": 1, "errors": {"code": 7202, "message": "x"}}},
            "unauthorized",
            None,
        ),
        (
            200,
            {"response": {"status": 1, "errors": {"code": 7011, "message": "Invalid form"}}},
            "zoho_error",
            7011,
        ),
        (
            200,
            {"response": {"status": 1, "errors": {"code": 7213, "message": "Invalid OAuth token"}}},
            "unauthorized",
            7213,
        ),
        (429, {}, "rate_limited", None),
        (503, {}, "unavailable", None),
        (200, ["not", "an", "object"], "bad_response", None),
    ],
)
def test_people_errors_are_mapped(
    status: int, body: object, code: str, zoho_code: int | None
) -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(status, json=body))
    with pytest.raises(ZohoError) as e:
        ZohoClient(_settings(), transport=transport).get_records("at")
    assert e.value.code == code
    assert e.value.zoho_code == zoho_code


def test_people_records_use_the_zoho_oauthtoken_header() -> None:
    fake = FakeZoho()
    client = ZohoClient(_settings(), transport=fake.transport)
    tokens = client.exchange_code("good-code", "https://accounts.zoho.in")
    rows = client.get_records(tokens.access_token, limit=500)  # capped at 200
    assert len(rows) == 1
    req = fake.calls("/people/api/forms/employee/getRecords")[0]
    assert req.url.host == "people.zoho.in"
    assert req.headers["Authorization"] == f"Zoho-oauthtoken {tokens.access_token}"
    assert req.url.params["limit"] == "200" and req.url.params["sIndex"] == "1"
    assert tokens.access_token not in str(req.url)


def test_network_failure_is_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(ZohoError) as e:
        ZohoClient(_settings(), transport=httpx.MockTransport(boom)).get_records("at")
    assert e.value.code == "unavailable"


def test_refresh_token_encryption_is_bound_to_the_organisation() -> None:
    s = _settings()
    org, other = uuid.uuid4(), uuid.uuid4()
    sealed = seal_token(s, org, "1000.rt.secret")
    assert b"1000.rt.secret" not in sealed
    assert open_token(s, org, sealed) == "1000.rt.secret"
    assert open_token(s, other, sealed) is None  # cannot be moved to another tenant
    assert open_token(_settings(), org, sealed) is None  # different key


def test_token_cache_expires_before_zoho_does() -> None:
    cache, org = TokenCache(), uuid.uuid4()
    cache.put(org, "at-1", 3600)
    assert cache.get(org) == "at-1"
    cache.put(org, "at-2", 200)  # within the refresh margin -> treated as expired
    assert cache.get(org) is None
    cache.put(org, "at-3", 3600)
    cache.drop(org)
    assert cache.get(org) is None


def test_tokenset_has_no_secret_repr() -> None:
    t = TokenSet(access_token="1000.at.x", expires_in=10, refresh_token="1000.rt.y")
    assert "1000" not in repr(t)
