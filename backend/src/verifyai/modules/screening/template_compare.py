"""Deterministic comparison of a document page with an internal reference template.

The reference template is an organisation's own sample (never obtained from a government
website or system). The comparison reports which template areas match, which differ and which
cannot be compared. It never concludes whether a document is authentic: layouts legitimately
change between template versions, offices and print runs.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from verifyai.modules.screening.codes import Code
from verifyai.modules.screening.pages import norm

TEMPLATE_LABEL = (
    "Reference-template comparison. Differences are for human review; they do not show that a "
    "document was altered."
)
REGION_KINDS = ("LOGO", "LABEL", "FIELD", "STAMP", "SIGNATURE", "QR_CODE", "OTHER")
CONTENT_KINDS = ("FIELD", "SIGNATURE")  # content differs per person: presence only
SEARCH_WIDTH = 400  # page width (px) for the region search
NEAR = 0.035  # allowed shift, as a fraction of the page
MATCH_SCORE = 0.55
MOVED_SCORE = 0.7
LAYOUT_MIN = 0.3


@dataclass
class ItemResult:
    label: str
    kind: str
    result: str  # MATCHING | DIFFERENT | UNSUPPORTED
    note: str
    box: dict[str, float] | None = None  # where it was expected (fractions)
    found_at: dict[str, float] | None = None
    score: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class Comparison:
    layout_similarity: float
    regions: list[ItemResult] = field(default_factory=list)
    labels: list[ItemResult] = field(default_factory=list)
    fonts: ItemResult | None = None
    page_proportions_differ: bool = False

    def items(self) -> list[ItemResult]:
        return self.regions + self.labels + ([self.fonts] if self.fonts else [])


def _grey(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"), dtype=np.float32)


def layout_similarity(page: Image.Image, reference: Image.Image) -> float:
    """Correlation of coarse ink maps (1 = same layout, ~0 = unrelated)."""
    a = 255 - _grey(page.resize((48, 68), Image.Resampling.BOX))
    b = 255 - _grey(reference.resize((48, 68), Image.Resampling.BOX))
    a, b = a - a.mean(), b - b.mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return round(float((a * b).sum()) / den, 3) if den else 0.0


def _window_sums(a: np.ndarray, ph: int, pw: int) -> np.ndarray:
    ii = np.pad(a, ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
    out: np.ndarray = ii[ph:, pw:] - ii[:-ph, pw:] - ii[ph:, :-pw] + ii[:-ph, :-pw]
    return out


def _ncc_map(image: np.ndarray, patch: np.ndarray) -> np.ndarray:
    """Normalised cross-correlation of ``patch`` at every position in ``image`` ('valid' area),
    via FFT and integral images (no per-window copies)."""
    img = image.astype(np.float64)
    ph, pw = patch.shape
    h, w = img.shape
    p = patch.astype(np.float64) - float(patch.mean())
    shape = (h + ph - 1, w + pw - 1)
    corr = np.fft.irfft2(np.fft.rfft2(img, shape) * np.fft.rfft2(p[::-1, ::-1], shape), shape)
    num = corr[ph - 1 : h, pw - 1 : w]
    s1 = _window_sums(img, ph, pw)
    s2 = _window_sums(img * img, ph, pw)
    var = np.maximum(s2 - s1 * s1 / (ph * pw), 0.0)
    den = np.sqrt(var) * float(np.sqrt((p * p).sum())) + 1e-6
    out: np.ndarray = num / den
    out[var < 1e-3] = 0.0  # flat windows carry no shape to match
    return out


def _px(box: dict[str, float], width: int, height: int) -> tuple[int, int, int, int]:
    x0 = round(box["x"] * width)
    y0 = round(box["y"] * height)
    x1 = round((box["x"] + box["w"]) * width)
    y1 = round((box["y"] + box["h"]) * height)
    return max(x0, 0), max(y0, 0), min(x1, width), min(y1, height)


def _visual(
    label: str, kind: str, box: dict[str, float], page: np.ndarray, ref: np.ndarray
) -> ItemResult:
    h, w = ref.shape
    x0, y0, x1, y1 = _px(box, w, h)
    patch = ref[y0:y1, x0:x1]
    if patch.size == 0 or min(patch.shape) < 3:
        return ItemResult(label, kind, "UNSUPPORTED", "The area is too small to compare.", box)
    if float(patch.std()) < 4:
        return ItemResult(label, kind, "UNSUPPORTED", "The reference area is blank.", box)
    scores = _ncc_map(page, patch)
    near = round(NEAR * w)
    ny0, ny1 = max(y0 - near, 0), min(y0 + near + 1, scores.shape[0])
    nx0, nx1 = max(x0 - near, 0), min(x0 + near + 1, scores.shape[1])
    local = scores[ny0:ny1, nx0:nx1]
    best_near = float(local.max()) if local.size else -1.0
    if best_near >= MATCH_SCORE:
        return ItemResult(
            label,
            kind,
            "MATCHING",
            "Consistent with the reference area.",
            box,
            score=round(best_near, 2),
        )
    gy, gx = np.unravel_index(int(np.argmax(scores)), scores.shape)
    best = float(scores[gy, gx])
    if best >= MOVED_SCORE:
        found = {"x": round(gx / w, 4), "y": round(gy / h, 4), "w": box["w"], "h": box["h"]}
        return ItemResult(
            label,
            kind,
            "DIFFERENT",
            "Similar content appears at a different position on the page.",
            box,
            found_at=found,
            score=round(best, 2),
        )
    return ItemResult(
        label,
        kind,
        "DIFFERENT",
        "The content of this area differs from the reference.",
        box,
        score=round(max(best_near, best), 2),
    )


def _presence(label: str, kind: str, box: dict[str, float], page: np.ndarray) -> ItemResult:
    h, w = page.shape
    x0, y0, x1, y1 = _px(box, w, h)
    area = page[y0:y1, x0:x1]
    ink = float((area < 160).mean()) if area.size else 0.0
    what = "signature" if kind == "SIGNATURE" else "value"
    if ink > 0.004:
        note = f"A {what} is present in the expected area. Its content is not compared here" + (
            " (see the evidence matrix)." if kind == "FIELD" else "."
        )
        return ItemResult(label, kind, "MATCHING", note, box)
    return ItemResult(label, kind, "DIFFERENT", f"The expected {what} area is empty.", box)


def _qr(label: str, box: dict[str, float], codes: list[Code]) -> ItemResult:
    page_codes = [c for c in codes if c.page == 1]
    pad = 0.05
    for c in page_codes:
        cx, cy = c.box["x"] + c.box["w"] / 2, c.box["y"] + c.box["h"] / 2
        if (
            box["x"] - pad <= cx <= box["x"] + box["w"] + pad
            and box["y"] - pad <= cy <= box["y"] + box["h"] + pad
        ):
            return ItemResult(
                label, "QR_CODE", "MATCHING", "A readable code is in the expected area.", box
            )
    if page_codes:
        return ItemResult(
            label,
            "QR_CODE",
            "DIFFERENT",
            "A readable code is on the page, but in a different position.",
            box,
            found_at=page_codes[0].box,
        )
    return ItemResult(label, "QR_CODE", "DIFFERENT", "No readable code in the expected area.", box)


def compare(
    page: Image.Image,
    reference: Image.Image,
    regions: list[dict[str, Any]],
    *,
    codes: list[Code],
    text: str,
    expected_labels: list[str],
    ref_label_positions: dict[str, list[float]],
    doc_label_positions: dict[str, list[float]],
    ref_fonts: list[str],
    doc_fonts: list[str],
) -> Comparison:
    rw, rh = reference.size
    proportions = abs(page.width / page.height - rw / rh) / (rw / rh) > 0.06
    scaled = page.resize((rw, rh), Image.Resampling.LANCZOS)
    out = Comparison(layout_similarity(scaled, reference), page_proportions_differ=proportions)
    sw = min(SEARCH_WIDTH, rw)
    sh = max(round(rh * sw / rw), 1)
    page_small = _grey(scaled.resize((sw, sh), Image.Resampling.BOX))
    ref_small = _grey(reference.resize((sw, sh), Image.Resampling.BOX))
    page_full = _grey(scaled)
    for r in regions:
        box = {k: float(r[k]) for k in ("x", "y", "w", "h")}
        kind, label = r.get("kind", "OTHER"), r.get("label") or r.get("kind", "Area")
        if kind == "QR_CODE":
            out.regions.append(_qr(label, box, codes))
        elif kind in CONTENT_KINDS:
            out.regions.append(_presence(label, kind, box, page_full))
        else:
            out.regions.append(_visual(label, kind, box, page_small, ref_small))
    if expected_labels:
        if not text.strip():
            out.labels = [
                ItemResult(
                    lbl,
                    "PRINTED_LABEL",
                    "UNSUPPORTED",
                    "No text layer (scan or photo); printed labels are not compared.",
                )
                for lbl in expected_labels
            ]
        else:
            body = f" {norm(text)} "
            for lbl in expected_labels:
                if f" {norm(lbl)} " not in body:
                    out.labels.append(
                        ItemResult(
                            lbl, "PRINTED_LABEL", "DIFFERENT", "This label is not on the document."
                        )
                    )
                    continue
                ref_pos, doc_pos = ref_label_positions.get(lbl), doc_label_positions.get(lbl)
                if (
                    ref_pos
                    and doc_pos
                    and max(abs(ref_pos[0] - doc_pos[0]), abs(ref_pos[1] - doc_pos[1])) > 0.05
                ):
                    out.labels.append(
                        ItemResult(
                            lbl,
                            "PRINTED_LABEL",
                            "DIFFERENT",
                            "The label is present at a different position.",
                        )
                    )
                else:
                    out.labels.append(
                        ItemResult(lbl, "PRINTED_LABEL", "MATCHING", "The label is present.")
                    )
    if ref_fonts:
        if not doc_fonts:
            out.fonts = ItemResult(
                "Fonts",
                "FONT",
                "UNSUPPORTED",
                "Fonts cannot be compared reliably for scans and photos.",
            )
        elif set(doc_fonts) == set(ref_fonts):
            out.fonts = ItemResult("Fonts", "FONT", "MATCHING", "Same fonts as the reference.")
        else:
            extra = sorted(set(doc_fonts) - set(ref_fonts))
            missing = sorted(set(ref_fonts) - set(doc_fonts))
            note = "Fonts differ from the reference."
            if extra:
                note += f" Not in the reference: {', '.join(extra[:5])}."
            if missing:
                note += f" Reference fonts not used: {', '.join(missing[:5])}."
            out.fonts = ItemResult("Fonts", "FONT", "DIFFERENT", note)
    return out


_COLOURS = {"MATCHING": (21, 128, 61), "DIFFERENT": (180, 83, 9), "UNSUPPORTED": (100, 116, 139)}


def overlay(page: Image.Image, reference_size: tuple[int, int], comparison: Comparison) -> bytes:
    """The document page with the template areas outlined by result, and the mandatory label."""
    img = page.convert("RGB").resize(reference_size, Image.Resampling.LANCZOS)
    w, h = img.size
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=16)
    for r in comparison.regions:
        if r.box is None:
            continue
        colour = _COLOURS[r.result]
        x0, y0, x1, y1 = _px(r.box, w, h)
        draw.rectangle((x0, y0, x1, y1), outline=colour, width=4)
        caption = f"{r.label}: {r.result.lower()}"
        tw = draw.textlength(caption, font=font)
        ty = y0 - 20 if y0 >= 22 else min(y1 + 4, h - 20)
        draw.text((min(x0 + 4, max(w - tw - 4, 0)), ty), caption, fill=colour, font=font)
        if r.found_at:
            fx0, fy0, fx1, fy1 = _px(r.found_at, w, h)
            draw.rectangle((fx0, fy0, fx1, fy1), outline=colour, width=2)
    canvas = Image.new("RGB", (w, h + 44), (255, 255, 255))
    canvas.paste(img, (0, 0))
    ImageDraw.Draw(canvas).text(
        (12, h + 12), TEMPLATE_LABEL, fill=(23, 43, 77), font=ImageFont.load_default(size=16)
    )
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("Description", TEMPLATE_LABEL)
    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=True, pnginfo=info)
    return buf.getvalue()
