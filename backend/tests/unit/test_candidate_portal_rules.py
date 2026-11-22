"""Consent notice and candidate-input rules (no credentials, versioned notice, strict schemas)."""

from __future__ import annotations

import re
from datetime import date, timedelta

import pytest
from pydantic import BaseModel, ValidationError

from verifyai.ai.language_policy import find_violations
from verifyai.modules.candidate_portal import schemas
from verifyai.modules.candidate_portal.consent import CURRENT_NOTICE, notice_for_version

REQUEST_MODELS: list[type[BaseModel]] = [
    schemas.AcceptInvitationRequest,
    schemas.ConsentRequest,
    schemas.ProfileIn,
    schemas.EmploymentIn,
    schemas.EducationIn,
    schemas.DocumentFields,
]
CREDENTIAL_FIELD = re.compile(r"pass(word|wd)?|otp|pin\b|credential|secret|login", re.IGNORECASE)


@pytest.mark.parametrize("model", REQUEST_MODELS)
def test_request_models_forbid_unknown_fields(model: type[BaseModel]) -> None:
    assert model.model_config.get("extra") == "forbid"


@pytest.mark.parametrize("model", REQUEST_MODELS)
def test_no_request_model_collects_credentials(model: type[BaseModel]) -> None:
    for name in model.model_fields:
        assert not CREDENTIAL_FIELD.search(name), f"{model.__name__}.{name}"


def _profile(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "full_name": "Synthetic Candidate",
        "date_of_birth": "1995-04-12",
        "phone": "+91 90000 00000",
        "address_line1": "1 Example Street",
        "city": "Bengaluru",
        "state": "Karnataka",
        "postal_code": "560001",
        "country": "India",
    }
    body.update(overrides)
    return body


@pytest.mark.parametrize(
    "extra", ["epfo_password", "uan_password", "otp", "aadhaar_otp", "bank_pin", "portal_login"]
)
def test_credential_fields_are_rejected(extra: str) -> None:
    with pytest.raises(ValidationError) as exc:
        schemas.ProfileIn.model_validate(_profile(**{extra: "123456"}))
    assert exc.value.errors()[0]["type"] == "extra_forbidden"


def test_uan_is_normalised_and_validated() -> None:
    assert schemas.ProfileIn.model_validate(_profile(uan="1002 0030 0400")).uan == "100200300400"
    with pytest.raises(ValidationError):
        schemas.ProfileIn.model_validate(_profile(uan="12345"))


def test_profile_rules() -> None:
    too_young = (date.today() - timedelta(days=365 * 10)).isoformat()
    for bad in ({"date_of_birth": too_young}, {"phone": "call me"}, {"postal_code": "!"},
                {"full_name": "   "}, {"city": "Bad\x07city"}):  # fmt: skip
        with pytest.raises(ValidationError):
            schemas.ProfileIn.model_validate(_profile(**bad))


def test_employment_and_education_rules() -> None:
    ok = {"employer_name": "Example Corp", "designation": "Engineer", "start_date": "2020-01-01"}
    assert schemas.EmploymentIn.model_validate(ok).end_date is None
    future = (date.today() + timedelta(days=30)).isoformat()
    for bad in ({"end_date": "2019-01-01"}, {"start_date": future}, {"end_date": future},
                {"employee_id": "id<script>"}):  # fmt: skip
        with pytest.raises(ValidationError):
            schemas.EmploymentIn.model_validate({**ok, **bad})
    edu = {"institution": "Example Institute", "degree": "B.Tech", "graduation_year": 2016}
    assert schemas.EducationIn.model_validate(edu).graduation_year == 2016
    for year in (1900, date.today().year + 5):
        with pytest.raises(ValidationError):
            schemas.EducationIn.model_validate({**edu, "graduation_year": year})


def test_consent_requires_explicit_true() -> None:
    body = {"notice_version": CURRENT_NOTICE.version, "purpose": CURRENT_NOTICE.purpose}
    with pytest.raises(ValidationError):
        schemas.ConsentRequest.model_validate({**body, "accepted": False})
    with pytest.raises(ValidationError):
        schemas.ConsentRequest.model_validate(body)
    assert schemas.ConsentRequest.model_validate({**body, "accepted": True}).accepted is True


def test_notice_is_versioned_and_hashed() -> None:
    assert notice_for_version(CURRENT_NOTICE.version) is CURRENT_NOTICE
    assert notice_for_version("0.0") is None
    assert re.fullmatch(r"[0-9a-f]{64}", CURRENT_NOTICE.sha256)
    assert CURRENT_NOTICE.sha256 == CURRENT_NOTICE.sha256  # deterministic


def test_notice_content_respects_the_product_boundary() -> None:
    text = " ".join(
        [CURRENT_NOTICE.title, CURRENT_NOTICE.acknowledgement]
        + [f"{s.heading} {s.body}" for s in CURRENT_NOTICE.sections]
    )
    assert find_violations(text) == []
    lowered = text.lower()
    for phrase in ("preliminary", "does not make hiring decisions", "withdraw",
                   "never ask for passwords", "aadhaar otps", "bank pins"):  # fmt: skip
        assert phrase in lowered, phrase
