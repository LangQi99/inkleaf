"""Raster supervision and contour rendering for predicted glyphs."""

import io

import numpy as np
import pypdfium2 as pdfium
from reportlab.pdfgen.canvas import Canvas
from scipy.ndimage import gaussian_filter1d, map_coordinates
from skimage.measure import approximate_polygon, find_contours

from inkleaf.geometry import stroke_length
from inkleaf.render import add_stroke

SIDE = 64
EXT = 48


def crop(mask, threshold=0.34, pad=1):
    yy, xx = np.where(mask > threshold)
    return mask[
        max(0, yy.min() - pad) : yy.max() + pad + 1, max(0, xx.min() - pad) : xx.max() + pad + 1
    ]


def centered(mask):
    """Normalize origin and long side. Do not stretch axes independently."""
    y, x = np.where(mask > 0.4)
    r = max(np.ptp(x) + 1, np.ptp(y) + 1) / EXT
    yy, xx = np.indices((SIDE, SIDE), float) - (SIDE - 1) * 0.5
    return map_coordinates(
        mask,
        [yy * r + (y.min() + y.max()) * 0.5, xx * r + (x.min() + x.max()) * 0.5],
        order=1,
        mode="grid-constant",
    ).astype("float32")


def render_masks(items, draw, side=128):
    cols = 12
    rows = (len(items) + cols - 1) // cols
    b = io.BytesIO()
    c = Canvas(b, pagesize=(side * cols, side * rows), invariant=1)
    c.translate(0, side * rows)
    c.scale(1, -1)
    for i, item in enumerate(items):
        c.saveState()
        c.translate((i % cols) * side, (i // cols) * side)
        draw(c, item, side)
        c.restoreState()
    c.showPage()
    c.save()
    with pdfium.PdfDocument(b.getvalue()) as doc:
        p = doc[0]
        bm = p.render()
        raw = np.array(bm.to_pil().convert("L"), dtype=np.float32)
        bm.close()
        p.close()
    return [
        (
            255
            - raw[
                i // cols * side : (i // cols + 1) * side, i % cols * side : (i % cols + 1) * side
            ]
        )
        / 255
        for i in range(len(items))
    ]


def draw_prediction(c, paths, side):
    factor = side * 0.78
    pad = (side - np.ptp(np.concatenate(paths)[:, :2], axis=0) * factor) * 0.5
    pen = factor * (0.079 - min(stroke_length(paths) * 0.0035, 0.030))
    for p in paths:
        add_stroke(c, p * [factor, factor, 1] + [pad[0], pad[1], 0], pen)


def smooth_ring(pts):
    """Smooth sampling steps along the outline without blurring ink onto the paper."""
    distances = np.r_[0, np.linalg.norm(np.diff(pts, axis=0), axis=1).cumsum()]
    length = distances[-1]
    if len(pts) < 5 or length < 4:
        return pts
    positions = np.linspace(0, length, int(np.ceil(length * 1.65)), endpoint=False)
    ring = np.column_stack([np.interp(positions, distances, axis) for axis in pts.T])
    ring = gaussian_filter1d(ring, 1.15, axis=0, mode="wrap")
    return np.vstack([ring, ring[:1]])


def contours(mask, *, solid=False):
    # Trace the learned boundary for solid ink. Keep the soft edges of small symbols.
    levels = []
    pad = 2
    for level in (0.40,) if solid else (0.20, 0.40, 0.61, 0.81):
        layer = []
        for ring in find_contours(np.pad(mask, pad), level, fully_connected="high"):
            pts = approximate_polygon(ring[:, ::-1] - pad + 0.5, tolerance=0.093)
            if len(pts) >= 4:
                layer.append(smooth_ring(pts) if solid else pts)
        levels.append(layer)
    return levels


def outline(c, levels, ink=(0.055, 0.062, 0.088)):
    for z, layer in enumerate(levels):
        strength = 1.0 if len(levels) == 1 else (0.27, 0.57, 0.83, 0.995)[z]
        shape = c.beginPath()
        for pts in layer:
            shape.moveTo(*pts[0])
            for xy in pts[1:]:
                shape.lineTo(*xy)
            shape.close()
        if layer:
            c.setFillColorRGB(*(1 - strength * (1 - t) for t in ink))
            c.drawPath(shape, stroke=0, fill=1, fillMode=0)


def dice(a, b, threshold=0.4):
    a, b = a > threshold, b > threshold
    return 2 * np.sum(a & b, (-2, -1)) / (a.sum((-2, -1)) + b.sum((-2, -1)))
