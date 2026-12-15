"""Identical vector PDF and PNG through a single drawing backend."""

import io

import numpy as np
import pypdfium2 as pdfium
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

from . import paper
from .paper import Rule

DPI = paper.DPI
INK = {"black": "#171922", "blue": "#203D80"}


def smooth(path):
    out = path
    for _ in range(2):
        a, b = out[:-1], out[1:]
        mid = np.stack([a * 0.75 + b * 0.25, a * 0.25 + b * 0.75], axis=1)
        out = np.vstack([out[0], mid.reshape(-1, 3), out[-1]])
    return out


def add_stroke(canvas, stroke, pen):
    path = smooth(stroke)
    pts = path[:, :2]
    t = np.linspace(0, 1, len(pts))
    width = (
        pen
        * (0.59 + 0.675 * path[:, 2])
        * (1 - 0.12 * np.exp(-t * 12) - 0.26 * np.exp((t - 1) * 12))
    )
    if len(pts) < 2 or np.ptp(pts, axis=0).max() < pen * 0.23:
        canvas.circle(*pts[0], width[0] * 0.51, stroke=0, fill=1)
        return
    d = np.diff(pts, axis=0)
    normal = d[:, ::-1] * [-1, 1] / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-7)
    n = np.vstack([normal[0], (normal[:-1] + normal[1:]) * 0.5, normal[-1]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 0.70)
    edges = n * width[:, None] / 2
    outline = np.vstack([pts + edges, (pts - edges)[::-1]])
    shape = canvas.beginPath()
    shape.moveTo(*outline[0])
    for xy in outline[1:]:
        shape.lineTo(*xy)
    shape.close()
    canvas.drawPath(shape, stroke=0, fill=1, fillMode=1)
    for i in [0, -1]:
        canvas.circle(*pts[i], width[i] / 2, stroke=0, fill=1)


def correction(canvas, index, char, x, y, width, height, settings):
    """Mark selected characters within their own ink rectangle."""
    import random

    rng = random.Random(f"correction/{settings.seed}/{index}")
    if not char.isalnum() or rng.random() >= settings.mistake / 100:
        return False
    canvas.saveState()
    canvas.setStrokeColor(HexColor(INK[settings.ink]))
    canvas.setLineWidth(max(0.8, min(2.8, width * 0.05)))
    path = canvas.beginPath()
    path.moveTo(x, y + height * 0.62)
    for i in range(rng.randint(2, 4)):
        path.lineTo(x + width * (0.96 if i % 2 == 0 else 0.04), y + height * rng.uniform(0.27, 0.7))
    canvas.drawPath(path)
    canvas.restoreState()
    return True


def render(pages, glyphs, settings):
    buf = io.BytesIO()
    canvas = Canvas(buf, pageCompression=1, invariant=1)
    canvas.setTitle("墨页")
    for index, page in enumerate(pages):
        width, height = page["width"], page["height"]
        rules = [
            Rule(
                y=row["y"] + settings.em * 0.58,
                left=row["left"],
                right=row["right"],
                highlight=bool(row.get("highlight")),
                baseline=row["y"],
            )
            for row in page["lines"]
        ]
        with paper.page(canvas, width, height, rules, settings, index):
            canvas.setFillColor(HexColor(INK[settings.ink]))
            for box in page["glyphs"]:
                g = glyphs[box["id"]]
                box["strokes"] = []
                for path in g.paths:
                    xyz = path * [box["scale"], box["scale"], 1] + [box["x"], box["y"], 0]
                    box["strokes"].append(xyz.round(4).tolist())
                    add_stroke(canvas, xyz, box["pen"])
                if correction(
                    canvas, box["id"], box["char"], box["x"], box["y"], box["w"], box["h"], settings
                ):
                    box["crossed_out"] = True
        canvas.showPage()
    canvas.save()
    pdf = buf.getvalue()
    images = []
    with pdfium.PdfDocument(pdf) as doc:
        for index, src in enumerate(doc):
            try:
                clear = settings.background == paper.INK
                pix = src.render(
                    scale=paper.render_scale(settings),
                    **({"fill_color": (255, 255, 255, 0), "maybe_alpha": True} if clear else {}),
                )
                try:
                    page = pages[index]
                    ratio = settings.dpi / DPI
                    bitmap = pix.to_pil().crop(
                        (0, 0, round(page["width"] * ratio), round(page["height"] * ratio))
                    )
                    png = io.BytesIO()
                    bitmap.save(png, format="PNG", dpi=paper.output_dpi(settings))
                    images.append(png.getvalue())
                finally:
                    pix.close()
            finally:
                src.close()
    return pdf, images
