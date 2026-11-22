"""Image OCR (RapidOCR, local): line grouping, photos, scans, scanned PDFs, failure handling, and
the full document-intelligence path on a photographed letter."""

from __future__ import annotations

import io
import re
from typing import Any

import pytest
from PIL import Image

from tests import files
from verifyai.ai.gateway import AIGateway
from verifyai.ai.mock import MockAIProvider
from verifyai.demo.synthetic_image import render, to_jpeg, to_png, to_scanned_pdf
from verifyai.modules.cases.domain import EvidenceType
from verifyai.modules.intelligence import ocr as ocr_module
from verifyai.modules.intelligence.analysis import DocumentAnalyzer
from verifyai.modules.intelligence.domain import DocumentClass, DocumentQuality
from verifyai.modules.intelligence.mock_handlers import register_mock_handlers
from verifyai.modules.intelligence.ocr import (
    CompositeOcrEngine,
    OcrStatus,
    RapidOcrEngine,
    TextBox,
    build_image_ocr,
    group_lines,
)

LETTER = [
    "Northwind Analytics Pvt Ltd", "Date: 20 March 2025", "Experience Certificate",
    "Employee Name: Divya Krishnan", "Employee ID: NW-4410", "Designation: Data Analyst",
    "Date of Joining: 02-08-2021", "Last Working Day: 31-03-2025",
]  # fmt: skip


@pytest.fixture(scope="module")
def engine() -> RapidOcrEngine:
    return RapidOcrEngine()  # model loads once for the module


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


# --- line grouping (pure) --------------------------------------------------------------------


def box(x0: float, y0: float, x1: float, y1: float, text: str, score: float = 0.9) -> TextBox:
    return TextBox(((x0, y0), (x1, y0), (x1, y1), (x0, y1)), text, score)


def test_regions_on_one_row_merge_left_to_right() -> None:
    lines = group_lines(
        [box(600, 102, 900, 138, "QA Engineer", 1.0), box(100, 100, 320, 140, "Designation:", 0.8),
         box(100, 200, 500, 240, "Date of Joining: 01-06-2022")],
        width=1000, height=1000,
    )  # fmt: skip
    assert [ln.text for ln in lines] == ["Designation: QA Engineer", "Date of Joining: 01-06-2022"]
    first = lines[0]
    # character-weighted confidence: 12 chars at 0.8, 11 chars at 1.0
    assert first.confidence == pytest.approx((12 * 0.8 + 11 * 1.0) / 23, abs=0.001)
    assert first.bbox is not None and (first.bbox.x, first.bbox.width) == (0.1, 0.8)


def test_rows_are_ordered_top_to_bottom_and_blank_regions_dropped() -> None:
    lines = group_lines(
        [box(0, 500, 100, 530, "second"), box(0, 50, 100, 80, "first"), box(0, 900, 50, 930, " ")],
        width=200, height=1000,
    )  # fmt: skip
    assert [ln.text for ln in lines] == ["first", "second"]


# --- real OCR ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "make"),
    [("phone photo (png, tilted, noisy)", lambda: (to_png(render(LETTER, tilt=1.2, noise=4000)),
                                                   "image/png")),
     ("flatbed scan (jpeg)", lambda: (to_jpeg(render(LETTER, noise=2500)), "image/jpeg"))],
)  # fmt: skip
def test_images_are_read(engine: RapidOcrEngine, label: str, make: Any) -> None:
    data, mime = make()
    result = CompositeOcrEngine(image=engine).read(data, mime)
    assert result.status == OcrStatus.OK and result.engine.startswith("rapidocr/"), label
    text = squash(result.pages[0].text)
    for line in LETTER:
        assert line in text, (label, line)
    assert result.confidence > 0.9 and result.language == "en"
    assert all(ln.bbox is not None for ln in result.pages[0].lines)


def test_scanned_pdf_without_text_layer_is_rendered_and_read(engine: RapidOcrEngine) -> None:
    data = to_scanned_pdf([render(LETTER[:4]), render(LETTER[4:])])
    result = CompositeOcrEngine(image=engine).read(data, "application/pdf")
    assert result.status == OcrStatus.OK and result.engine.startswith("pdf-render+rapidocr/")
    assert [p.page_no for p in result.pages] == [1, 2]
    assert "Employee Name: Divya Krishnan" in squash(result.pages[0].text)
    assert "Designation: Data Analyst" in squash(result.pages[1].text)
    assert any("rendered" in n for n in result.notes)


def test_text_pdf_still_uses_its_text_layer(engine: RapidOcrEngine) -> None:
    data = files.text_pdf([LETTER])
    result = CompositeOcrEngine(image=engine).read(data, "application/pdf")
    assert result.engine == "pdf-text-layer/pypdf" and result.status == OcrStatus.OK


def test_blank_image_has_no_text(engine: RapidOcrEngine) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), "white").save(buf, format="PNG")
    assert engine.read(buf.getvalue(), "image/png").status == OcrStatus.NO_TEXT


def test_undecodable_image_fails_without_guessing(engine: RapidOcrEngine) -> None:
    result = engine.read(files.jpeg(), "image/jpeg")
    assert (result.status, result.pages) == (OcrStatus.FAILED, ())
    assert result.error == "image could not be decoded"


def test_oversized_image_is_refused(engine: RapidOcrEngine, monkeypatch: Any) -> None:
    monkeypatch.setattr(ocr_module, "MAX_IMAGE_PIXELS", 10_000)
    result = engine.read(to_png(render(["Big page"])), "image/png")
    assert (result.status, result.error) == (OcrStatus.FAILED, "image is too large to read")


def test_ocr_can_be_switched_off() -> None:
    result = CompositeOcrEngine(image=build_image_ocr("none")).read(files.png(), "image/png")
    assert result.status == OcrStatus.UNSUPPORTED


# --- full document intelligence on a photographed letter ----------------------------------------


def test_photographed_letter_is_classified_and_extracted(engine: RapidOcrEngine) -> None:
    provider = MockAIProvider()
    register_mock_handlers(provider)
    analyzer = DocumentAnalyzer(AIGateway(provider), CompositeOcrEngine(image=engine))
    photo = to_png(render(LETTER, tilt=1.2, noise=4000))
    r = analyzer.analyze(photo, "image/png", EvidenceType.EXPERIENCE_LETTER)
    assert (r.quality, r.classified_type) == (DocumentQuality.READABLE,
                                              DocumentClass.EXPERIENCE_LETTER)  # fmt: skip
    fields = {f.name: f for f in r.fields}
    assert fields["candidateName"].value == "Divya Krishnan"
    assert fields["designation"].value == "Data Analyst"
    assert fields["employeeId"].value == "NW-4410"
    assert fields["startDate"].normalized_value == "2021-08-02"
    assert fields["endDate"].normalized_value == "2025-03-31"
    assert fields["designation"].page == 1 and fields["designation"].bounding_box
    assert r.ocr.engine.startswith("rapidocr/")
