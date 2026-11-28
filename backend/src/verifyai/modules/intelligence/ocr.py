"""Text extraction ("OCR") behind a provider-neutral interface.

* PDFs with a text layer are read with pypdf: full text per page, one bounding box per line
  (normalised 0..1, origin top-left), a per-line text confidence and the detected language.
* Images (PNG/JPEG photos and scans) are read with RapidOCR (PaddleOCR models on ONNX Runtime,
  running locally - documents never leave the server). Text regions are merged into lines with
  a box, a recognition confidence and the detected language.
* Scanned PDFs (no usable text layer) are rendered page by page and read the same way.
* With ``VERIFYAI_IMAGE_OCR=none`` images are reported as ``UNSUPPORTED``. Text is never guessed:
  an image without recognisable text is ``NO_TEXT``, an undecodable one ``FAILED``.

Text confidence for a text layer reflects how clean the text is (garbled tokens lower it); the
characters themselves come straight from the file.
"""

from __future__ import annotations

import io
import logging
import re
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

logger = logging.getLogger("verifyai.ocr")

MAX_PAGES = 50
MAX_PAGE_CHARS = 20_000


class OcrStatus(StrEnum):
    OK = "OK"
    NO_TEXT = "NO_TEXT"  # the file has no readable text (e.g. a scan without a text layer)
    UNSUPPORTED = "UNSUPPORTED"  # no engine for this content type
    FAILED = "FAILED"  # the file could not be parsed


@dataclass(frozen=True)
class BoundingBox:
    x: float
    y: float
    width: float
    height: float

    def as_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "width": self.width, "height": self.height}


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: float
    bbox: BoundingBox | None = None


@dataclass(frozen=True)
class OcrPage:
    page_no: int
    lines: tuple[OcrLine, ...]
    language: str
    confidence: float
    width: float | None = None
    height: float | None = None

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


@dataclass(frozen=True)
class OcrResult:
    engine: str
    status: OcrStatus
    pages: tuple[OcrPage, ...] = ()
    error: str | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def text_chars(self) -> int:
        return sum(len(re.sub(r"\s", "", p.text)) for p in self.pages)

    @property
    def confidence(self) -> float:
        weights = [(p.confidence, max(len(p.text), 1)) for p in self.pages if p.lines]
        total = sum(w for _, w in weights)
        return round(sum(c * w for c, w in weights) / total, 3) if total else 0.0

    @property
    def language(self) -> str:
        langs = [p.language for p in self.pages if p.language != "und"]
        return max(set(langs), key=langs.count) if langs else "und"


# --- text heuristics -------------------------------------------------------------------------

_SCRIPTS = (
    ("hi", re.compile(r"[ऀ-ॿ]")),  # Devanagari (Hindi, Marathi, ...)
    ("ta", re.compile(r"[஀-௿]")),
    ("te", re.compile(r"[ఀ-౿]")),
    ("kn", re.compile(r"[ಀ-೿]")),
    ("bn", re.compile(r"[ঀ-৿]")),
    ("en", re.compile(r"[A-Za-z]")),  # Latin script; English assumed
)
_EMAIL = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")
_NOISY = re.compile(r"[a-z][0-9]|[0-9][a-z]|[#@!$%^*~|<>{}\[\]\\]")


def detect_language(text: str) -> str:
    """Dominant script as an ISO 639-1 code ("und" when there are no letters)."""
    counts = {code: len(pattern.findall(text)) for code, pattern in _SCRIPTS}
    best = max(counts, key=lambda c: counts[c])
    return best if counts[best] else "und"


def text_confidence(text: str) -> float:
    """Share of tokens that look like clean text (garbled OCR-like tokens lower it)."""
    tokens = [t for t in text.split() if t]
    if not tokens:
        return 0.0
    noisy = sum(1 for t in tokens if _NOISY.search(t) and not _EMAIL.match(t))
    return round(max(0.0, 0.99 * (1 - noisy / len(tokens))), 3)


# --- engines ---------------------------------------------------------------------------------


class OcrEngine(ABC):
    name: str

    @abstractmethod
    def read(self, data: bytes, content_type: str) -> OcrResult: ...


class PdfTextLayerEngine(OcrEngine):
    name = "pdf-text-layer/pypdf"

    def read(self, data: bytes, content_type: str) -> OcrResult:
        from pypdf import PdfReader  # local import keeps startup light

        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [self._page(i + 1, p) for i, p in enumerate(reader.pages[:MAX_PAGES])]
            notes = (
                (f"only the first {MAX_PAGES} pages were read",)
                if len(reader.pages) > MAX_PAGES
                else ()
            )
        except Exception as exc:
            logger.warning("pdf_parse_failed", extra={"error": type(exc).__name__})
            return OcrResult(self.name, OcrStatus.FAILED, error=type(exc).__name__)
        status = OcrStatus.OK if any(p.lines for p in pages) else OcrStatus.NO_TEXT
        return OcrResult(self.name, status, tuple(pages), notes=notes)

    @staticmethod
    def _page(page_no: int, page: Any) -> OcrPage:
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        fragments: list[tuple[float, float, float, str]] = []

        def visit(text: str, cm: Any, tm: Any, _font: Any, size: float) -> None:
            if text.strip():
                fragments.append((float(tm[5]), float(tm[4]), float(size or 10), text))

        page.extract_text(visitor_text=visit)
        rows: dict[int, list[tuple[float, float, str]]] = {}
        for y, x, size, text in fragments:
            rows.setdefault(round(y), []).append((x, size, text))
        lines: list[OcrLine] = []
        used = 0
        for y in sorted(rows, reverse=True):  # top of the page first
            parts = sorted(rows[y])
            text = " ".join(" ".join(p[2].split()) for p in parts).strip()
            if not text or used >= MAX_PAGE_CHARS:
                continue
            text = text[: MAX_PAGE_CHARS - used]
            used += len(text)
            x0, size = parts[0][0], max(p[1] for p in parts)
            est_width = min(len(text) * size * 0.5, width - x0)
            bbox = BoundingBox(
                x=round(x0 / width, 4),
                y=round(max(0.0, (height - y - size) / height), 4),
                width=round(max(est_width, 0) / width, 4),
                height=round(size * 1.2 / height, 4),
            )
            lines.append(OcrLine(text=text, confidence=text_confidence(text), bbox=bbox))
        full = "\n".join(line.text for line in lines)
        conf = round(sum(line.confidence for line in lines) / len(lines), 3) if lines else 0.0
        return OcrPage(page_no, tuple(lines), detect_language(full), conf, width, height)


class UnconfiguredImageOcrEngine(OcrEngine):
    """Placeholder until an image OCR engine (e.g. Tesseract or a cloud OCR API) is added."""

    name = "image-ocr/unconfigured"

    def read(self, data: bytes, content_type: str) -> OcrResult:
        return OcrResult(
            self.name,
            OcrStatus.UNSUPPORTED,
            notes=("no image OCR engine is configured; text was not read",),
        )


# --- image OCR (RapidOCR: PaddleOCR models on ONNX Runtime, fully local) -----------------------

MAX_IMAGE_PIXELS = 40_000_000  # refuse decompression bombs; a 600 dpi A4 scan is ~35 MP
OCR_MAX_SIDE = 2500  # larger images are scaled down before recognition (speed, same accuracy)
PDF_RENDER_SCALE = 2.0  # 144 dpi when a scanned PDF page is rendered for OCR
MIN_PDF_TEXT_CHARS = 20  # below this a PDF is treated as scanned (no usable text layer)


@dataclass(frozen=True)
class TextBox:
    """One recognised text region: corner points in pixels, text, recognition score."""

    points: tuple[tuple[float, float], ...]
    text: str
    score: float

    @property
    def x0(self) -> float:
        return min(p[0] for p in self.points)

    @property
    def x1(self) -> float:
        return max(p[0] for p in self.points)

    @property
    def y0(self) -> float:
        return min(p[1] for p in self.points)

    @property
    def y1(self) -> float:
        return max(p[1] for p in self.points)


def group_lines(boxes: list[TextBox], width: float, height: float) -> tuple[OcrLine, ...]:
    """Merge text regions into reading-order lines.

    The detector may split one printed line into several regions (e.g. "Designation:" and
    "QA Engineer" when they are far apart). Regions whose vertical centres fall within half a
    line height of each other form one line, joined left to right. The line confidence is the
    character-weighted mean score; the box is the union, normalised 0..1 (origin top-left).
    """
    items = sorted((b for b in boxes if b.text.strip()), key=lambda b: (b.y0 + b.y1) / 2)
    rows: list[list[TextBox]] = []
    for b in items:
        centre, h = (b.y0 + b.y1) / 2, max(b.y1 - b.y0, 1.0)
        if rows:
            last = rows[-1]
            lc = sum((x.y0 + x.y1) / 2 for x in last) / len(last)
            lh = max(sum(x.y1 - x.y0 for x in last) / len(last), 1.0)
            if abs(centre - lc) <= 0.5 * min(h, lh):
                last.append(b)
                continue
        rows.append([b])
    lines = []
    for row in rows:
        row.sort(key=lambda x: x.x0)
        text = " ".join(" ".join(x.text.split()) for x in row)
        weight = sum(max(len(x.text), 1) for x in row)
        conf = sum(x.score * max(len(x.text), 1) for x in row) / weight
        x0, x1 = min(x.x0 for x in row), max(x.x1 for x in row)
        y0, y1 = min(x.y0 for x in row), max(x.y1 for x in row)
        bbox = BoundingBox(
            round(max(x0, 0) / width, 4), round(max(y0, 0) / height, 4),
            round((x1 - x0) / width, 4), round((y1 - y0) / height, 4),
        )  # fmt: skip
        lines.append(OcrLine(text[:MAX_PAGE_CHARS], round(max(0.0, min(conf, 1.0)), 3), bbox))
    return tuple(lines)


class RapidOcrEngine(OcrEngine):
    """Reads PNG/JPEG images with RapidOCR. Models run locally on CPU; documents never leave the
    server. The model is loaded once, on first use, and shared (calls are serialised)."""

    def __init__(self) -> None:
        from importlib.metadata import version

        self.name = f"rapidocr/{version('rapidocr')}"
        self._engine: Any = None
        self._lock = threading.Lock()

    def _ocr(self) -> Any:
        if self._engine is None:
            from rapidocr import RapidOCR  # heavy import: only when OCR is first needed

            for noisy in ("RapidOCR", "rapidocr"):
                logging.getLogger(noisy).setLevel(logging.WARNING)
            self._engine = RapidOCR()
        return self._engine

    def read_image(self, image: Any, page_no: int = 1) -> OcrPage:
        """OCR one decoded RGB ``PIL.Image``."""
        import numpy as np

        width, height = image.size
        scale = min(1.0, OCR_MAX_SIDE / max(width, height))
        if scale < 1.0:
            image = image.resize((max(1, int(width * scale)), max(1, int(height * scale))))
            width, height = image.size
        with self._lock:
            out = self._ocr()(np.asarray(image))
        boxes = [
            TextBox(tuple((float(p[0]), float(p[1])) for p in pts), str(txt), float(score))
            for pts, txt, score in zip(out.boxes if out.boxes is not None else [],
                                       out.txts or (), out.scores or (), strict=False)
        ]  # fmt: skip
        lines = group_lines(boxes, width, height)
        text = "\n".join(line.text for line in lines)
        weights = [max(len(line.text), 1) for line in lines]
        conf = (
            round(sum(line.confidence * w for line, w in zip(lines, weights, strict=True))
                  / sum(weights), 3)
            if lines else 0.0
        )  # fmt: skip
        return OcrPage(page_no, lines, detect_language(text), conf, float(width), float(height))

    def read(self, data: bytes, content_type: str) -> OcrResult:
        try:
            image = decode_image(data)
            page = self.read_image(image)
        except _ImageRejectedError as exc:
            return OcrResult(self.name, OcrStatus.FAILED, error=str(exc))
        except Exception as exc:
            logger.warning("image_ocr_failed", extra={"error": type(exc).__name__})
            return OcrResult(self.name, OcrStatus.FAILED, error=type(exc).__name__)
        if not page.lines:
            return OcrResult(self.name, OcrStatus.NO_TEXT, pages=(page,))
        return OcrResult(self.name, OcrStatus.OK, pages=(page,))

    def read_scanned_pdf(self, data: bytes) -> OcrResult:
        """Render each page of a PDF without a usable text layer and OCR it."""
        import pypdfium2 as pdfium

        name = f"pdf-render+{self.name}"
        try:
            pdf = pdfium.PdfDocument(data)
        except Exception as exc:
            return OcrResult(name, OcrStatus.FAILED, error=type(exc).__name__)
        total = len(pdf)
        try:
            pages = []
            for i in range(min(total, MAX_PAGES)):
                bitmap = pdf[i].render(scale=PDF_RENDER_SCALE)
                pages.append(self.read_image(bitmap.to_pil().convert("RGB"), page_no=i + 1))
        except Exception as exc:
            logger.warning("scanned_pdf_ocr_failed", extra={"error": type(exc).__name__})
            return OcrResult(name, OcrStatus.FAILED, error=type(exc).__name__)
        finally:
            pdf.close()
        status = OcrStatus.OK if any(p.lines for p in pages) else OcrStatus.NO_TEXT
        notes: tuple[str, ...] = ("no text layer: pages were rendered and read with OCR",)
        if total > MAX_PAGES:
            notes += (f"only the first {MAX_PAGES} pages were read",)
        return OcrResult(name, status, pages=tuple(pages), notes=notes)


class _ImageRejectedError(Exception):
    pass


def decode_image(data: bytes) -> Any:
    """Decode a PNG/JPEG safely: size limit, EXIF orientation, RGB."""
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as probe:
            w, h = probe.size
            if w * h > MAX_IMAGE_PIXELS:
                raise _ImageRejectedError("image is too large to read")
            probe.load()
            image = ImageOps.exif_transpose(probe).convert("RGB")
    except _ImageRejectedError:
        raise
    except Exception as exc:
        raise _ImageRejectedError("image could not be decoded") from exc
    return image


class CompositeOcrEngine(OcrEngine):
    """PDFs: the text layer; scanned PDFs (no usable text layer) are rendered and read with the
    image engine when one is configured. Images: the image engine."""

    name = "composite"

    def __init__(self, pdf: OcrEngine | None = None, image: OcrEngine | None = None) -> None:
        self.pdf = pdf or PdfTextLayerEngine()
        self.image = image or UnconfiguredImageOcrEngine()

    def read(self, data: bytes, content_type: str) -> OcrResult:
        if content_type != "application/pdf":
            return self.image.read(data, content_type)
        result = self.pdf.read(data, content_type)
        scanned = result.status == OcrStatus.NO_TEXT or (
            result.status == OcrStatus.OK and result.text_chars < MIN_PDF_TEXT_CHARS
        )
        if scanned and isinstance(self.image, RapidOcrEngine):
            ocr = self.image.read_scanned_pdf(data)
            if ocr.status == OcrStatus.OK:
                return ocr
        return result


class TesseractOcrEngine(RapidOcrEngine):
    """Local Tesseract OCR (Apache-2.0), run as a separate program: fixed arguments, no shell,
    the image on stdin (never written to disk) and a timeout. Reuses the image decoding,
    scanned-PDF rendering and line grouping of the RapidOCR engine."""

    def __init__(self, path: str = "tesseract", timeout: float = 60) -> None:
        import shutil
        import subprocess

        self._subprocess = subprocess
        self.exe = shutil.which(path)
        if self.exe is None:
            raise RuntimeError("Tesseract is not installed (set VERIFYAI_IMAGE_OCR=rapidocr).")
        self.timeout = timeout
        out = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [self.exe, "--version"], capture_output=True, timeout=timeout, check=False
        )
        first = (out.stdout or out.stderr).decode(errors="replace").splitlines()[:1]
        self.name = f"tesseract/{first[0].split()[-1] if first else 'unknown'}"
        self._lock = threading.Lock()

    def read_image(self, image: Any, page_no: int = 1) -> OcrPage:
        width, height = image.size
        buf = io.BytesIO()
        image.save(buf, "PNG")
        out = self._subprocess.run(
            [self.exe or "tesseract", "stdin", "stdout", "--psm", "3", "tsv"],
            input=buf.getvalue(), capture_output=True, timeout=self.timeout, check=False,
        )  # fmt: skip
        if out.returncode != 0:
            raise RuntimeError("tesseract failed")
        boxes: list[TextBox] = []
        for row in out.stdout.decode("utf-8", "replace").splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12 or cols[0] != "5" or not cols[11].strip():
                continue  # level 5 = word
            left, top, w, h = (float(v) for v in cols[6:10])
            conf = max(0.0, float(cols[10])) / 100
            pts = ((left, top), (left + w, top), (left + w, top + h), (left, top + h))
            boxes.append(TextBox(pts, cols[11].strip(), conf))
        lines = group_lines(boxes, width, height)
        text = "\n".join(line.text for line in lines)
        weights = [max(len(line.text), 1) for line in lines]
        conf = (
            round(sum(line.confidence * w for line, w in zip(lines, weights, strict=True))
                  / sum(weights), 3)
            if lines else 0.0
        )  # fmt: skip
        return OcrPage(page_no, lines, detect_language(text), conf, float(width), float(height))


def build_image_ocr(kind: str, tesseract_path: str = "tesseract") -> OcrEngine:
    """``rapidocr`` (default), ``tesseract`` (if installed) or ``none`` (images unsupported)."""
    if kind == "tesseract":
        return TesseractOcrEngine(tesseract_path)
    return RapidOcrEngine() if kind == "rapidocr" else UnconfiguredImageOcrEngine()
