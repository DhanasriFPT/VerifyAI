"""Write the synthetic demo documents to a folder, for uploading by hand during a demo.

Each candidate gets a sub-folder with the files (digital PDFs, phone photos, scans and image-only
PDFs) and a README listing exactly what to enter in the candidate portal so the comparison gives
the expected outcome. Everything is synthetic and marked "DEMO / SYNTHETIC DOCUMENT".
"""

from __future__ import annotations

import re
from pathlib import Path

from verifyai.demo.scenarios import SCENARIOS, Scenario

_FORMATS = {
    "image/png": "image (phone photo) - read with OCR",
    "image/jpeg": "image (scan) - read with OCR",
}


def _describe(s: Scenario) -> str:
    lines = [
        f"Candidate {s.key}: {s.candidate_name} (synthetic demo data)",
        "",
        "Enter in the candidate portal:",
        f"  Full name ............ {s.candidate_name}",
        "  Date of birth ........ 1995-04-12",
        f"  Employer ............. {s.employer}",
        f"  Employee ID .......... {s.employee_id}",
        f"  Designation .......... {s.designation}",
        f"  Start date ........... {s.start}",
        f"  End date ............. {s.end}",
        "  Institution .......... Demo Institute of Technology",
        "  University ........... Demo State University",
        "  Degree ............... B.Tech",
        "  Specialization ....... Computer Science",
        f"  Graduation year ...... {s.graduation_year}",
        "",
        "HR: select these documents as required evidence:",
        *(f"  - {t}" for t in s.required_types),
        "",
        "Upload:",
    ]
    for f in s.documents:
        kind = _FORMATS.get(f.content_type)
        if kind is None:
            kind = (
                "PDF (text layer)"
                if b"/Font" in f.data
                else "PDF, scanned (no text layer) - read with OCR"
            )
        lines.append(f"  {f.filename:<36} as {f.document_type:<20} {kind}")
    lines += ["", f"Expected preliminary outcome: {s.expected_outcome}"]
    if s.expected_codes:
        lines.append("Expected findings include: " + ", ".join(sorted(s.expected_codes)))
    return "\n".join(lines) + "\n"


def export_demo_documents(out_dir: Path) -> list[Path]:
    written: list[Path] = []
    for s in SCENARIOS:
        slug = re.sub(r"[^a-z0-9]+", "-", f"candidate-{s.key}-{s.candidate_name}".lower()).strip(
            "-"
        )
        folder = out_dir / slug
        folder.mkdir(parents=True, exist_ok=True)
        for f in s.documents:
            path = folder / f.filename
            path.write_bytes(f.data)
            written.append(path)
        readme = folder / "README.txt"
        readme.write_text(_describe(s), encoding="utf-8")
        written.append(readme)
    return written
