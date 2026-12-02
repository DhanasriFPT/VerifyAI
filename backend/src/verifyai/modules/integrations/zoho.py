"""Minimal Zoho OAuth 2.0 and Zoho People REST client (no vendor SDK).

Documented behaviour this client relies on (Zoho Accounts / Zoho People API docs, checked
2026-11-30):

* Authorization: ``GET {accounts}/oauth/v2/auth`` with ``response_type=code``, ``client_id``,
  ``scope``, ``redirect_uri``, ``access_type=offline`` (to receive a refresh token) and
  ``prompt=consent``. The redirect returns ``code`` (valid about 2 minutes, single use),
  ``location`` and ``accounts-server`` (the user's data centre).
* Tokens: ``POST {accounts}/oauth/v2/token`` (form data). Errors come back as HTTP 200 with an
  ``error`` field (``invalid_code``, ``invalid_client``, ...). Access tokens last 3600 s;
  refresh tokens do not expire until revoked.
* Zoho People: ``Authorization: Zoho-oauthtoken <token>``; employee records via
  ``GET {people}/people/api/forms/employee/getRecords?sIndex=1&limit=N`` (limit <= 200), scope
  ``ZOHOPEOPLE.forms.READ``. Rate limit: 400 requests per minute.
* Revocation: ``POST {accounts}/oauth/v2/token/revoke`` - the documentation page for this was
  not available, so revocation is best effort; VerifyAI always deletes its own copy.

Security:
* Secrets travel only in POST bodies or the Authorization header, never in a URL that a proxy
  or access log could record. ``httpx`` request logging is silenced.
* The accounts server returned by the redirect is accepted only if it is a known Zoho
  accounts domain (it receives the client secret on the token call).
* Errors are reduced to short codes; Zoho response bodies are never logged or returned.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from verifyai.core.config import Settings

logging.getLogger("httpx").setLevel(logging.WARNING)  # request lines are not needed in logs
logger = logging.getLogger("verifyai.integrations.zoho")

# Zoho accounts (OAuth) servers per data centre.
ZOHO_ACCOUNTS_HOSTS = frozenset(
    {
        "accounts.zoho.com",
        "accounts.zoho.eu",
        "accounts.zoho.in",
        "accounts.zoho.com.au",
        "accounts.zoho.jp",
        "accounts.zohocloud.ca",
        "accounts.zoho.sa",
        "accounts.zoho.uk",
        "accounts.zoho.com.cn",
    }
)
EMPLOYEE_FORM = "employee"
MAX_PAGE = 200
SEARCH_COLUMNS = frozenset({"EMPLOYEEID", "EMPLOYEEMAILALIAS"})
FORM_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
RECORD_ID = re.compile(r"[0-9]{1,30}")
UPDATE_SCOPES = frozenset({"ZOHOPEOPLE.forms.UPDATE", "ZOHOPEOPLE.forms.ALL"})

ERROR_MESSAGES: dict[str, str] = {
    "not_configured": (
        "Zoho People is not configured on the server. Set ZOHO_CLIENT_ID, ZOHO_CLIENT_SECRET and "
        "ZOHO_REDIRECT_URI."
    ),
    "env_token_missing": "No ZOHO_REFRESH_TOKEN is configured on the server.",
    "invalid_state": (
        "This Zoho sign-in has expired or was started by another user. Select Connect again."
    ),
    "access_denied": "The Zoho consent screen was cancelled. Nothing was connected.",
    "invalid_accounts_server": (
        "Zoho returned an unrecognised sign-in server. Nothing was connected."
    ),
    "invalid_code": (
        "Zoho did not accept the authorisation (it may have expired or been revoked). "
        "Connect again."
    ),
    "invalid_client": (
        "Zoho rejected the client ID or client secret. Check the server configuration."
    ),
    "invalid_redirect_uri": (
        "Zoho rejected the redirect URI. It must match the one registered in the Zoho API Console."
    ),
    "no_refresh_token": (
        "Zoho did not return a long-lived token. Connect again and approve offline access."
    ),
    "not_connected": "Zoho People is not connected.",
    "reconnect_required": "Zoho no longer accepts the saved authorisation. Connect again.",
    "unauthorized": "Zoho People rejected the access token. Connect again.",
    "rate_limited": "Zoho's request limit was reached. Try again in a few minutes.",
    "unavailable": "Zoho People could not be reached. Try again later.",
    "bad_response": "Zoho People returned an unexpected response.",
    "zoho_error": "Zoho People returned an error.",
    "update_scope_missing": (
        "The Zoho connection can only read records. Add ZOHOPEOPLE.forms.UPDATE to ZOHO_SCOPES "
        "on the server, then connect Zoho People again."
    ),
    "record_not_found": "This employee's record was not found in Zoho People.",
}


def can_update(scopes: str | None) -> bool:
    """True if the granted scopes allow updating Zoho People form records."""
    return bool(UPDATE_SCOPES & set(re.split(r"[\s,]+", scopes or "")))


class ZohoError(Exception):
    """A Zoho call failed. ``code`` is safe to store, audit and show; ``zoho_code`` is Zoho's
    numeric API error code when there was one."""

    def __init__(self, code: str, zoho_code: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.zoho_code = zoho_code

    @property
    def message(self) -> str:
        text = ERROR_MESSAGES.get(self.code, ERROR_MESSAGES["zoho_error"])
        return f"{text} (Zoho code {self.zoho_code})" if self.zoho_code else text


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    expires_in: int
    refresh_token: str | None = None
    api_domain: str | None = None

    def __repr__(self) -> str:  # never print secrets, even in a traceback
        return (
            f"TokenSet(expires_in={self.expires_in}, has_refresh={self.refresh_token is not None})"
        )


def normalize_accounts_server(value: str | None) -> str | None:
    """``https://<known Zoho accounts host>`` or None (anything else is refused)."""
    if not value:
        return None
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or host not in ZOHO_ACCOUNTS_HOSTS or parts.port is not None:
        return None
    if parts.path not in ("", "/") or parts.query or parts.username or parts.password:
        return None
    return f"https://{host}"


def missing_settings(settings: Settings) -> list[str]:
    missing = []
    if not settings.zoho_client_id:
        missing.append("ZOHO_CLIENT_ID")
    if settings.zoho_client_secret is None or not settings.zoho_client_secret.get_secret_value():
        missing.append("ZOHO_CLIENT_SECRET")
    if not settings.zoho_redirect_uri:
        missing.append("ZOHO_REDIRECT_URI")
    return missing


class ZohoClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        self._s = settings
        self._transport = transport

    # --- helpers --------------------------------------------------------------------------

    def _http(self) -> httpx.Client:
        return httpx.Client(
            transport=self._transport,
            timeout=self._s.zoho_timeout_seconds,
            follow_redirects=False,
            headers={"Accept": "application/json", "User-Agent": "VerifyAI-ZohoPeople/1"},
        )

    def _require_config(self) -> tuple[str, str]:
        if missing_settings(self._s):
            raise ZohoError("not_configured")
        assert self._s.zoho_client_id and self._s.zoho_client_secret
        return self._s.zoho_client_id, self._s.zoho_client_secret.get_secret_value()

    def default_accounts_server(self) -> str:
        server = normalize_accounts_server(self._s.zoho_accounts_url)
        if server is None:
            raise ZohoError("invalid_accounts_server")
        return server

    def _token_call(self, accounts_server: str, form: dict[str, str]) -> dict[str, Any]:
        try:
            with self._http() as http:
                resp = http.post(f"{accounts_server}/oauth/v2/token", data=form)
        except httpx.HTTPError as exc:
            logger.warning("zoho_token_call_failed", extra={"error": type(exc).__name__})
            raise ZohoError("unavailable") from None
        if resp.status_code == 429:
            raise ZohoError("rate_limited")
        if resp.status_code >= 500:
            raise ZohoError("unavailable")
        try:
            body = resp.json()
        except ValueError:
            raise ZohoError("bad_response") from None
        if not isinstance(body, dict):
            raise ZohoError("bad_response")
        error = body.get("error")
        if error:
            code = str(error) if str(error) in ERROR_MESSAGES else "invalid_code"
            if str(error) in ("invalid_client", "invalid_client_secret"):
                code = "invalid_client"
            raise ZohoError(code)
        if resp.status_code >= 400 or not isinstance(body.get("access_token"), str):
            raise ZohoError("bad_response")
        return body

    @staticmethod
    def _tokens(body: dict[str, Any]) -> TokenSet:
        expires = str(body.get("expires_in", ""))
        refresh, domain = body.get("refresh_token"), body.get("api_domain")
        return TokenSet(
            access_token=str(body["access_token"]),
            expires_in=int(expires) if expires.isdigit() else 3600,
            refresh_token=refresh if isinstance(refresh, str) and refresh else None,
            api_domain=domain if isinstance(domain, str) else None,
        )

    # --- OAuth ------------------------------------------------------------------------------

    def authorize_url(self, state: str) -> str:
        client_id, _ = self._require_config()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": client_id,
                "scope": self._s.zoho_scopes,
                "redirect_uri": self._s.zoho_redirect_uri,
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
            }
        )
        return f"{self.default_accounts_server()}/oauth/v2/auth?{query}"

    def exchange_code(self, code: str, accounts_server: str) -> TokenSet:
        client_id, secret = self._require_config()
        body = self._token_call(
            accounts_server,
            {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": secret,
                "redirect_uri": str(self._s.zoho_redirect_uri),
                "code": code,
            },
        )
        return self._tokens(body)

    def refresh(self, refresh_token: str, accounts_server: str) -> TokenSet:
        client_id, secret = self._require_config()
        body = self._token_call(
            accounts_server,
            {
                "grant_type": "refresh_token",
                "client_id": client_id,
                "client_secret": secret,
                "refresh_token": refresh_token,
            },
        )
        return self._tokens(body)

    def revoke(self, refresh_token: str, accounts_server: str) -> bool:
        """Best effort: True if Zoho acknowledged the revocation."""
        try:
            with self._http() as http:
                resp = http.post(
                    f"{accounts_server}/oauth/v2/token/revoke", data={"token": refresh_token}
                )
        except httpx.HTTPError:
            return False
        return resp.status_code < 400

    # --- Zoho People ------------------------------------------------------------------------

    def get_records(
        self,
        access_token: str,
        *,
        form: str = EMPLOYEE_FORM,
        start: int = 1,
        limit: int = 1,
        search: tuple[str, str] | None = None,
    ) -> list[Any]:
        """One page of records of a Zoho People form (raw dicts; the caller maps fields).

        ``search`` is Zoho's documented exact search: (``EMPLOYEEID`` | ``EMPLOYEEMAILALIAS``,
        value)."""
        if not FORM_NAME.fullmatch(form):
            raise ZohoError("bad_response")
        limit = max(1, min(limit, MAX_PAGE))
        url = f"{self._s.zoho_api_base_url.rstrip('/')}/people/api/forms/{form}/getRecords"
        params: dict[str, str | int] = {"sIndex": max(1, start), "limit": limit}
        if search is not None:
            if search[0] not in SEARCH_COLUMNS:
                raise ValueError("unsupported search column")
            params["SearchColumn"], params["SearchValue"] = search
        try:
            with self._http() as http:
                resp = http.get(
                    url,
                    params=params,
                    headers={"Authorization": f"Zoho-oauthtoken {access_token}"},
                )
        except httpx.HTTPError as exc:
            logger.warning("zoho_people_call_failed", extra={"error": type(exc).__name__})
            raise ZohoError("unavailable") from None
        result = self._people_result(resp)
        return result if isinstance(result, list) else []

    def update_record(
        self, access_token: str, *, form: str, record_id: str, values: dict[str, str]
    ) -> None:
        """Update fields of one record of a Zoho People form (Milestone 10, status sync).

        Documented call (Update Records API, checked 2026-12-01): ``POST
        {people}/api/forms/json/<formLinkName>/updateRecord`` with a form-encoded body of
        ``recordId`` and ``inputData`` (JSON of field label name -> value); scope
        ``ZOHOPEOPLE.forms.UPDATE``. Success is ``{"response": {"status": 0, ...}}``."""
        if not FORM_NAME.fullmatch(form) or not RECORD_ID.fullmatch(record_id):
            raise ZohoError("bad_response")
        url = f"{self._s.zoho_api_base_url.rstrip('/')}/api/forms/json/{form}/updateRecord"
        data = {
            "recordId": record_id,
            "inputData": json.dumps(values, ensure_ascii=False, separators=(",", ":")),
        }
        try:
            with self._http() as http:
                resp = http.post(
                    url, data=data, headers={"Authorization": f"Zoho-oauthtoken {access_token}"}
                )
        except httpx.HTTPError as exc:
            logger.warning("zoho_people_call_failed", extra={"error": type(exc).__name__})
            raise ZohoError("unavailable") from None
        self._people_result(resp)

    @staticmethod
    def _people_result(resp: httpx.Response) -> Any:
        """The ``result`` of a successful Zoho People response; a ZohoError otherwise."""
        if resp.status_code == 401:
            raise ZohoError("unauthorized")
        if resp.status_code == 429:
            raise ZohoError("rate_limited")
        if resp.status_code >= 500:
            raise ZohoError("unavailable")
        try:
            body = resp.json()
        except ValueError:
            raise ZohoError("bad_response") from None
        response = body.get("response") if isinstance(body, dict) else None
        if not isinstance(response, dict):
            raise ZohoError("unauthorized" if resp.status_code == 403 else "bad_response")
        if response.get("status") == 0:
            return response.get("result", [])
        errors = response.get("errors")
        zoho_code = None
        if isinstance(errors, dict) and str(errors.get("code", "")).isdigit():
            zoho_code = int(errors["code"])
        message = str(errors.get("message", "")).lower() if isinstance(errors, dict) else ""
        if "oauth" in message or "token" in message or resp.status_code in (401, 403):
            raise ZohoError("unauthorized", zoho_code)
        raise ZohoError("zoho_error", zoho_code)
