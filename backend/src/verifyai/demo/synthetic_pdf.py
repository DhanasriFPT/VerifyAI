"""Minimal, valid text PDFs for synthetic demo documents.

Every page carries the banner ``DEMO / SYNTHETIC DOCUMENT`` at the top and the bottom so a demo
document can never be mistaken for a real one. No real people, organisations or identifiers.

Optional ``info`` adds a document-information dictionary (Producer, Creator, CreationDate,
ModDate) and ``revisions`` appends incremental updates, so the screening checks can be
demonstrated and tested with synthetic files.
"""

from __future__ import annotations

BANNER = "DEMO / SYNTHETIC DOCUMENT"
FOOTER = "DEMO / SYNTHETIC DOCUMENT - generated for VerifyAI demonstrations only"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _info_dict(info: dict[str, str]) -> str:
    return "<<" + "".join(f"/{k} ({_escape(v)})" for k, v in info.items()) + ">>"


def synthetic_pdf(
    pages: list[list[str]],
    font_size: int = 11,
    info: dict[str, str] | None = None,
    revisions: int = 1,
) -> bytes:
    """One positioned text line per entry; one list per page. Banner on every page."""
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(len(pages)))
    objects = [
        "<</Type/Catalog/Pages 2 0 R>>",
        f"<</Type/Pages/Kids[{kids}]/Count {len(pages)}>>",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
        "<</Type/Font/Subtype/Type1/BaseFont/Helvetica-Bold/Encoding/WinAnsiEncoding>>",
    ]
    for i, lines in enumerate(pages):
        body = [f"BT /F2 14 Tf 0.75 0 0 rg 72 760 Td ({_escape(BANNER)}) Tj ET"]
        for n, line in enumerate(lines):
            y = 730 - n * (font_size + 6)
            body.append(f"BT /F1 {font_size} Tf 0 0 0 rg 72 {y} Td ({_escape(line)}) Tj ET")
        body.append(f"BT /F2 9 Tf 0.75 0 0 rg 72 40 Td ({_escape(FOOTER)}) Tj ET")
        stream = "\n".join(body)
        objects.append(
            "<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
            f"/Resources<</Font<</F1 3 0 R/F2 4 0 R>>>>/Contents {6 + 2 * i} 0 R>>"
        )
        objects.append(f"<</Length {len(stream.encode('latin-1'))}>>stream\n{stream}\nendstream")
    info_ref = ""
    if info:
        objects.append(_info_dict(info))
        info_ref = f"/Info {len(objects)} 0 R"
    out = "%PDF-1.4\n"
    offsets = []
    for n, obj in enumerate(objects, start=1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{n} 0 obj{obj}endobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer<</Size {len(objects) + 1}/Root 1 0 R{info_ref}>>\nstartxref\n{xref}\n%%EOF\n"
    # Incremental updates: each one re-saves the information dictionary as a new object.
    size, prev = len(objects) + 1, xref
    for _ in range(1, revisions):
        updated = {**(info or {}), "ModDate": (info or {}).get("ModDate", "D:20250101000000Z")}
        obj_no = size
        offset = len(out.encode("latin-1"))
        out += f"{obj_no} 0 obj{_info_dict(updated)}endobj\n"
        xref_at = len(out.encode("latin-1"))
        out += f"xref\n{obj_no} 1\n{offset:010d} 00000 n \n"
        out += (
            f"trailer<</Size {obj_no + 1}/Root 1 0 R/Info {obj_no} 0 R/Prev {prev}>>\n"
            f"startxref\n{xref_at}\n%%EOF\n"
        )
        size, prev = obj_no + 1, xref_at
    return out.encode("latin-1")
