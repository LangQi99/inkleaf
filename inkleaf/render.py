"""Identical vector PDF and PNG through a single drawing backend."""

import io

import numpy as np
import pypdfium2 as pdfium
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

DPI = 200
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


def background(canvas, page, settings):
    w, h = page["width"], page["height"]
    canvas.setFillColor(HexColor("#ffffff"))
    canvas.rect(0, 0, w, h, stroke=0, fill=1)
    em = settings.em
    if settings.paper == "lined":
        canvas.setStrokeColor(HexColor("#CFD5DA"))
        canvas.setLineWidth(1.6)
        rows = [row["y"] + em * 0.58 for row in page["lines"]]
        if settings.size == "a4" and rows:
            while rows[-1] + 2 * em < h - 65:
                rows.append(rows[-1] + em * 1.97)
        for y in rows:
            canvas.line(58, y, w - 58, y)
    if settings.paper == "grid":
        canvas.setStrokeColor(HexColor("#DAE6E4"))
        canvas.setLineWidth(1)
        side = em * 0.73
        for x in np.arange(44, w - 40, side):
            canvas.line(x, 38, x, h - 38)
        for y in np.arange(38, h - 34, side):
            canvas.line(44, y, w - 44, y)
    canvas.setLineCap(1)
    for row in page["lines"]:
        if row["highlight"]:
            canvas.setStrokeColor(HexColor("#F9D2DD"))
            canvas.setLineWidth(em * 0.72)
            canvas.line(
                row["left"] - 4, row["y"] + 0.14 * em, row["right"] + 4, row["y"] + 0.11 * em
            )


def render(pages, glyphs, settings):
    buf = io.BytesIO()
    canvas = Canvas(buf, pageCompression=1, invariant=1)
    canvas.setTitle("墨页")
    factor = 72 / DPI
    for page in pages:
        w, h = page["width"], page["height"]
        canvas.setPageSize((w * factor, h * factor))
        canvas.translate(0, h * factor)
        canvas.scale(factor, -factor)
        background(canvas, page, settings)
        canvas.setFillColor(HexColor(INK[settings.ink]))
        for box in page["glyphs"]:
            g = glyphs[box["id"]]
            box["strokes"] = []
            for path in g.paths:
                xyz = path * [box["scale"], box["scale"], 1] + [box["x"], box["y"], 0]
                box["strokes"].append(xyz.round(4).tolist())
                add_stroke(canvas, xyz, box["pen"])
        canvas.showPage()
    canvas.save()
    pdf = buf.getvalue()
    images = []
    with pdfium.PdfDocument(pdf) as doc:
        for index, page in enumerate(pages):
            src = doc[index]
            try:
                pix = src.render(scale=DPI / 72)
                try:
                    bitmap = pix.to_pil().crop((0, 0, page["width"], page["height"]))
                    png = io.BytesIO()
                    bitmap.save(png, format="PNG", dpi=(DPI, DPI))
                    images.append(png.getvalue())
                finally:
                    pix.close()
            finally:
                src.close()
    return pdf, images
