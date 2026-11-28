"""Local page helpers shared by screening providers and reference templates.

Pure functions over the file bytes: render pages, read the PDF text layer, locate label text and
list fonts. Nothing touches the network or the database.
"""

from __future__ import annotations

import io
import re
from typing import Any

from PIL import Image

PDF = "application/pdf"
IMAGE_TYPES = ("image/png", "image/jpeg")


def render_pages(
    data: bytes, content_type: str, max_pages: int = 1, scale: float = 1.5
) -> list[Image.Image]:
    """RGB images of the first pages (an image file is one page)."""
    if content_type in IMAGE_TYPES:
        from PIL import ImageOps

        with Image.open(io.BytesIO(data)) as img:
            return [ImageOps.exif_transpose(img).convert("RGB")]
    if content_type != PDF:
        return []
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        return [
            pdf[i].render(scale=scale).to_pil().convert("RGB")
            for i in range(min(len(pdf), max_pages))
        ]
    finally:
        pdf.close()


def text_layer(data: bytes, content_type: str, max_pages: int = 3) -> str:
    """Embedded text of a digital PDF ('' for images and scans)."""
    if content_type != PDF:
        return ""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data), strict=False)
    return "\n".join((p.extract_text() or "") for p in reader.pages[:max_pages])


def norm(text: str) -> str:
    """Case- and spacing-insensitive form used to look for labels and values."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def label_positions(data: bytes, content_type: str, labels: list[str]) -> dict[str, list[float]]:
    """Where each label first appears on page 1 of a digital PDF, as [x, y] fractions of the page
    (top-left origin). Labels that are not found are left out; images return {}."""
    if content_type != PDF or not labels:
        return {}
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    try:
        page = pdf[0]
        width, height = page.get_size()
        text = page.get_textpage()
        found: dict[str, list[float]] = {}
        for label in labels:
            search = text.search(label, match_case=False)
            hit = search.get_next()
            if hit is None:
                continue
            index, _count = hit
            left, _bottom, _right, top = text.get_charbox(index)
            found[label] = [round(left / width, 4), round(1 - top / height, 4)]
        return found
    finally:
        pdf.close()


def pdf_fonts(data: bytes, content_type: str) -> list[str]:
    """Base font names used on page 1 of a PDF, without subset prefixes (e.g. 'ABCDEF+')."""
    if content_type != PDF:
        return []
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data), strict=False)
    if not reader.pages:
        return []
    resources: Any = reader.pages[0].get("/Resources") or {}
    fonts: Any = resources.get("/Font") if hasattr(resources, "get") else None
    names = set()
    for ref in (fonts or {}).values():
        font = ref.get_object()
        base = str(font.get("/BaseFont", "")).lstrip("/")
        if base:
            names.add(base.split("+", 1)[-1])
    return sorted(names)


def suggested_labels(text: str, limit: int = 20) -> list[str]:
    """Printed field labels such as 'Employee Name:' found in a sample's text layer."""
    seen: list[str] = []
    for line in text.splitlines():
        m = re.match(r"\s*([A-Za-z][A-Za-z .()/'-]{1,40}?)\s*:", line)
        if m:
            label = m.group(1).strip()
            if label not in seen:
                seen.append(label)
        if len(seen) >= limit:
            break
    return seen
