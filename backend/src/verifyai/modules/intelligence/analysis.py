"""Analysis of one document version: OCR -> quality -> classification -> field extraction.

This module has no database access, so the same code path runs in the pipeline and in the AI
evaluation suite. Deterministic safeguards wrap every AI step:

* identifiers (12-digit UAN/Aadhaar, PAN) are masked before any text reaches the AI provider;
* a document with no usable text is UNREADABLE whatever the AI says, and is not classified or
  extracted;
* every extracted value must be *grounded*: its evidence text must occur on the stated page and
  contain the value. Ungrounded values are discarded (null) - values are never invented;
* every expected field is returned, with null when it was not found;
* if an AI step fails, the analysis continues with safe defaults and is marked for review.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any

from verifyai.ai.base import AIError, AIRequest, AITask, wrap_untrusted
from verifyai.ai.gateway import AIGateway
from verifyai.core.masking import mask_identifiers
from verifyai.modules.cases.domain import EvidenceType
from verifyai.modules.intelligence import prompts
from verifyai.modules.intelligence.domain import (
    EVIDENCE_TO_CLASS,
    FIELD_SETS,
    AnalysisStatus,
    DocumentClass,
    DocumentQuality,
    FieldKind,
    FieldSpec,
)
from verifyai.modules.intelligence.mock_handlers import page_marker
from verifyai.modules.intelligence.normalize import normalize, normalize_masked
from verifyai.modules.intelligence.ocr import OcrEngine, OcrPage, OcrResult, OcrStatus

MIN_TEXT_CHARS = 40
MIN_CLASSIFICATION_CONFIDENCE = 0.6
LOW_SOURCE_CONFIDENCE = 0.75
QUALITY_CONFIDENCE_FACTOR = {
    DocumentQuality.READABLE: 1.0,
    DocumentQuality.INCOMPLETE: 0.9,
    DocumentQuality.LOW_QUALITY: 0.75,
    DocumentQuality.UNREADABLE: 0.0,
}


@dataclass
class FieldResult:
    name: str
    label: str
    kind: FieldKind
    value: str | None
    normalized_value: str | None
    confidence: float
    page: int | None
    evidence_text: str | None
    bounding_box: dict[str, float] | None
    model_version: str
    flags: list[str] = field(default_factory=list)


@dataclass
class AnalysisResult:
    status: AnalysisStatus
    ocr: OcrResult
    quality: DocumentQuality
    quality_confidence: float
    quality_reasons: list[str]
    quality_summary: str
    classified_type: DocumentClass
    classification_confidence: float
    classification_rationale: str
    extraction_type: DocumentClass | None
    fields: list[FieldResult]
    provider: str
    model_id: str
    prompt_versions: dict[str, str]
    input_digests: dict[str, str]
    raw_outputs: dict[str, Any]
    errors: list[dict[str, str]]


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def _mask_deep(value: Any) -> Any:
    if isinstance(value, str):
        return mask_identifiers(value)
    if isinstance(value, list):
        return [_mask_deep(v) for v in value]
    if isinstance(value, dict):
        return {k: _mask_deep(v) for k, v in value.items()}
    return value


class DocumentAnalyzer:
    def __init__(self, gateway: AIGateway, ocr: OcrEngine) -> None:
        self.gateway = gateway
        self.ocr = ocr

    # -- helpers ------------------------------------------------------------------------------

    def _request(
        self, task: AITask, version: str, instructions: str, nonce: str, pages: dict[int, str],
        structured: dict[str, Any],
    ) -> AIRequest:  # fmt: skip
        body = "\n".join(f"{page_marker(n, nonce)}\n{text}" for n, text in sorted(pages.items()))
        return AIRequest(
            task=task,
            prompt_version=version,
            instructions=instructions,
            structured_input={"nonce": nonce, **structured},
            untrusted_content=wrap_untrusted(body),
        )

    @staticmethod
    def _signals(ocr: OcrResult) -> dict[str, Any]:
        return {
            "ocr_status": ocr.status.value,
            "text_chars": ocr.text_chars,
            "text_confidence": ocr.confidence,
            "page_count": len(ocr.pages),
        }

    # -- main ---------------------------------------------------------------------------------

    def analyze(self, data: bytes, content_type: str, declared: EvidenceType) -> AnalysisResult:
        provider = self.gateway.provider
        ocr = self.ocr.read(data, content_type)
        masked_pages = {p.page_no: mask_identifiers(p.text) for p in ocr.pages if p.lines}
        nonce = secrets.token_hex(8)
        errors: list[dict[str, str]] = []
        raw: dict[str, Any] = {}
        digests: dict[str, str] = {}
        versions = {
            "quality": prompts.QUALITY_PROMPT_VERSION,
            "classification": prompts.CLASSIFY_PROMPT_VERSION,
            "extraction": prompts.EXTRACT_PROMPT_VERSION,
        }
        signals = self._signals(ocr)
        no_text = ocr.status != OcrStatus.OK or ocr.text_chars < MIN_TEXT_CHARS

        # 1. Quality
        quality, q_conf, q_reasons, q_summary = self._quality(
            masked_pages, nonce, signals, no_text, raw, digests, errors
        )

        # 2. Classification (skipped when nothing could be read)
        if quality == DocumentQuality.UNREADABLE:
            cls, c_conf = DocumentClass.UNKNOWN, 0.0
            rationale = "Not classified because no usable text could be read."
        else:
            cls, c_conf, rationale = self._classify(masked_pages, nonce, raw, digests, errors)

        # 3. Extraction
        declared_cls = EVIDENCE_TO_CLASS[declared]
        use_cls = (
            cls if (FIELD_SETS[cls] and c_conf >= MIN_CLASSIFICATION_CONFIDENCE) else declared_cls
        )
        specs = FIELD_SETS[use_cls]
        model_version = f"{provider.name}:{provider.model_id}/{prompts.EXTRACT_PROMPT_VERSION}"
        if quality == DocumentQuality.UNREADABLE:
            fields = [self._null(s, model_version, "not_extracted_unreadable") for s in specs]
        elif not specs:
            fields = []
        else:
            fields = self._extract(
                specs, use_cls, ocr, masked_pages, nonce, quality, model_version, raw, digests,
                errors,
            )  # fmt: skip

        status = AnalysisStatus.COMPLETED_WITH_ERRORS if errors else AnalysisStatus.COMPLETED
        return AnalysisResult(
            status=status,
            ocr=ocr,
            quality=quality,
            quality_confidence=q_conf,
            quality_reasons=q_reasons,
            quality_summary=q_summary,
            classified_type=cls,
            classification_confidence=c_conf,
            classification_rationale=rationale,
            extraction_type=use_cls if specs else None,
            fields=fields,
            provider=provider.name,
            model_id=provider.model_id,
            prompt_versions=versions,
            input_digests=digests,
            raw_outputs=_mask_deep(raw),
            errors=errors,
        )

    # -- stages -------------------------------------------------------------------------------

    def _quality(
        self, pages: dict[int, str], nonce: str, signals: dict[str, Any], no_text: bool,
        raw: dict[str, Any], digests: dict[str, str], errors: list[dict[str, str]],
    ) -> tuple[DocumentQuality, float, list[str], str]:  # fmt: skip
        req = self._request(
            AITask.ASSESS_QUALITY, prompts.QUALITY_PROMPT_VERSION, prompts.QUALITY_INSTRUCTIONS,
            nonce, pages, {"signals": signals},
        )  # fmt: skip
        try:
            res = self.gateway.run(req, prompts.QualityOutput, prose_fields=("summary",))
        except AIError as exc:
            errors.append({"stage": "quality", "error": type(exc).__name__})
            if no_text:
                return DocumentQuality.UNREADABLE, 0.9, ["NO_TEXT"], "No usable text could be read."
            low = float(signals["text_confidence"]) < 0.75
            return (
                DocumentQuality.LOW_QUALITY if low else DocumentQuality.READABLE,
                0.5,
                ["LOW_TEXT_CONFIDENCE"] if low else [],
                "Automated quality assessment was unavailable; assessed from text signals only.",
            )
        raw["quality"] = res.response.output
        digests["quality"] = res.response.input_sha256
        out = res.value
        if no_text and out.quality != DocumentQuality.UNREADABLE:
            # Deterministic guard: without usable text the document cannot be READABLE.
            return DocumentQuality.UNREADABLE, 0.95, ["NO_TEXT"], "No usable text could be read."
        return out.quality, out.confidence, list(out.reasons), out.summary

    def _classify(
        self, pages: dict[int, str], nonce: str, raw: dict[str, Any], digests: dict[str, str],
        errors: list[dict[str, str]],
    ) -> tuple[DocumentClass, float, str]:  # fmt: skip
        req = self._request(
            AITask.CLASSIFY_DOCUMENT, prompts.CLASSIFY_PROMPT_VERSION,
            prompts.CLASSIFY_INSTRUCTIONS, nonce, pages,
            {"classes": [c.value for c in DocumentClass]},
        )  # fmt: skip
        try:
            res = self.gateway.run(req, prompts.ClassificationOutput, prose_fields=("rationale",))
        except AIError as exc:
            errors.append({"stage": "classification", "error": type(exc).__name__})
            return DocumentClass.UNKNOWN, 0.0, "Automated classification was unavailable."
        raw["classification"] = res.response.output
        digests["classification"] = res.response.input_sha256
        return res.value.document_class, res.value.confidence, res.value.rationale

    @staticmethod
    def _null(spec: FieldSpec, model_version: str, *flags: str) -> FieldResult:
        return FieldResult(
            name=spec.name, label=spec.label, kind=spec.kind, value=None, normalized_value=None,
            confidence=0.0, page=None, evidence_text=None, bounding_box=None,
            model_version=model_version, flags=list(flags),
        )  # fmt: skip

    def _extract(
        self, specs: tuple[FieldSpec, ...], cls: DocumentClass, ocr: OcrResult,
        pages: dict[int, str], nonce: str, quality: DocumentQuality, model_version: str,
        raw: dict[str, Any], digests: dict[str, str], errors: list[dict[str, str]],
    ) -> list[FieldResult]:  # fmt: skip
        req = self._request(
            AITask.EXTRACT_FIELDS, prompts.EXTRACT_PROMPT_VERSION, prompts.EXTRACT_INSTRUCTIONS,
            nonce, pages,
            {"document_class": cls.value, "fields": [s.name for s in specs],
             "field_labels": {s.name: s.label for s in specs}},
        )  # fmt: skip
        try:
            res = self.gateway.run(req, prompts.ExtractionOutput)
        except AIError as exc:
            errors.append({"stage": "extraction", "error": type(exc).__name__})
            return [self._null(s, model_version, "extraction_unavailable") for s in specs]
        raw["extraction"] = res.response.output
        digests["extraction"] = res.response.input_sha256
        by_name: dict[str, prompts.ExtractedFieldOutput] = {}
        for f in res.value.fields:
            by_name.setdefault(f.field_name, f)  # unknown names are ignored below
        ocr_pages = {p.page_no: p for p in ocr.pages}
        return [
            self._ground(s, by_name.get(s.name), pages, ocr_pages, quality, model_version)
            for s in specs
        ]

    def _ground(
        self, spec: FieldSpec, out: prompts.ExtractedFieldOutput | None, pages: dict[int, str],
        ocr_pages: dict[int, OcrPage], quality: DocumentQuality, model_version: str,
    ) -> FieldResult:  # fmt: skip
        if out is None:
            return self._null(spec, model_version, "not_returned")
        if out.value is None or not out.value.strip():
            return self._null(spec, model_version)
        page_text = pages.get(out.page or 0)
        evidence = (out.evidence_text or "").strip()
        if not page_text or not evidence or _squash(evidence) not in _squash(page_text):
            return self._null(spec, model_version, "ungrounded_value_discarded")
        value = " ".join(out.value.split())
        if _squash(value) not in _squash(evidence):
            return self._null(spec, model_version, "value_not_in_evidence")

        evidence = mask_identifiers(evidence)
        if spec.kind == FieldKind.MASKED_IDENTIFIER:
            masked = normalize_masked(value)
            if masked is None:
                return self._null(spec, model_version, "value_not_in_evidence")
            evidence = evidence.replace(value, masked)
            value = masked

        bbox, line_conf = None, None
        page = ocr_pages.get(out.page or 0)
        if page is not None:
            target = _squash(mask_identifiers(out.evidence_text or ""))
            for line in page.lines:
                if target and target in _squash(mask_identifiers(line.text)):
                    bbox = line.bbox.as_dict() if line.bbox else None
                    line_conf = line.confidence
                    break
            if line_conf is None:
                line_conf = page.confidence
        confidence = out.confidence * (line_conf or 0.0) * QUALITY_CONFIDENCE_FACTOR[quality]
        normalized = normalize(spec.kind, value)
        flags = [] if normalized is not None else ["not_normalizable"]
        if (line_conf or 0.0) < LOW_SOURCE_CONFIDENCE:
            flags.append("low_source_text_confidence")  # e.g. garbled characters: check carefully
        return FieldResult(
            name=spec.name, label=spec.label, kind=spec.kind, value=value,
            normalized_value=normalized, confidence=round(min(max(confidence, 0.0), 1.0), 3),
            page=out.page, evidence_text=evidence, bounding_box=bbox,
            model_version=model_version, flags=flags,
        )  # fmt: skip
