"""Experimental image-forensics screening (NumPy + Pillow, all local).

Two indicators and one visual aid, each computed on a downscaled greyscale page:

* duplicated regions (copy-move): coarse block signatures that repeat with the same offset over a
  large, two-dimensional area - repeated logos, stamps or signature images also produce this;
* (JPEG only) an error-level-analysis heatmap for a person to interpret. It is not turned into
  an automated indicator: on document images the difference made by a pasted area is smaller than
  the ordinary variation across a page, so any threshold would mislead;
* noise inconsistency: a compact area of plain background whose fine-grain noise differs from the
  rest of the page (e.g. a clean patch on a scanned page).

These are screening heuristics. They mark areas for a person to look at; they never establish
that anything was altered. Thresholds are deliberately conservative so a plain document gives no
indicator.
"""

from __future__ import annotations

import io
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

MAX_SIDE = 1200
BLOCK = 16
STRIDE = 8
OVERLAY_LABEL = "Automated forensic-screening indicator. Human interpretation is required."


@dataclass
class Region:
    """A box in page coordinates normalised 0..1 (origin top-left)."""

    x: float
    y: float
    width: float
    height: float

    def as_dict(self) -> dict[str, float]:
        return {k: round(v, 4) for k, v in self.__dict__.items()}


@dataclass
class Indicator:
    kind: str  # COPY_MOVE | COMPRESSION | NOISE
    regions: list[Region]
    strength: float  # technical magnitude (blocks matched or z-score) - not a probability
    details: dict[str, float | int] = field(default_factory=dict)


def prepare(image: Image.Image) -> Image.Image:
    image = image.convert("RGB")
    scale = min(1.0, MAX_SIDE / max(image.size))
    if scale < 1.0:
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
    return image


def _grey(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"), dtype=np.float32)


def _blocks(arr: np.ndarray) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Overlapping BLOCKxBLOCK windows at STRIDE, as an (n, BLOCK, BLOCK) array."""
    h, w = arr.shape
    ys = range(0, h - BLOCK + 1, STRIDE)
    xs = range(0, w - BLOCK + 1, STRIDE)
    pos = [(y, x) for y in ys for x in xs]
    out = np.empty((len(pos), BLOCK, BLOCK), dtype=np.float32)
    for i, (y, x) in enumerate(pos):
        out[i] = arr[y : y + BLOCK, x : x + BLOCK]
    return out, pos


def _region(ys: list[int], xs: list[int], shape: tuple[int, int]) -> Region:
    h, w = shape
    y0, y1 = min(ys), max(ys) + BLOCK
    x0, x1 = min(xs), max(xs) + BLOCK
    return Region(x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h)


def _clusters(mask: np.ndarray) -> list[list[tuple[int, int]]]:
    """4-connected components of True cells in a 2-D grid."""
    seen = np.zeros_like(mask, dtype=bool)
    out: list[list[tuple[int, int]]] = []
    rows, cols = mask.shape
    for r in range(rows):
        for c in range(cols):
            if not mask[r, c] or seen[r, c]:
                continue
            stack, comp = [(r, c)], []
            seen[r, c] = True
            while stack:
                y, x = stack.pop()
                comp.append((y, x))
                for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < rows and 0 <= nx < cols and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
            out.append(comp)
    return out


# --- duplicated regions --------------------------------------------------------------------------


def copy_move(
    image: Image.Image,
    *,
    step: int = 2,
    min_blocks: int = 60,
    min_side: int = 64,
    min_shift: int = 32,
    tolerance: float = 6.0,
) -> list[Indicator]:
    """Regions that repeat with one offset. Blocks every ``step`` pixels are described by their
    4x4 cell means, sorted, and compared with near neighbours (tolerant of small offsets and
    re-compression). Printed words and characters also repeat, so only large two-dimensional
    areas sharing one offset count."""
    grey = _grey(image)
    windows = np.lib.stride_tricks.sliding_window_view(grey, (BLOCK, BLOCK))[::step, ::step]
    rows, cols = windows.shape[:2]
    feats = windows.reshape(rows, cols, 4, 4, 4, 4).mean(axis=(3, 5)).reshape(rows * cols, 16)
    std = windows.reshape(rows * cols, -1).std(axis=1)
    keep = np.flatnonzero(std > 12)  # textured blocks only (skip plain paper)
    if keep.size < min_blocks:
        return []
    f = feats[keep]
    order = np.lexsort(np.round(f / 8).T[::-1])
    f, idx = f[order], keep[order]
    ys, xs = (idx // cols) * step, (idx % cols) * step
    pairs_src: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for k in range(1, 4):  # compare each block with its next three neighbours in sort order
        close = np.abs(f[k:] - f[:-k]).max(axis=1) <= tolerance
        dy, dx = ys[k:] - ys[:-k], xs[k:] - xs[:-k]
        far = np.abs(dy) + np.abs(dx) >= min_shift
        for i in np.flatnonzero(close & far):
            a_y, a_x, d_y, d_x = int(ys[i]), int(xs[i]), int(dy[i]), int(dx[i])
            if d_y < 0 or (d_y == 0 and d_x < 0):
                a_y, a_x, d_y, d_x = a_y + d_y, a_x + d_x, -d_y, -d_x
            # Bin offsets to 4 px so sub-pixel resampling of one copy lands in one bin.
            pairs_src[(round(d_y / 4) * 4, round(d_x / 4) * 4)].append((a_y, a_x))
    found: list[Indicator] = []
    for (dy, dx), sources in sorted(pairs_src.items(), key=lambda kv: -len(kv[1])):
        uniq = sorted(set(sources))
        if len(uniq) < min_blocks:
            break
        if dy == 0 or dx == 0:
            continue  # aligned with text lines or columns: forms and letters repeat labels
        sy, sx = [q[0] for q in uniq], [q[1] for q in uniq]
        # Use the dense core (middle 90%) so a few stray matches do not inflate the box.
        y0, y1 = np.percentile(sy, [5, 95])
        x0, x1 = np.percentile(sx, [5, 95])
        if y1 - y0 + BLOCK < min_side or x1 - x0 + BLOCK < min_side:
            continue
        h, w = grey.shape
        src = Region(x0 / w, y0 / h, (x1 - x0 + BLOCK) / w, (y1 - y0 + BLOCK) / h)
        dst = Region((x0 + dx) / w, (y0 + dy) / h, src.width, src.height)
        if any(_overlap(src, ind.regions[0]) or _overlap(dst, ind.regions[1]) for ind in found):
            continue
        found.append(
            Indicator(
                "COPY_MOVE",
                [src, dst],
                float(len(uniq)),
                {"matching_blocks": len(uniq), "offset_x": dx, "offset_y": dy},
            )
        )
        if len(found) >= 3:
            break
    return found


def _overlap(a: Region, b: Region) -> bool:
    return not (
        a.x + a.width < b.x or b.x + b.width < a.x or a.y + a.height < b.y or b.y + b.height < a.y
    )


# --- outlier areas (compression, noise) ----------------------------------------------------------


def _grid(shape: tuple[int, int]) -> tuple[int, int]:
    h, w = shape
    return (len(range(0, h - BLOCK + 1, STRIDE)), len(range(0, w - BLOCK + 1, STRIDE)))


def error_level(image: Image.Image, quality: int = 90) -> np.ndarray:
    """Per-pixel difference after one JPEG re-compression (greyscale, float)."""
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=quality)
    again = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    diff = np.abs(np.asarray(image, dtype=np.float32) - np.asarray(again, dtype=np.float32))
    return diff.mean(axis=2)


def noise_inconsistency(
    image: Image.Image, *, low: float = 0.2, high: float = 4.0
) -> list[Indicator]:
    """Plain background areas whose fine-grain noise is far below (e.g. a clean pasted patch) or
    far above the page's typical level. Pages without noise (digital renders) are skipped."""
    grey = _grey(image)
    smooth = np.asarray(
        Image.fromarray(np.clip(grey, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)),
        dtype=np.float32,
    )
    residual = grey - smooth
    res_blocks, _ = _blocks(residual)
    grey_blocks, _ = _blocks(grey)
    noise = res_blocks.reshape(len(res_blocks), -1).std(axis=1)
    g = grey_blocks.reshape(len(grey_blocks), -1)
    plain = (g.std(axis=1) < 10) & (g.mean(axis=1) > 150)  # light background without print
    if plain.sum() < 50:
        return []
    typical = float(np.median(noise[plain]))
    if typical < 0.5:
        return []  # a clean digital page has no noise to compare
    odd = plain & ((noise < typical * low) | (noise > typical * high))
    areas = []
    for comp in _clusters(odd.reshape(_grid(grey.shape))):
        ys = [r * STRIDE for r, _ in comp]
        xs = [c * STRIDE for _, c in comp]
        if len(comp) >= 40 and max(ys) - min(ys) + BLOCK >= 48 and max(xs) - min(xs) + BLOCK >= 48:
            areas.append((comp, ys, xs))
    # Low-noise blocks scattered over the page (specks, dust, sparse noise) mean there is no
    # stable level to compare against. Blocks inside a coherent marked area do not count.
    clustered = sum(
        1
        for comp, _, _ in areas
        for r, c in comp
        if noise[r * _grid(grey.shape)[1] + c] <= typical * low
    )
    scattered = int((plain & (noise <= typical * low)).sum()) - clustered
    if scattered / float(plain.sum()) > 0.03:
        return []
    found = []
    for comp, ys, xs in areas:
        level = float(np.median([noise[r * _grid(grey.shape)[1] + c] for r, c in comp]))
        found.append(
            Indicator(
                "NOISE",
                [_region(ys, xs, grey.shape)],
                round(level / typical, 2),
                {"area_noise": round(level, 2), "page_noise": round(typical, 2)},
            )
        )
    return found[:3]


# --- visuals -------------------------------------------------------------------------------------

_COLOURS = {"COPY_MOVE": (180, 83, 9), "COMPRESSION": (185, 28, 28), "NOISE": (3, 105, 161)}


def overlay(image: Image.Image, indicators: list[Indicator]) -> bytes:
    """The page with each indicator's area outlined and the mandatory label."""
    img = image.convert("RGB").copy()
    draw = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    for ind in indicators:
        colour = _COLOURS.get(ind.kind, (15, 76, 129))
        for r in ind.regions:
            box = (r.x * w, r.y * h, (r.x + r.width) * w, (r.y + r.height) * h)
            draw.rectangle(box, outline=(*colour, 255), width=4, fill=(*colour, 40))
    return _with_label(img)


def ela_heatmap(image: Image.Image) -> bytes:
    """Error-level map (brighter = larger re-compression difference), labelled."""
    ela = error_level(image)
    scaled = np.clip(ela * (255.0 / max(float(np.percentile(ela, 99.5)), 1.0)), 0, 255).astype(
        np.uint8
    )
    heat = np.stack([scaled, (scaled * 0.35).astype(np.uint8), np.zeros_like(scaled)], axis=2)
    return _with_label(Image.fromarray(heat, "RGB"))


def _with_label(img: Image.Image) -> bytes:
    w, h = img.size
    canvas = Image.new("RGB", (w, h + 44), (255, 255, 255))
    canvas.paste(img, (0, 0))
    ImageDraw.Draw(canvas).text(
        (12, h + 12), OVERLAY_LABEL, fill=(23, 43, 77), font=ImageFont.load_default(size=18)
    )
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text("Description", OVERLAY_LABEL)  # the label also travels with the file
    buf = io.BytesIO()
    canvas.save(buf, "PNG", optimize=True, pnginfo=info)
    return buf.getvalue()
