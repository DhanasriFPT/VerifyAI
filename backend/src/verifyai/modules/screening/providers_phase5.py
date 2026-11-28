"""Phase 5 screening providers: local QR/barcode decoding and reference-template comparison.

Both are deterministic and local. Decoded addresses are never opened; templates are the
organisation's own samples. Neither returns an authenticity verdict.
"""

from __future__ import annotations

import io
from typing import Any

from PIL import Image

from verifyai.modules.screening import codes as qr
from verifyai.modules.screening import pages
from verifyai.modules.screening import template_compare as tc
from verifyai.modules.screening.domain import (
    Artifact,
    CheckResult,
    CheckStatus,
    DocumentAnalysisProvider,
    Finding,
    ScreeningInput,
    Severity,
    TemplateRef,
)
from verifyai.modules.screening.providers import _version
from verifyai.modules.screening.statements import QR_DECODED_STATEMENT

QR_PAGES = 3


class QRCodeProvider(DocumentAnalysisProvider):
    """Decodes QR codes and barcodes locally and checks the decoded values without using them."""

    name = "qr_barcode"
    TOOL = "zxing-cpp"
    LIMITS = (
        "Decoding reads what the code contains. No issuer, government or other service was "
        "contacted, and decoded addresses were not opened. Anyone can create a QR code, so a "
        "decoded value is not proof that a document is authentic."
    )

    def run(self, inp: ScreeningInput) -> CheckResult:
        version = qr.decoder_version()
        if version is None:
            return CheckResult(
                self.name,
                self.TOOL,
                "-",
                CheckStatus.NOT_AVAILABLE,
                "QR_DECODER_NOT_AVAILABLE",
                "The local QR/barcode decoder is not installed.",
            )
        imgs = pages.render_pages(inp.data, inp.content_type, max_pages=QR_PAGES, scale=2.0)
        if not imgs:
            return CheckResult(
                self.name,
                self.TOOL,
                version,
                CheckStatus.SKIPPED,
                "NOT_APPLICABLE",
                "Unsupported file type.",
            )
        found = qr.decode(imgs)
        if not found:
            return CheckResult(
                self.name,
                self.TOOL,
                version,
                CheckStatus.COMPLETED,
                "QR_NOT_FOUND",
                f"No readable QR code or barcode on the first {len(imgs)} page(s).",
                facts={"codes": [], "pages_examined": len(imgs)},
            )
        method = "Local QR/barcode decoding (zxing-cpp); structural checks only"
        findings: list[Finding] = []
        facts_codes: list[dict[str, Any]] = []
        for i, code in enumerate(found, start=1):
            kind = qr.data_type(code.text)
            url = qr.check_url(code.text)
            matches = qr.compare_fields(code.text, inp.fields)
            facts_codes.append(
                {
                    "format": code.format,
                    "page": code.page,
                    "box": code.box,
                    "data_type": kind,
                    "value": code.text,
                    "truncated": code.truncated,
                    "url": url.as_dict() if url else None,
                    "field_matches": matches,
                }
            )
            evidence: dict[str, Any] = {
                "format": code.format,
                "data_type": kind,
                "value": code.text,
            }
            if url:
                evidence["domain"] = url.domain
                evidence["address_structure"] = (
                    "no structural concerns (not opened)"
                    if url.structurally_safe
                    else "structural concerns found (not opened)"
                )
            compared = [m for m in matches if m["result"] != "NOT_COMPARED"]
            evidence["matches_document"] = (
                [
                    f"{m['field']}: {'same' if m['result'] == 'MATCH' else 'different'}"
                    for m in compared
                ]
                if compared
                else "no comparable values"
            )
            findings.append(
                Finding(
                    "QR_DECODED",
                    Severity.INFORMATIONAL,
                    f"{code.format} decoded (code {i})",
                    QR_DECODED_STATEMENT,
                    "Compare the decoded value with the printed document. "
                    "Do not open decoded links from this screen.",
                    method,
                    self.LIMITS,
                    evidence,
                    page=code.page,
                    region=code.box,
                )
            )
            if url and url.concerns:
                findings.append(
                    Finding(
                        "QR_URL_STRUCTURE_CONCERN",
                        Severity.LOW,
                        "Decoded address has unusual structure",
                        "The address in the code has features often used to disguise a "
                        "destination: " + " ".join(url.concerns),
                        "Do not open the address. If needed, confirm the issuer's official "
                        "address through an authorised channel.",
                        method,
                        self.LIMITS,
                        {"domain": url.domain, "concerns": url.concerns},
                        page=code.page,
                        region=code.box,
                    )
                )
            differing = [m for m in matches if m["result"] == "DIFFERENT"]
            if differing:
                findings.append(
                    Finding(
                        "QR_VALUE_DIFFERS_FROM_DOCUMENT",
                        Severity.MEDIUM,
                        "Code contents differ from the document",
                        "Values carried in the code do not match the values read from the "
                        "document: "
                        + "; ".join(
                            f"{m['field']}: code '{m['qr_value']}', "
                            f"document '{m['document_value']}'"
                            for m in differing
                        )
                        + ".",
                        "Compare the printed values and the code with the original; ask the "
                        "candidate or issuer through an authorised channel.",
                        method,
                        self.LIMITS,
                        {"differences": differing},
                        page=code.page,
                        region=code.box,
                    )
                )
        any_diff = any(f.code == "QR_VALUE_DIFFERS_FROM_DOCUMENT" for f in findings)
        return CheckResult(
            self.name,
            self.TOOL,
            version,
            CheckStatus.COMPLETED,
            "QR_VALUES_DIFFER" if any_diff else "QR_DECODED",
            f"{len(found)} code(s) decoded. {QR_DECODED_STATEMENT}",
            findings=findings,
            facts={
                "codes": facts_codes,
                "pages_examined": len(imgs),
                "statement": QR_DECODED_STATEMENT,
            },
        )


def _issuer_applies(t: TemplateRef, text: str, fields: dict[str, str]) -> bool | None:
    """True/False when the issuer can be checked against the document, None when it cannot."""
    if not t.issuer_name:
        return None
    issuer = pages.norm(t.issuer_name)
    sources = [text] + [fields.get(k, "") for k in ("employerName", "institution", "university")]
    sources = [pages.norm(s) for s in sources if s]
    if not sources:
        return None
    return any(issuer in s or (len(s) >= 4 and s in issuer) for s in sources)


class TemplateComparisonProvider(DocumentAnalysisProvider):
    """Compares page 1 with the organisation's internal reference template for the type."""

    name = "template_comparison"
    TOOL = "VerifyAI template comparison (NumPy, Pillow)"
    LIMITS = (
        "Compares layout areas, printed labels, code position and fonts with an internal "
        "reference sample. Issuers change layouts between versions, offices and print runs, so a "
        "difference does not show that a document was altered, and consistency does not show "
        "that it is authentic. Handwriting, stamps and values are not compared for content."
    )

    def run(self, inp: ScreeningInput) -> CheckResult:
        version = f"numpy {_version('numpy')}"
        if not inp.templates:
            return CheckResult(
                self.name,
                self.TOOL,
                version,
                CheckStatus.SKIPPED,
                "NO_REFERENCE_TEMPLATE",
                "No internal reference template exists for this document type.",
            )
        imgs = pages.render_pages(inp.data, inp.content_type, max_pages=1, scale=1.5)
        if not imgs:
            return CheckResult(
                self.name,
                self.TOOL,
                version,
                CheckStatus.SKIPPED,
                "NOT_APPLICABLE",
                "Unsupported file type.",
            )
        page = imgs[0]
        text = pages.text_layer(inp.data, inp.content_type, max_pages=1)
        candidates: list[tuple[float, bool | None, TemplateRef, Image.Image]] = []
        for t in inp.templates:
            applies = _issuer_applies(t, text, inp.fields)
            if applies is False:
                continue
            ref = Image.open(io.BytesIO(t.image)).convert("RGB")
            scaled = page.resize(ref.size, Image.Resampling.BOX)
            candidates.append((tc.layout_similarity(scaled, ref), applies, t, ref))
        if not candidates:
            return CheckResult(
                self.name,
                self.TOOL,
                version,
                CheckStatus.COMPLETED,
                "TEMPLATE_NOT_APPLICABLE",
                "The document names a different issuer than the reference templates, so no "
                "comparison was made. This is not an indicator.",
                facts={"templates_considered": len(inp.templates)},
            )
        score, applies, tmpl, ref = max(candidates, key=lambda c: c[0])
        tfacts = {"id": tmpl.id, "name": tmpl.name, "version_no": tmpl.version_no}
        if score < tc.LAYOUT_MIN and applies is not True:
            return CheckResult(
                self.name,
                self.TOOL,
                version,
                CheckStatus.COMPLETED,
                "TEMPLATE_NOT_APPLICABLE",
                "The layout does not resemble any reference template for this type (for "
                "example, a different issuer). No comparison was made; this is not an indicator.",
                facts={"templates_considered": len(inp.templates), "best_layout_similarity": score},
            )
        found_codes = []
        if any(r.get("kind") == "QR_CODE" for r in tmpl.regions) and qr.decoder_version():
            found_codes = qr.decode([page])
        labels = list(tmpl.expected_labels)
        result = tc.compare(
            page,
            ref,
            list(tmpl.regions),
            codes=found_codes,
            text=text,
            expected_labels=labels,
            ref_label_positions=tmpl.label_positions,
            doc_label_positions=pages.label_positions(inp.data, inp.content_type, labels),
            ref_fonts=list(tmpl.fonts),
            doc_fonts=pages.pdf_fonts(inp.data, inp.content_type),
        )
        method = (
            f"Comparison with internal reference template '{tmpl.name}' (version {tmpl.version_no})"
        )
        findings: list[Finding] = []
        if applies is True and score < tc.LAYOUT_MIN:
            findings.append(
                Finding(
                    "TEMPLATE_LAYOUT_DIFFERENT",
                    Severity.LOW,
                    "Overall layout differs from the reference",
                    "The document names the template's issuer, but its overall layout is "
                    "different from the reference sample. The issuer may use another layout.",
                    "Compare the document with the reference sample; ask whether the issuer "
                    "uses more than one layout.",
                    method,
                    self.LIMITS,
                    {"layout_similarity": score, "template": tmpl.name},
                )
            )
        for r in result.regions:
            if r.result != "DIFFERENT":
                continue
            findings.append(
                Finding(
                    "TEMPLATE_REGION_DIFFERENT",
                    Severity.LOW,
                    f"{r.label}: differs from the reference",
                    r.note,
                    "Look at this area on the original and on the reference sample.",
                    method,
                    self.LIMITS,
                    {
                        "area": r.label,
                        "kind": r.kind,
                        "template": tmpl.name,
                        "found_at": r.found_at,
                    },
                    page=1,
                    region=r.box,
                )
            )
        missing = [r for r in result.labels if r.result == "DIFFERENT"]
        if missing:
            findings.append(
                Finding(
                    "TEMPLATE_LABELS_DIFFERENT",
                    Severity.LOW,
                    "Printed labels differ from the reference",
                    "; ".join(f"'{r.label}': {r.note.lower()}" for r in missing),
                    "Compare the wording of the document with the reference sample.",
                    method,
                    self.LIMITS,
                    {"labels": [r.label for r in missing], "template": tmpl.name},
                )
            )
        if result.fonts and result.fonts.result == "DIFFERENT":
            findings.append(
                Finding(
                    "TEMPLATE_FONTS_DIFFERENT",
                    Severity.INFORMATIONAL,
                    "Fonts differ from the reference",
                    result.fonts.note,
                    "No action needed on its own; software and printer changes alter fonts.",
                    method,
                    self.LIMITS,
                    {"template": tmpl.name},
                )
            )
        if result.page_proportions_differ:
            findings.append(
                Finding(
                    "TEMPLATE_PAGE_SIZE_DIFFERENT",
                    Severity.INFORMATIONAL,
                    "Page proportions differ from the reference",
                    "The page has different proportions from the reference sample (for example "
                    "a photo or a different paper size); areas were compared after scaling.",
                    "No action needed on its own.",
                    method,
                    self.LIMITS,
                    {"template": tmpl.name},
                )
            )
        items = result.items()
        counts = {
            k: sum(1 for i in items if i.result == k)
            for k in ("MATCHING", "DIFFERENT", "UNSUPPORTED")
        }
        differs = any(f.severity != Severity.INFORMATIONAL for f in findings)
        artifacts = [
            Artifact("template-page-1", "TEMPLATE_OVERLAY", 1, tc.overlay(page, ref.size, result))
        ]
        return CheckResult(
            self.name,
            self.TOOL,
            version,
            CheckStatus.COMPLETED,
            "TEMPLATE_DIFFERENCES_FOUND" if differs else "TEMPLATE_CONSISTENT",
            f"Compared with '{tmpl.name}' (version {tmpl.version_no}): {counts['MATCHING']} "
            f"matching, {counts['DIFFERENT']} different, {counts['UNSUPPORTED']} not comparable.",
            findings=findings,
            artifacts=artifacts,
            facts={
                "template": tfacts,
                "layout_similarity": score,
                "issuer_named": applies,
                "regions": [r.as_dict() for r in result.regions],
                "labels": [r.as_dict() for r in result.labels],
                "fonts": result.fonts.as_dict() if result.fonts else None,
                "counts": counts,
            },
        )
