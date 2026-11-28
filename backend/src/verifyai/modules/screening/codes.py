"""Local QR-code and barcode decoding (zxing-cpp) and structural checks of the decoded values.

A decoded value is read only. A URL is never opened, fetched or resolved; its structure is
checked locally. Nothing is sent to an issuer, a government service or any other system.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from PIL import Image

MAX_CODES = 10
MAX_VALUE = 500
SHORTENERS = frozenset(
    {
        "bit.ly",
        "tinyurl.com",
        "t.co",
        "goo.gl",
        "is.gd",
        "ow.ly",
        "buff.ly",
        "rebrand.ly",
        "cutt.ly",
        "shorturl.at",
        "rb.gy",
        "tiny.cc",
    }
)


@dataclass(frozen=True)
class Code:
    format: str
    text: str
    page: int
    box: dict[str, float]  # fractions of the page: x, y, w, h
    truncated: bool = False


def decoder_version() -> str | None:
    try:
        from importlib.metadata import version

        import zxingcpp  # noqa: F401

        return version("zxing-cpp")
    except Exception:
        return None


def decode(pages: list[Image.Image]) -> list[Code]:
    """Every readable QR code / barcode on the given page images (at most ``MAX_CODES``)."""
    import zxingcpp

    found: list[Code] = []
    for page_no, img in enumerate(pages, start=1):
        width, height = img.size
        for r in zxingcpp.read_barcodes(img):
            if not r.valid:
                continue
            pos = r.position
            xs = [pos.top_left.x, pos.top_right.x, pos.bottom_left.x, pos.bottom_right.x]
            ys = [pos.top_left.y, pos.top_right.y, pos.bottom_left.y, pos.bottom_right.y]
            box = {
                "x": round(max(min(xs), 0) / width, 4),
                "y": round(max(min(ys), 0) / height, 4),
                "w": round((max(xs) - min(xs)) / width, 4),
                "h": round((max(ys) - min(ys)) / height, 4),
            }
            text = r.text or ""
            found.append(
                Code(str(r.format), text[:MAX_VALUE], page_no, box, truncated=len(text) > MAX_VALUE)
            )
            if len(found) >= MAX_CODES:
                return found
    return found


def data_type(text: str) -> str:
    t = text.strip()
    if re.match(r"(?i)^https?://", t):
        return "URL"
    if re.match(r"(?i)^[a-z][a-z0-9+.-]{1,15}:", t) and not re.match(r"^[A-Za-z ]+:\s", t):
        return "URI"
    if re.fullmatch(r"[0-9 -]+", t):
        return "NUMERIC"
    if t.startswith("{") and t.endswith("}"):
        return "STRUCTURED_DATA"
    return "TEXT"


@dataclass
class UrlCheck:
    scheme: str
    domain: str
    has_path: bool
    has_query: bool
    concerns: list[str] = field(default_factory=list)

    @property
    def structurally_safe(self) -> bool:
        return not self.concerns

    def as_dict(self) -> dict[str, Any]:
        return {
            "scheme": self.scheme,
            "domain": self.domain,
            "has_path": self.has_path,
            "has_query": self.has_query,
            "structurally_safe": self.structurally_safe,
            "concerns": self.concerns,
        }


def check_url(text: str) -> UrlCheck | None:
    """Structural URL checks only. The URL is never visited."""
    t = text.strip()
    if data_type(t) not in ("URL", "URI"):
        return None
    try:
        parts = urlsplit(t)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        return UrlCheck("", "", False, False, ["The address could not be parsed."])
    check = UrlCheck(parts.scheme.lower(), host, bool(parts.path.strip("/")), bool(parts.query))
    c = check.concerns
    if check.scheme not in ("http", "https"):
        c.append(f"Uses the '{check.scheme}' scheme instead of a web address.")
    elif check.scheme == "http":
        c.append("Not encrypted (http, not https).")
    if parts.username or parts.password or "@" in parts.netloc:
        c.append("Contains '@' in the address, which can hide the real destination.")
    if host:
        try:
            ipaddress.ip_address(host.strip("[]"))
            c.append("Points to a numeric IP address instead of a domain name.")
        except ValueError:
            pass
        if any(label.startswith("xn--") for label in host.split(".")):
            c.append("Uses an internationalised (punycode) domain that can imitate another name.")
        if host in SHORTENERS:
            c.append("Uses a link-shortening service that hides the destination.")
        if host.count(".") >= 4:
            c.append("Has an unusually deep sub-domain structure.")
    elif check.scheme in ("http", "https"):
        c.append("Has no domain name.")
    if port not in (None, 80, 443):
        c.append(f"Uses a non-standard port ({port}).")
    if len(t) > 300:
        c.append("Is unusually long.")
    return check


# QR payload keys mapped to extracted-field names.
KEY_FIELDS: dict[str, tuple[str, ...]] = {
    "name": ("candidateName",),
    "employee name": ("candidateName",),
    "candidate name": ("candidateName",),
    "student name": ("candidateName",),
    "employee id": ("employeeId",),
    "emp id": ("employeeId",),
    "empid": ("employeeId",),
    "employer": ("employerName",),
    "company": ("employerName",),
    "designation": ("designation",),
    "registration number": ("registrationNumber",),
    "reg no": ("registrationNumber",),
    "regno": ("registrationNumber",),
    "certificate number": ("registrationNumber",),
    "certificate no": ("registrationNumber",),
    "cert no": ("registrationNumber",),
    "year": ("graduationYear",),
    "year of passing": ("graduationYear",),
    "graduation year": ("graduationYear",),
    "institution": ("institution",),
    "university": ("university",),
}


def _key(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()


def pairs(text: str) -> dict[str, str]:
    """Key-value pairs carried by a QR payload ('Name: X; ID: Y', 'a=1&b=2' or URL query)."""
    out: dict[str, str] = {}
    t = text.strip()
    if data_type(t) in ("URL", "URI"):
        query = urlsplit(t).query
        for k, v in parse_qsl(query, keep_blank_values=False):
            out[_key(k).replace("_", " ")] = v.strip()
        return out
    for chunk in re.split(r"[;|\n&]+", t):
        m = re.match(r"\s*([A-Za-z][A-Za-z _.-]{0,30}?)\s*[:=]\s*(.+?)\s*$", chunk)
        if m:
            out[_key(m.group(1))] = m.group(2)
    return out


def compare_fields(text: str, fields: dict[str, str]) -> list[dict[str, Any]]:
    """Each QR value whose key maps to an extracted field, compared after normalisation."""
    from verifyai.modules.screening.pages import norm

    results: list[dict[str, Any]] = []
    for key, value in pairs(text).items():
        for name in KEY_FIELDS.get(key, ()):
            doc = fields.get(name)
            if not doc:
                results.append(
                    {
                        "field": name,
                        "qr_key": key,
                        "qr_value": value,
                        "document_value": None,
                        "result": "NOT_COMPARED",
                    }
                )
                continue
            same = norm(doc) == norm(value) or (norm(value) in norm(doc) and len(norm(value)) >= 4)
            results.append(
                {
                    "field": name,
                    "qr_key": key,
                    "qr_value": value,
                    "document_value": doc,
                    "result": "MATCH" if same else "DIFFERENT",
                }
            )
    return results
