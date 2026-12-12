"""Pixel measurements. All crop coordinates are relative to figure2.png."""

import itertools
import json
from dataclasses import dataclass
from statistics import median

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

from .assets import ROOT, sha256

DATA = ROOT / "data"
IMAGE = DATA / "figure2.png"


@dataclass
class Sample:
    char: str
    box: tuple
    mask: np.ndarray
    line: int

    @property
    def cjk(self):
        return "\u4e00" <= self.char <= "\u9fff"

    @property
    def size(self):
        return max(self.mask.shape)

    def reference(self, side=64, span=54):
        """Maintain aspect ratio, background white, ink black."""
        h, w = self.mask.shape
        scale = span / self.size
        ink = Image.fromarray(np.uint8(255 * (1 - self.mask)))
        ink = ink.resize((round(w * scale), round(h * scale)), Image.Resampling.BICUBIC)
        canvas = Image.new("L", (side, side), 255)
        canvas.paste(ink, ((side - ink.width) // 2, (side - ink.height) // 2))
        return canvas


def extract():
    with Image.open(IMAGE) as image:
        # Red channel retains the paper even under the pink marker.
        red = np.asarray(image.convert("RGB"), dtype=float)[:, :, 0]
    bg = np.percentile(red, 62, axis=1, keepdims=True)
    ink = np.clip((np.minimum(bg, 201) - red) / 158, 0, 1)
    samples = []
    for line, (chars, top, bottom, edges) in enumerate(
        json.loads((DATA / "lines.json").read_text())
    ):
        if len(edges) != len(chars) + 1:
            raise ValueError("单字切分边界与标签数量不一致")
        for ch, left, right in zip(chars, edges[:-1], edges[1:], strict=True):
            mask = ink[top:bottom, left:right].copy()
            if line == 3 and ch == "能":
                mask[:, :8] = 0  # dot following the list number
            yy, xx = np.nonzero(mask > 0.34)
            x, y = xx.min(), yy.min()
            w, h = xx.max() + 1 - x, yy.max() + 1 - y
            box = tuple(map(int, (left + x, top + y, w, h)))
            samples.append(Sample(ch, box, mask[y : y + h, x : x + w], line))
    return samples


def statistics_for(samples):
    han = [s for s in samples if s.cjk]
    em = median(s.size for s in han)
    stats = {}
    for ch in sorted({s.char for s in samples}):
        group = [s for s in samples if s.char == ch]
        stats[ch] = {
            "n": len(group),
            "extent": round(median(s.size for s in group) / em, 4),
            "aspect": round(median(s.box[2] / s.box[3] for s in group), 4),
            "center": [
                round(
                    median(
                        (ndimage.center_of_mass(s.mask)[k] + 0.5) / s.mask.shape[k] for s in group
                    ),
                    4,
                )
                for k in (1, 0)
            ],
        }
    gaps = [
        (b.box[0] - a.box[0] - a.box[2]) / em
        for a, b in itertools.pairwise(samples)
        if a.line == b.line and a.cjk and b.cjk
    ]
    return {
        "source_sha256": sha256(IMAGE),
        "samples": len(samples),
        "han_samples": len(han),
        "han_distinct": len({s.char for s in han}),
        "em_px": em,
        "gap_em": round(median(gaps), 4),
        "chars": stats,
    }


def contact_sheet(samples, font, path):
    sheet = Image.new("RGB", (8 * 126, 154 * ((len(samples) + 7) // 8)), "white")
    draw = ImageDraw.Draw(sheet)
    fnt = ImageFont.truetype(str(font), 18)
    for i, sample in enumerate(samples):
        x, y = i % 8 * 126, i // 8 * 154
        sheet.paste(sample.reference(120, 103), (x, y))
        draw.text(
            (x + 10, y + 118),
            f"{i:02d}  {sample.char}   {sample.box[2]}×{sample.box[3]}",
            font=fnt,
            fill="#445766",
        )
    sheet.save(path)


def medians():
    records = json.loads((DATA / "medians.json").read_text())
    return [
        [np.fromstring(line, sep=" ").reshape(-1, 2) / 100 for line in records[str(i)].split("|")]
        for i in range(len(records))
    ]


def densify(points, interval):
    """Piecewise-linear resampling, retaining corners and stroke ends."""
    chunks = [
        np.linspace(a, b, max(1, round(np.linalg.norm(b - a) / interval)), endpoint=False)
        for a, b in itertools.pairwise(points)
    ]
    return np.concatenate([*chunks, points[-1:]])


def traces(samples):
    """Approximate pressure from local cross-sections of the original ink."""
    result = []
    for s, paths in zip(samples, medians(), strict=True):
        h, w = s.mask.shape
        strokes = []
        for line in paths:
            xy = densify(line * [w - 1, h - 1], 1.25)
            tangent = np.gradient(xy, axis=0)
            normal = (
                tangent[:, ::-1]
                * [-1, 1]
                / np.maximum(np.linalg.norm(tangent, axis=1, keepdims=True), 1e-5)
            )
            probe = xy[:, None] + normal[:, None] * np.arange(-2.25, 2.26, 0.25)[None, :, None]
            cross = ndimage.map_coordinates(
                s.mask, probe[:, :, ::-1].transpose(2, 0, 1), order=1, mode="grid-constant"
            )
            # Ignore background and bound the effect of ink pooling at intersections.
            radius = cross.sum(1) * 0.25
            pressure = np.clip((radius - 0.55) / 3.9, 0.20, 0.93)
            pressure = ndimage.gaussian_filter1d(pressure, 1.0)
            strokes.append(np.column_stack([xy / s.size, pressure]))
        result.append(strokes)
    return result


def reference_strokes(paths, span=56, width=2):
    im = Image.new("L", (64, 64), 255)
    draw = ImageDraw.Draw(im)
    all_xy = np.concatenate(paths)[:, :2]
    mid = (all_xy.max(0) + all_xy.min(0)) / 2
    for path in paths:
        xy = (path[:, :2] - mid) * span / np.ptp(all_xy, axis=0).max() + 32
        draw.line(list(map(tuple, xy.round().astype(int))), fill=0, width=width, joint="curve")
    return np.asarray(im)
