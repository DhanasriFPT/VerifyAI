"""Synthetic letterheads for the Phase 5 checks (reference templates and QR codes).

A synthetic issuer, "Northwind Analytics (SYNTHETIC)", with a drawn emblem, a seal, a
handwritten-style signature line and an optional QR code. The text layer comes from
``synthetic_pdf`` (so printed labels and fonts can be compared) and every page carries the
"DEMO / SYNTHETIC DOCUMENT" banner. No real organisation, logo, person or government mark.

Variants used to demonstrate differences: the emblem moved, a label reworded, a different QR
payload, or no seal.
"""

from __future__ import annotations

import io
import random
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from verifyai.demo.synthetic_pdf import synthetic_pdf

ISSUER = "Northwind Analytics (SYNTHETIC)"
PAGE_W, PAGE_H = 612, 792  # points (synthetic_pdf page size)
SCALE = 2  # background pixels per point
LOGO_AT = (440, 14)  # top-left, points from the top-left corner
LOGO_SIZE = (140, 44)
STAMP_AT = (380, 520)
STAMP_SIZE = 110
SIGNATURE_AT = (72, 560)
SIGNATURE_SIZE = (170, 50)
QR_AT = (500, 640)
QR_SIZE = 76


def _emblem(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    s = SCALE
    w, h = LOGO_SIZE[0] * s, LOGO_SIZE[1] * s
    x, y = x * s, y * s
    draw.rounded_rectangle((x, y, x + w, y + h), radius=10, fill=(15, 76, 129))
    draw.polygon([(x + 16, y + h - 14), (x + 46, y + 14), (x + 76, y + h - 14)], fill=(0, 121, 140))
    draw.text((x + 90, y + 18), "NORTHWIND", fill="white", font=ImageFont.load_default(size=28))
    draw.text(
        (x + 90, y + 52), "SYNTHETIC", fill=(200, 225, 240), font=ImageFont.load_default(size=18)
    )


def _seal(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    s, d = SCALE, STAMP_SIZE * SCALE
    x, y = x * s, y * s
    draw.ellipse((x, y, x + d, y + d), outline=(29, 78, 216), width=6)
    draw.ellipse((x + 18, y + 18, x + d - 18, y + d - 18), outline=(29, 78, 216), width=3)
    draw.text(
        (x + 40, y + d // 2 - 12),
        "SYNTHETIC SEAL",
        fill=(29, 78, 216),
        font=ImageFont.load_default(size=20),
    )


def _signature(draw: ImageDraw.ImageDraw, x: int, y: int, seed: int) -> None:
    rnd = random.Random(seed)  # noqa: S311 - drawing variation, not security
    s = SCALE
    pts = []
    for i in range(36):
        px = (x + i * SIGNATURE_SIZE[0] / 36) * s
        py = (y + SIGNATURE_SIZE[1] / 2 + rnd.uniform(-14, 14)) * s
        pts.append((px, py))
    draw.line(pts, fill=(31, 41, 51), width=4, joint="curve")
    draw.line(
        (
            (x * s, (y + SIGNATURE_SIZE[1]) * s),
            ((x + SIGNATURE_SIZE[0]) * s, (y + SIGNATURE_SIZE[1]) * s),
        ),
        fill=(120, 120, 120),
        width=2,
    )


def qr_image(text: str) -> Image.Image:
    import zxingcpp

    code = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.QRCode)
    img = Image.fromarray(__import__("numpy").asarray(code.to_image(scale=8, add_quiet_zones=True)))
    return img.convert("RGB").resize((QR_SIZE * SCALE, QR_SIZE * SCALE), Image.Resampling.NEAREST)


def background(
    *,
    logo_at: tuple[int, int] | None = LOGO_AT,
    seal: bool = True,
    signature_seed: int | None = 11,
    qr_text: str | None = None,
) -> Image.Image:
    page = Image.new("RGB", (PAGE_W * SCALE, PAGE_H * SCALE), "white")
    draw = ImageDraw.Draw(page)
    if logo_at:
        _emblem(draw, *logo_at)
    if seal:
        _seal(draw, *STAMP_AT)
    if signature_seed is not None:
        _signature(draw, *SIGNATURE_AT, seed=signature_seed)
    if qr_text:
        page.paste(qr_image(qr_text), (QR_AT[0] * SCALE, QR_AT[1] * SCALE))
    return page


def letterhead_pdf(lines: list[str], *, info: dict[str, str] | None = None, **bg: Any) -> bytes:
    """A one-page digital PDF: drawn letterhead elements underneath a real text layer."""
    from pypdf import PdfReader, PdfWriter

    buf = io.BytesIO()
    background(**bg).save(buf, "PDF", resolution=72.0 * SCALE)
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(buf.getvalue())))
    text = PdfReader(io.BytesIO(synthetic_pdf([lines], info=info))).pages[0]
    writer.pages[0].merge_page(text)
    if info:
        writer.add_metadata({f"/{k}": v for k, v in info.items()})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def scan_of(pdf: bytes, scale: float = 2.0) -> Image.Image:
    """The page as a picture (like a scan or photo of the printed document)."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf)
    try:
        page: Image.Image = doc[0].render(scale=scale).to_pil().convert("RGB")
        return page
    finally:
        doc.close()


def _box(x: float, y: float, w: float, h: float, pad: float = 6) -> dict[str, float]:
    return {
        "x": round(max(x - pad, 0) / PAGE_W, 4),
        "y": round(max(y - pad, 0) / PAGE_H, 4),
        "w": round((w + 2 * pad) / PAGE_W, 4),
        "h": round((h + 2 * pad) / PAGE_H, 4),
    }


def template_regions(qr: bool = True) -> list[dict[str, Any]]:
    """The areas an administrator would mark on the Northwind reference sample."""
    regions = [
        {"label": "Company emblem", "kind": "LOGO", **_box(*LOGO_AT, *LOGO_SIZE)},
        {"label": "Company seal", "kind": "STAMP", **_box(*STAMP_AT, STAMP_SIZE, STAMP_SIZE)},
        {
            "label": "Authorised signature",
            "kind": "SIGNATURE",
            **_box(*SIGNATURE_AT, *SIGNATURE_SIZE),
        },
        {"label": "Employee name value", "kind": "FIELD", **_box(150, 91, 250, 14, pad=4)},
    ]
    if qr:
        regions.append({"label": "QR code", "kind": "QR_CODE", **_box(*QR_AT, QR_SIZE, QR_SIZE)})
    return regions


EXPECTED_LABELS = [
    "Employee Name",
    "Employee ID",
    "Designation",
    "Date of Joining",
    "Last Working Day",
]


def experience_lines(
    name: str,
    employee_id: str,
    designation: str,
    joined: str,
    left: str,
    *,
    end_label: str = "Last Working Day",
) -> list[str]:
    return [
        ISSUER,
        "Experience Certificate",
        f"Employee Name: {name}",
        f"Employee ID: {employee_id}",
        f"Designation: {designation}",
        f"Date of Joining: {joined}",
        f"{end_label}: {left}",
    ]


def qr_payload(name: str, employee_id: str) -> str:
    return f"Issuer: {ISSUER}; Employee ID: {employee_id}; Name: {name}; Ref: DEMO-ONLY"
