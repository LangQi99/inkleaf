"""Paper surfaces shared by the notebook editor and the trace renderer.

A page is built in three layers: a base (clean print sheet or a photographed
paper texture), the ruled lines that the text actually sits on, and photo
effects such as a tilted sheet and a cast shadow.  Rules stay vector so they
line up with the glyphs at any export resolution.
"""

from __future__ import annotations

import io
import random
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from scipy import ndimage

from .assets import ROOT

DPI = 200  # internal page coordinates, independent of the export resolution
PRINT = "print"
PHOTO = "photo"
INK = "ink"
BACKGROUNDS = (PRINT, PHOTO, INK)
PAPERS = ("lined", "grid", "letter", "manuscript", "plain")

CUSTOM = ROOT / "local" / "paper"

_LINE = {"print": "#CFD5DA", "photo": "#B9B2A5"}
_GRID = {"print": "#DAE6E4", "photo": "#C7C0B3"}
_DESK = ("#5A544B", "#3F3A34", "#6E6559")

_textures: dict[tuple, bytes] = {}
_custom: dict[tuple, bytes | None] = {}
_MAX_CACHE = 12


@dataclass(frozen=True)
class Rule:
    """One ruled line in page pixels; ``baseline`` feeds the title highlight."""

    y: float
    left: float
    right: float
    highlight: bool = False
    baseline: float | None = None


def _image_bytes(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def _cover(path: Path, width: int, height: int) -> bytes:
    with Image.open(path) as src:
        image = src.convert("RGB")
    scale = max(width / image.width, height / image.height)
    size = (max(width, round(image.width * scale)), max(height, round(image.height * scale)))
    image = image.resize(size, Image.LANCZOS)
    left = (image.width - width) // 2
    top = (image.height - height) // 2
    return _image_bytes(image.crop((left, top, left + width, top + height)))


def _custom_paper(paper: str, width: int, height: int) -> bytes | None:
    """Use ``local/paper/<paper>.jpg`` when the user drops in a real photo."""
    if not CUSTOM.is_dir():
        return None
    for name in (paper, f"photo-{paper}", f"custom-{paper}"):
        for suffix in (".jpg", ".jpeg", ".png", ".webp"):
            path = CUSTOM / (name + suffix)
            if not path.is_file():
                continue
            key = (str(path), path.stat().st_mtime_ns, width, height)
            if key not in _custom:
                try:
                    _custom[key] = _cover(path, width, height)
                except OSError:
                    _custom[key] = None
            return _custom[key]
    return None


def _generate(width: int, height: int, seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    scale = 56
    small = rng.normal(0, 1, (max(2, height // scale), max(2, width // scale)))
    small = ndimage.gaussian_filter(small, 0.85)
    low = np.asarray(
        Image.fromarray(small.astype(np.float32), mode="F").resize((width, height), Image.BILINEAR)
    )
    base = np.array([247.0, 245.0, 237.0])
    image = base + low[..., None] * 4.2 + rng.normal(0, 2.0, (height, width, 1))
    image += rng.normal(0, 1.1, 3)

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    image *= (1.0 + 0.014 * (0.5 - yy / height) + 0.009 * (0.5 - xx / width))[..., None]

    nx = (xx - width / 2) / (width / 2)
    ny = (yy - height / 2) / (height / 2)
    vignette = np.clip(np.sqrt(nx * nx + ny * ny) / 1.35, 0, 1)
    image *= (1 - 0.09 * vignette**2)[..., None]

    # Laid lines: a subtle horizontal grain found on cheap writing paper.
    if height > 240:
        step = max(16, height // 140)
        laid = np.zeros(height, bool)
        laid[step // 2 :: step] = True
        image[laid] *= 0.996

    border = np.minimum(np.minimum(yy, height - 1 - yy), np.minimum(xx, width - 1 - xx))
    image *= (1 - 0.05 * np.clip(1 - border / 22, 0, 1))[..., None]

    specks = rng.random((height, width)) < 0.000012
    image[specks] *= 0.55
    return _image_bytes(Image.fromarray(np.clip(image, 0, 255).astype(np.uint8)))


def _texture(paper: str, width: int, height: int, seed: int) -> tuple[bytes, bool]:
    """Return the page texture and whether it came from a user photo."""
    custom = _custom_paper(paper, width, height)
    if custom is not None:
        return custom, True
    key = (paper, width, height, seed)
    if key not in _textures:
        if len(_textures) >= _MAX_CACHE:
            _textures.clear()
        _textures[key] = _generate(width, height, seed)
    return _textures[key], False


def cell(width, row, col):
    side = width * 0.044
    return width * 0.06 + col * side, 110 + row * side * 1.46, side


def manuscript_rows(text):
    """Yield page, row and occupied columns. Whitespace consumes a cell."""
    line = offset = 0
    for para in text.split("\n"):
        for start in range(0, len(para), 20):
            chars = [
                (j, offset + start + j)
                for j, ch in enumerate(para[start : start + 20])
                if not ch.isspace()
            ]
            yield line // 20, line % 20, chars
            line += 1
        if not para:
            line += 1
        offset += len(para) + 1


def cell_fit(width, row, col, w, h, settings, index):
    x, y, side = cell(width, row, col)
    factor = min(1, side * 0.72 / max(w, h, 1))
    rng = random.Random(f"cell/{settings.seed}/{index}")
    jitter = side * 0.09 * settings.position / 100
    return (
        x + (side - w * factor) / 2 + rng.uniform(-jitter, jitter),
        y + (side - h * factor) / 2 + rng.uniform(-jitter, jitter),
        factor,
    )


def _wavy(canvas, points, rng, jitter: float) -> None:
    """Draw a nearly straight polyline; picture paper is never perfectly ruled."""
    path = canvas.beginPath()
    moved = False
    for x, y in points:
        x += rng.uniform(-0.25, 0.25)
        y += rng.uniform(-jitter, jitter)
        if moved:
            path.lineTo(x, y)
        else:
            path.moveTo(x, y)
            moved = True
    canvas.drawPath(path, stroke=1, fill=0)


def _extend(rules: list[Rule], settings, height: float) -> list[Rule]:
    if settings.size != "a4" or not rules:
        return rules
    step = settings.em * 1.94
    last = max(rule.y for rule in rules)
    left = rules[-1].left
    right = rules[-1].right
    extra = []
    while last + step < height - 60:
        last += step
        extra.append(Rule(y=last, left=left, right=right))
    return rules + extra


def _draw_rules(
    canvas, width: float, height: float, rules: list[Rule], settings, rng, reserved=()
) -> None:
    photo = settings.background == PHOTO
    jitter = 0.45 if photo else 0.0
    for rule in _extend(rules, settings, height):
        if rule.highlight:
            baseline = rule.baseline if rule.baseline is not None else rule.y - settings.em * 0.44
            canvas.setStrokeColor(HexColor("#F9D2DD"))
            canvas.setLineWidth(settings.em * 0.68)
            canvas.line(
                rule.left - 4,
                baseline + settings.em * 0.08,
                rule.right + 4,
                baseline + settings.em * 0.05,
            )

    if settings.paper in ("lined", "letter"):
        canvas.setStrokeColor(HexColor(_LINE["photo" if photo else "print"]))
        for rule in _extend(rules, settings, height):
            if any(y0 <= rule.y <= y1 for y0, y1 in reserved):
                continue
            canvas.setLineWidth(1.7 if photo else 1.6)
            _wavy(canvas, [(48, rule.y), (width - 48, rule.y)], rng, jitter)
        if settings.paper == "letter":
            canvas.setStrokeColor(HexColor("#D9A3A0" if not photo else "#C98F8B"))
            canvas.setLineWidth(2.2 if photo else 2.0)
            _wavy(canvas, [(118, 34), (118, height - 34)], rng, jitter)
    elif settings.paper == "manuscript":
        canvas.setStrokeColor(HexColor("#CC9290"))
        canvas.setLineWidth(1.2)
        for row in range(20):
            x, y, side = cell(width, row, 0)
            if any(y < y1 and y + side > y0 for y0, y1 in reserved):
                continue
            canvas.rect(x, y, 20 * side, side, stroke=1, fill=0)
            for col in range(1, 20):
                canvas.line(x + side * col, y, x + side * col, y + side)
    elif settings.paper == "grid":
        side = settings.em * 0.73
        canvas.setStrokeColor(HexColor(_GRID["photo" if photo else "print"]))
        canvas.setLineWidth(1.0)
        for x in np.arange(44, width - 40, side):
            _wavy(canvas, [(x, 38), (x, height - 38)], rng, jitter)
        for y in np.arange(38, height - 34, side):
            _wavy(canvas, [(44, y), (width - 44, y)], rng, jitter)


@contextmanager
def page(
    canvas, width: float, height: float, rules: list[Rule], settings, index: int = 0, *, reserved=()
):
    """Paint the page and enter a top-left, y-down pixel coordinate system."""
    factor = 72 / DPI
    canvas.setPageSize((width * factor, height * factor))
    photo = settings.background == PHOTO
    rng = random.Random(f"{settings.seed}/{index}/{width}/{height}")

    canvas.saveState()
    rotation = 0.0
    if settings.background == PRINT:
        canvas.setFillColor(HexColor("#FFFFFF"))
        canvas.rect(0, 0, width * factor, height * factor, stroke=0, fill=1)
    elif photo:
        angle = rng.uniform(-0.32, 0.32)
        image, custom = _texture(settings.paper, int(width), int(height), settings.seed + index)
        if custom:
            # A user photo already includes the desk and lighting.
            canvas.drawImage(ImageReader(io.BytesIO(image)), 0, 0, width * factor, height * factor)
        else:
            canvas.setFillColor(HexColor(rng.choice(_DESK)))
            canvas.rect(0, 0, width * factor, height * factor, stroke=0, fill=1)
            canvas.translate(width * factor / 2, height * factor / 2)
            canvas.rotate(angle)
            rotation = -angle
            canvas.translate(-width * factor / 2, -height * factor / 2)
            canvas.saveState()
            canvas.setFillColor(HexColor("#000000"))
            canvas.setFillAlpha(0.26)
            canvas.rect(5, -7, width * factor, height * factor, stroke=0, fill=1)
            canvas.restoreState()
            canvas.drawImage(ImageReader(io.BytesIO(image)), 0, 0, width * factor, height * factor)

    canvas.translate(0, height * factor)
    canvas.scale(factor, -factor)
    canvas.setLineCap(1)
    if settings.background != INK:
        _draw_rules(canvas, width, height, rules, settings, rng, reserved)
    try:
        yield rotation
    finally:
        canvas.restoreState()


def render_scale(settings) -> float:
    return settings.dpi / 72


def output_dpi(settings) -> tuple[int, int]:
    return settings.dpi, settings.dpi
