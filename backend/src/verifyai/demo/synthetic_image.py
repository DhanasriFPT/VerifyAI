"""Synthetic "scanned" and "photographed" demo documents (images and image-only PDFs).

Used to demonstrate OCR: these files have no text layer, so every character must be recognised
from pixels. Every page carries "DEMO / SYNTHETIC DOCUMENT" at the top and bottom. No real
people, organisations or identifiers.
"""

from __future__ import annotations

import io
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from verifyai.demo.synthetic_pdf import BANNER, FOOTER

A4 = (1240, 1754)  # A4 at 150 dpi


def render(lines: list[str], *, tilt: float = 0.0, paper: str = "#FBFAF6", noise: int = 0,
           seed: int = 7) -> Image.Image:  # fmt: skip
    """Render document lines on an A4 page; optional tilt (degrees) and speckle noise."""
    page = Image.new("RGB", A4, paper)
    draw = ImageDraw.Draw(page)
    banner = ImageFont.load_default(size=34)
    body = ImageFont.load_default(size=30)
    small = ImageFont.load_default(size=20)
    draw.text((110, 90), BANNER, fill="#B91C1C", font=banner)
    for i, line in enumerate(lines):
        draw.text((110, 200 + i * 72), line, fill="#1F2933", font=body)
    draw.text((110, A4[1] - 110), FOOTER, fill="#B91C1C", font=small)
    if noise:
        rnd = random.Random(seed)  # noqa: S311 - visual speckle, not security
        px = page.load()
        assert px is not None
        for _ in range(noise):
            x, y = rnd.randrange(A4[0]), rnd.randrange(A4[1])
            shade = rnd.randrange(150, 235)
            px[x, y] = (shade, shade, shade)
        page = page.filter(ImageFilter.GaussianBlur(0.6))
    if tilt:
        page = page.rotate(tilt, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=paper)
    return page


def to_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def to_jpeg(image: Image.Image, quality: int = 85) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def to_scanned_pdf(pages: list[Image.Image]) -> bytes:
    """An image-only PDF (no text layer), like the output of an office scanner."""
    buf = io.BytesIO()
    first, rest = pages[0], pages[1:]
    first.save(buf, format="PDF", resolution=150.0, save_all=True, append_images=rest)
    return buf.getvalue()
