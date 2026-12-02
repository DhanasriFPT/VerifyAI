"""A fake Zoho Accounts + Zoho People server for tests (httpx.MockTransport).

Mirrors the documented shapes: token errors come back as HTTP 200 with an ``error`` field;
People responses are wrapped in ``{"response": {...}}``. Tokens are random synthetic strings,
so tests can assert they never leak into the database, audit log, logs or API responses.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import httpx
from pydantic import SecretStr


def synthetic_employee(n: int = 1, **over: Any) -> dict[str, Any]:
    """A synthetic Zoho People employee record (field names as in Zoho's documented sample)."""
    row: dict[str, Any] = {
        "EmployeeID": f"ZP-{1000 + n}",
        "FirstName": "Synthetic",
        "LastName": f"Employee {n}",
        "EmailID": f"synthetic.employee{n}@example.com",
        "Mobile": f"+91 90000 {10000 + n}",
        "Department": "Engineering",
        "Designation": "Software Engineer",
        "Dateofjoining": "15-Jan-2021",
        "Employeestatus": "Active",
        "Zoho_ID": 900000 + n,
        "tabularSections": {"Work experience": [{"Employer": "Synthetic Ltd"}]},
    }
    row.update(over)
    return row


@dataclass
class FakeZoho:
    good_codes: set[str] = field(default_factory=lambda: {"good-code"})
    refresh_tokens: set[str] = field(default_factory=set)
    access_tokens: set[str] = field(default_factory=set)
    issued: list[str] = field(default_factory=list)  # every secret this fake handed out
    requests: list[httpx.Request] = field(default_factory=list)
    revoked: list[str] = field(default_factory=list)
    employees: list[dict[str, Any]] = field(default_factory=lambda: [synthetic_employee(1)])
    people_status: int | None = None  # force an HTTP status from Zoho People
    # Milestone 10: every accepted updateRecord call as (form, record_id, inputData dict).
    updates: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    update_status: int | None = None  # force an HTTP status from updateRecord
    update_error: tuple[int, str] | None = None  # force a Zoho error (code, message)

    def new_refresh_token(self) -> str:
        token = "1000.rt." + secrets.token_hex(16)
        self.refresh_tokens.add(token)
        self.issued.append(token)
        return token

    def _access(self) -> str:
        token = "1000.at." + secrets.token_hex(16)
        self.access_tokens.add(token)
        self.issued.append(token)
        return token

    def expire_access_tokens(self) -> None:
        self.access_tokens.clear()

    def revoke_all(self) -> None:
        self.refresh_tokens.clear()
        self.access_tokens.clear()

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def calls(self, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == path]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/oauth/v2/token" and request.method == "POST":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form.get("client_secret") != "synthetic-client-secret":
                return httpx.Response(200, json={"error": "invalid_client"})
            if form.get("grant_type") == "authorization_code":
                if form.get("code") not in self.good_codes:
                    return httpx.Response(200, json={"error": "invalid_code"})
                self.good_codes.discard(form["code"])  # single use
                return httpx.Response(
                    200,
                    json={
                        "access_token": self._access(),
                        "refresh_token": self.new_refresh_token(),
                        "api_domain": "https://www.zohoapis.in",
                        "token_type": "Bearer",
                        "expires_in": 3600,
                    },
                )
            if form.get("grant_type") == "refresh_token":
                if form.get("refresh_token") not in self.refresh_tokens:
                    return httpx.Response(200, json={"error": "invalid_code"})
                return httpx.Response(
                    200,
                    json={
                        "access_token": self._access(),
                        "api_domain": "https://www.zohoapis.in",
                        "token_type": "Bearer",
                        "expires_in": 3600,
                    },
                )
            return httpx.Response(200, json={"error": "unsupported_grant_type"})
        if path == "/oauth/v2/token/revoke" and request.method == "POST":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            self.revoked.append(form.get("token", ""))
            self.refresh_tokens.discard(form.get("token", ""))
            return httpx.Response(200, json={"status": "success"})
        if path.startswith("/people/api/forms/") and path.endswith("/getRecords"):
            if self.people_status is not None:
                return httpx.Response(self.people_status, json={})
            auth = request.headers.get("Authorization", "")
            token = auth.removeprefix("Zoho-oauthtoken ")
            if not auth.startswith("Zoho-oauthtoken ") or token not in self.access_tokens:
                return httpx.Response(
                    401,
                    json={
                        "response": {
                            "status": 1,
                            "errors": {"code": 7202, "message": "Invalid OAuth token"},
                        }
                    },
                )
            start = int(request.url.params.get("sIndex", "1"))
            limit = int(request.url.params.get("limit", "1"))
            column = request.url.params.get("SearchColumn")
            if column:
                key = {"EMPLOYEEID": "EmployeeID", "EMPLOYEEMAILALIAS": "EmailID"}[column]
                value = request.url.params.get("SearchValue")
                page = [e for e in self.employees if str(e.get(key)) == value]
                if not page:  # the fake answers "no records" with an error status
                    return httpx.Response(
                        200,
                        json={
                            "response": {
                                "status": 1,
                                "errors": {"code": 7024, "message": "No records"},
                            }
                        },
                    )
            else:
                page = self.employees[start - 1 : start - 1 + limit]
            return httpx.Response(
                200,
                json={
                    "response": {
                        "result": [{str(e["Zoho_ID"]): [e]} for e in page],
                        "message": "Data fetched successfully",
                        "status": 0,
                    }
                },
            )
        if path.startswith("/api/forms/json/") and path.endswith("/updateRecord"):
            return self._update(request, path.split("/")[4])
        return httpx.Response(404, json={})

    def _update(self, request: httpx.Request, form: str) -> httpx.Response:
        """Documented Update Records API: form-encoded recordId + inputData (JSON)."""
        if request.method != "POST":
            return httpx.Response(405, json={})
        if self.update_status is not None:
            return httpx.Response(self.update_status, json={})
        token = request.headers.get("Authorization", "").removeprefix("Zoho-oauthtoken ")
        if token not in self.access_tokens:
            return httpx.Response(
                401,
                json={"response": {"status": 1,
                                   "errors": {"code": 7202, "message": "Invalid OAuth token"}}},
            )  # fmt: skip
        form_data = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        record_id = form_data.get("recordId", "")
        known = {str(e["Zoho_ID"]) for e in self.employees}
        error = self.update_error or (None if record_id in known else (7012, "Invalid record id"))
        if error:
            return httpx.Response(
                200,
                json={"response": {"status": 1,
                                   "errors": {"code": error[0], "message": error[1]}}},
            )  # fmt: skip
        self.updates.append((form, record_id, json.loads(form_data["inputData"])))
        return httpx.Response(
            200,
            json={
                "response": {
                    "result": {"pkId": record_id, "message": "Successfully Updated"},
                    "message": "Data updated successfully",
                    "uri": f"/api/forms/json/{form}/updateRecord",
                    "status": 0,
                }
            },
        )


# Synthetic Zoho settings for tests (no real client or secret).
ZOHO_SETTINGS: dict[str, Any] = {
    "zoho_client_id": "1000.SYNTHETICCLIENT",
    "zoho_client_secret": SecretStr("synthetic-client-secret"),
    "zoho_redirect_uri": "http://127.0.0.1:5193/integrations/zoho/callback",
    "zoho_accounts_url": "https://accounts.zoho.in",
    "zoho_api_base_url": "https://people.zoho.in",
}
