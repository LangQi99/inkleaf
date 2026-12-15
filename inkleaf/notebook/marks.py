"""Page-space hand annotations. The bitmap preview is rendered from the same PDF."""

import base64
import io
import math
import random

from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader

from inkleaf.layout import WIDTH

COLORS = {
    "black": "#11151b",
    "red": "#bd4247",
    "blue": "#24538d",
    "green": "#23624c",
    "pink": "#f9cbda",
    "sky": "#c7dff7",
    "yellow": "#fff0a2",
    "mint": "#bee9d9",
}
TINTS = {"pink", "yellow", "sky", "mint"}
STYLES = TINTS | {"red", "blue", "green", "black", "underline", "wave", "circle", "strike"}


def pen(c, seed, op, x, y, x2, y2, color, width):
    rng = random.Random(f"{seed}:{x:.2f}:{y:.2f}")

    def offset(scale=1):
        return rng.uniform(-1, 1) * scale

    def stroke(a, b, u, v, amp=1.4):
        c.bezier(
            a,
            b,
            a + (u - a) * 0.32 + offset(amp),
            b + (v - b) * 0.32 + offset(amp),
            a + (u - a) * 0.73 + offset(amp),
            b + (v - b) * 0.73 + offset(amp),
            u,
            v,
        )

    c.saveState()
    c.setStrokeColor(HexColor(COLORS[color]))
    c.setLineWidth(width)
    c.setLineCap(1)
    c.setLineJoin(1)
    if op == "dash":
        c.setDash(8, 6)
    if op in ("circle", "number"):
        mid = (x + x2) / 2
        cy = (y + y2) / 2
        rx = (x2 - x) / 2
        ry = (y2 - y) / 2
        shape = c.beginPath()
        for k in range(66):
            a = k * math.pi / 32 - 0.76
            u = mid + rx * math.cos(a) + 1.2 * math.sin(3 * a) + offset(0.35)
            v = cy + ry * math.sin(a) + 0.9 * math.cos(2 * a) + offset(0.35)
            (shape.moveTo if k == 0 else shape.lineTo)(u, v)
        c.drawPath(shape)
    elif op == "wave":
        count = max(1, round((x2 - x) / 18))
        for i in range(count):
            a = x + (x2 - x) * i / count
            w = (x2 - x) / count
            c.bezier(a, y, a + w * 0.35, y - 7 + offset(), a + w * 0.65, y + 7 + offset(), a + w, y)
    elif op == "brace":
        gap = (y2 - y) * 0.5
        c.bezier(x2, y, x, y, x + 16, y + gap - 4, x, y + gap)
        c.bezier(x, y + gap, x + 17, y + gap + 3, x, y2, x2, y2)
    elif op == "box":
        for u, v, a, b in ((x, y, x2, y), (x2, y, x2, y2), (x2, y2, x, y2), (x, y2, x, y)):
            stroke(u, v, a + offset(2), b + offset(2))
    elif op == "dot":
        c.setFillColor(HexColor(COLORS[color]))
        c.circle(x, y, width, stroke=0, fill=1)
    else:
        stroke(x, y, x2, y2, 3 if color in TINTS else 1.8)
        if op == "arrow":
            theta = math.atan2(y2 - y, x2 - x)
            length = min(21, math.hypot(y2 - y, x2 - x) * 0.32)
            for delta in (-0.48, 0.41):
                stroke(
                    x2,
                    y2,
                    x2 - length * math.cos(theta + delta),
                    y2 - length * math.sin(theta + delta),
                )
    c.restoreState()


def decode_image(data):
    if not isinstance(data, str) or len(data) > 8_500_000:
        raise ValueError("插图最大 6 MB")
    try:
        raw = base64.b64decode(data, validate=True)
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
            if im.width * im.height > 16_000_000:
                raise ValueError("插图超过 1600 万像素")
            im.thumbnail((2400, 2400))
            return ImageReader(im.convert("RGBA"))
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        raise ValueError("请使用 1600 万像素以内的 PNG、JPG 或 WebP 图片") from exc


def coordinates(item, by_index, heights):
    def point(suffix):
        anchor = item.get("anchor" + suffix)
        x = float(item["x" + suffix])
        y = float(item["y" + suffix])
        n = item["page"] - 1
        if type(anchor) is int and by_index:
            # Deleting a word can move its anchor into whitespace or inside a formula.
            if anchor not in by_index:
                anchor = min(by_index, key=lambda index: abs(index - anchor))
            n, g = by_index[anchor]
            x += g["x"]
            y += g["y"]
        if not math.isfinite(x + y) or type(n) is not int:
            raise ValueError("批注位置无效")
        return min(max(n, 0), len(heights) - 1), x, y

    n, x, y = point("")
    if item["kind"] in ("arrow", "line", "dash"):
        end, a, b = point("2")
        if n != end:
            # Keep the arrowhead attached to its target when a page break separates the ends.
            n = end
            x = a - float(item.get("spanX", 64))
            y = b - float(item.get("spanY", 0))
            if not math.isfinite(x + y):
                raise ValueError("批注位置无效")
        return (
            n,
            min(max(6, x), WIDTH - 6),
            min(max(6, y), heights[n] - 6),
            min(max(6, a), WIDTH - 6),
            min(max(6, b), heights[n] - 6),
        )
    w = float(item["w"])
    h = float(item["h"])
    if not math.isfinite(w + h) or w <= 0 or h <= 0:
        raise ValueError("批注尺寸无效")
    ratio = min(1, (WIDTH - 32) / w, (heights[n] - 32) / h)
    w *= ratio
    h *= ratio
    x = min(max(16, x), WIDTH - w - 16)
    y = min(max(16, y), heights[n] - h - 16)
    return n, x, y, x + w, y + h


class Annotations:
    def __init__(self, objects):
        if not isinstance(objects, list) or len(objects) > 80:
            raise ValueError("一份笔记最多添加 80 项批注")
        self.objects = objects
        self.positions = []
        self.drawings = []

    def resolve(self, engine, opts, pages, heights):
        index = {
            g["index"]: (n, g) for n, page in enumerate(pages) for _, _, row in page for g in row
        }
        for item in self.objects:
            if not isinstance(item, dict) or item.get("kind") not in (
                "arrow",
                "dash",
                "line",
                "note",
                "image",
                "box",
                "circle",
            ):
                raise ValueError("未知批注")
            kind = item["kind"]
            color = item.get("color", "blue")
            if color not in COLORS:
                raise ValueError("批注颜色无效")
            n, x, y, a, b = coordinates(item, index, heights)
            if not (
                0 <= x <= WIDTH
                and 0 <= y <= heights[n]
                and 0 <= a <= WIDTH
                and 0 <= b <= heights[n]
            ):
                raise ValueError("连线已超出纸面，请撤销或调整位置")
            self.positions.append({"page": n + 1, "x": x, "y": y, "x2": a, "y2": b})
            data = None
            if kind == "image":
                data = decode_image(item["data"])
            if kind == "note":
                text = item["text"]
                if not isinstance(text, str) or not text.strip() or len(text) > 120:
                    raise ValueError("每条批注可写 1 到 120 个字")
                data = list(engine.shape(text, opts)[0].values())
                if not data:
                    raise ValueError("请填写批注文字")
            self.drawings.append((n, kind, x, y, a, b, color, data))

    def draw(self, c, page, seed):
        from .writer import draw_glyph

        for n, kind, x, y, a, b, color, data in self.drawings:
            if n != page:
                continue
            if kind == "image":
                c.saveState()
                c.translate(x, b)
                c.scale(1, -1)
                c.drawImage(data, 0, 0, a - x, b - y, preserveAspectRatio=True, mask="auto")
                c.restoreState()
            elif kind == "note":
                width = sum(g["width"] + g["gap"] for g in data)
                top = max(0.45, max(g["height"] / 2 - g["shift"] for g in data))
                bottom = max(0.45, max(g["height"] / 2 + g["shift"] for g in data))
                em = min((a - x) / width, (b - y) / (top + bottom))
                ink = HexColor(COLORS[color]).rgb()
                for g in data:
                    c.saveState()
                    c.translate(
                        x,
                        y + (b - y) / 2 + (g["shift"] + (top - bottom) / 2 - g["height"] / 2) * em,
                    )
                    c.scale(g["scale"] * em, g["scale"] * em)
                    draw_glyph(c, g, ink)
                    c.restoreState()
                    x += em * (g["width"] + g["gap"])
            else:
                pen(c, seed, kind, x, y, a, b, color, 3.2)
