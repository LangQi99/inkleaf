"""Lay out centerlines in 200 dpi page coordinates; validate final ink rectangles."""

import math
import random
import re
from dataclasses import dataclass

from .generator import stable_seed
from .geometry import stroke_length
from .symbols import ALIASES

WIDTH, HEIGHT, MARGIN = 1654, 2339, 104
NO_START = "，。、：；？！’”）》】,.!?;:)]}%"
NO_END = "‘“（《【([{"
LOW = "，。、；,.；;"
SIZE = {
    ".": 0.08,
    "。": 0.185,
    "，": 0.18,
    "、": 0.205,
    "：": 0.44,
    "；": 0.50,
    "？": 0.77,
    "！": 0.75,
    "·": 0.085,
    "…": 0.78,
    "—": 0.94,
    "‘": 0.22,
    "’": 0.22,
    "“": 0.29,
    "”": 0.29,
    "+": 0.46,
    "-": 0.43,
    "=": 0.45,
    "(": 0.71,
    ")": 0.71,
    "/": 0.71,
    "§": 0.84,
    "π": 0.52,
    "一": 0.76,
    "二": 0.77,
    "三": 0.84,
    "十": 0.83,
    "口": 0.66,
    "小": 0.82,
    "人": 0.88,
}


@dataclass
class Settings:
    seed: int = 42
    em: int = 56
    paper: str = "lined"
    ink: str = "black"
    size: str = "note"
    heading: bool = True
    pen: float = 1.0
    background: str = "print"
    dpi: int = 200

    mistake: int = 0
    position: int = 10
    roughness: int = 0

    def __post_init__(self):
        if any(
            type(v) is not int or not 0 <= v <= 100
            for v in (self.mistake, self.position, self.roughness)
        ):
            raise ValueError("手写效果百分比须为 0 到 100 的整数")
        if self.paper not in ("lined", "plain", "grid", "letter", "manuscript"):
            raise ValueError("未知纸张")
        if self.background not in ("print", "photo", "ink"):
            raise ValueError("未知纸张背景")
        if self.ink not in ("black", "blue"):
            raise ValueError("未知墨色")
        if (
            self.size not in ("note", "a4")
            or not 36 <= self.em <= 88
            or not 0.6 <= self.pen <= 1.35
            or self.dpi not in (200, 300, 600)
        ):
            raise ValueError("页面、字号、笔宽或清晰度超出范围")


def extent(g, stats):
    ch = ALIASES.get(g.char, g.char)
    if ch in SIZE:
        size = SIZE[ch]
    elif ch.isdigit():
        size = 0.64
    elif ch.isascii():
        size = 0.58 if ch.islower() else 0.72
    elif ch in stats:
        rec = stats[ch]
        weight = 0.79 if rec["n"] >= 2 else 0.55
        size = 1 + (rec["extent"] - 1) * weight
    elif g.source == "symbol":
        size = 0.72
    else:
        size = min(1.09, 0.85 + stroke_length(g.paths) * 0.031)
    return size


def checked(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError(f"参数 {value!r} 应在 {low} 到 {high} 之间")
    return value


def prepare_plan(plan, text, glyphs):
    if not plan:
        return {}, {}, {}
    scales, gaps, lines = {}, {}, {}
    for k, value in plan.get("glyph_extents_pct", {}).items():
        index = int(k)
        if index not in glyphs:
            raise ValueError(f"字形 {index} 不存在")
        scales[index] = checked(value, 72, 124) / 100
    for pair in plan.get("pair_gaps", []):
        i = pair["after"]
        if i not in glyphs:
            raise ValueError(f"字距位置 {i} 不存在")
        gaps[i] = checked(pair["gap_em"], 0.04, 0.8)
    start = next(iter(glyphs))
    for item in plan.get("lines", []):
        end = item["end"]
        if end not in glyphs or start is None or end < start or "\n" in text[start : end + 1]:
            raise ValueError(f"断行位置 {end} 无效或跨段")
        lines[start] = (
            end,
            checked(item.get("left_em", 0), 0, 5),
            checked(item.get("step_em", 1.95), 1.65, 2.8),
            checked(item.get("gap_em", 0.18), 0.04, 0.6),
        )
        start = next((i for i in glyphs if i > end), None)
    if start is not None:
        raise ValueError("规划未覆盖全部正文")
    return scales, gaps, lines


def break_before(text, current):
    """Avoid orphaned punctuation, a dangling opener and broken short runs."""
    cut = len(current) - 1
    while cut > 1 and (text[current[cut]] in NO_START or text[current[cut - 1]] in NO_END):
        cut -= 1
    word = re.search(r"[a-zA-Z0-9.]+$", text[: current[cut] + 1])
    if word and word.start() > current[0] and word.start() in current:
        cut = current.index(word.start())
    return max(cut, 1)


def layout(text, glyphs, profile, settings, plan=None):
    scales, gaps, planned = prepare_plan(plan, text, glyphs)
    rng = random.Random(settings.seed)
    em = settings.em
    first_end = text.find("\n")
    title = settings.heading and first_end > 0
    motion = (settings.position / 10) ** 0.5
    default_gap = max(0.14, min(profile["gap_em"] * 0.72, 0.26))
    measures = {}
    for i, g in glyphs.items():
        r = random.Random(stable_seed(g.seed, i))
        factor = (
            extent(g, profile["chars"])
            * (1 + motion * r.uniform(-0.05, 0.045))
            * scales.get(i, 1.0)
        )
        if title and i < first_end:
            factor *= 1.065
        scale = em * factor
        bounds = g.bounds * scale
        density = stroke_length(g.paths)
        pen = em * (0.079 - min(density * 0.0035, 0.030)) * settings.pen
        if g.source == "symbol" or g.char.isascii():
            pen *= 0.87
        measures[i] = (scale, float(bounds[0]), float(bounds[1]), pen)
    pages = []
    y = 0

    def fresh():
        nonlocal y
        pages.append({"width": WIDTH, "height": HEIGHT, "lines": [], "glyphs": []})
        y = MARGIN + em * 0.78

    fresh()

    def positions(ids, left, gap):
        pen_x = MARGIN + left * em
        positions = []
        prev = None
        for i in ids:
            _scale, w, _h, pen = measures[i]
            if prev is not None:
                pair = text[prev] + text[i]
                sep = gap
                if any(c.isascii() for c in pair):
                    sep *= 0.70
                if pair[1] in NO_START or pair[0] in NO_END:
                    sep *= 0.58
                sep = gaps.get(prev, sep)
                space = sum(1 if c == "　" else 0.49 for c in text[prev + 1 : i])
                pen_x += em * (sep + space)
            positions.append((i, pen_x + pen * 0.65))
            pen_x += w + pen * 1.30
            prev = i
        return positions, pen_x

    offset = 0
    for paragraph in text.split("\n"):
        ids = [i for i in range(offset, offset + len(paragraph)) if i in glyphs]
        if not ids:
            y += em * 0.98
        cursor = 0
        while cursor < len(ids):
            i = ids[cursor]
            if planned:
                end, left, step, gap = planned[i]
                limit = ids.index(end, cursor) + 1
            else:
                indent = (
                    min(4, sum(1 if c == "　" else 0.5 for c in text[offset:i]))
                    if cursor == 0
                    else 0
                )
                left = indent + motion * rng.uniform(0, 0.19)
                step = 1.97
                gap = default_gap * (1 + motion * rng.uniform(-0.08, 0.045))
                limit = cursor + 1
                while limit < len(ids):
                    current = ids[cursor : limit + 1]
                    if positions(current, left, gap)[1] > WIDTH - MARGIN:
                        limit = cursor + break_before(text, current)
                        break
                    limit += 1
            line = ids[cursor:limit]
            coords, right = positions(line, left, gap)
            if right > WIDTH - MARGIN + 1e-3:
                raise ValueError(f"第 {i} 字起的行越过右边距 {right - WIDTH + MARGIN:.1f}px")
            if y + em * 0.94 > HEIGHT - MARGIN:
                fresh()
            page = pages[-1]
            highlight = bool(title and i < first_end)
            if planned and cursor and text[i] in NO_START:
                raise ValueError(f"第 {i} 字为行首标点")
            page["lines"].append(
                {
                    "start": i,
                    "end": line[-1],
                    "y": round(y, 2),
                    "left": round(coords[0][1], 2),
                    "right": round(right, 2),
                    "highlight": highlight,
                }
            )
            drift = rng.uniform(-0.058, 0.058)
            wave = rng.uniform(0, 6)
            for j, (idx, x) in enumerate(coords):
                g = glyphs[idx]
                scale, w, h, pen = measures[idx]
                center = y + em * motion * (
                    drift * j / len(line)
                    + 0.036 * math.sin(wave + j * 0.52)
                    + rng.uniform(-0.028, 0.028)
                )
                ch = g.char
                if ch.isdigit() or (ch.isascii() and ch.isalpha()):
                    center = y + em * 0.355 - h / 2 + motion * rng.uniform(-0.018, 0.018) * em
                elif ch in LOW:
                    center += 0.314 * em
                elif ch in "’‘“”'\"":
                    center -= 0.33 * em
                elif ch in profile["chars"]:
                    center += (0.5 - profile["chars"][ch]["center"][1]) * 0.29 * em
                item = {
                    "id": idx,
                    "char": ch,
                    "seed": g.seed,
                    "source": g.source,
                    "x": round(x, 3),
                    "y": round(center - h / 2, 3),
                    "w": round(w, 3),
                    "h": round(h, 3),
                    "scale": round(scale, 3),
                    "pen": round(pen, 3),
                }
                page["glyphs"].append(item)
            y += step * em
            cursor = limit
        offset += len(paragraph) + 1
    if settings.size == "note" and pages[-1]["lines"]:
        pages[-1]["height"] = min(
            HEIGHT, math.ceil(pages[-1]["lines"][-1]["y"] + em * 0.92 + MARGIN)
        )
    if settings.paper == "manuscript":
        from . import paper

        boxes = {b["id"]: b for page in pages for b in page["glyphs"]}
        pages = []
        for n, row, chars in paper.manuscript_rows(text):
            while len(pages) <= n:
                pages.append({"width": WIDTH, "height": HEIGHT, "lines": [], "glyphs": []})
            for col, idx in chars:
                box = boxes[idx]
                x, y, factor = paper.cell_fit(WIDTH, row, col, box["w"], box["h"], settings, idx)
                box.update(x=x, y=y)
                for key in ("w", "h", "scale", "pen"):
                    box[key] *= factor
                pages[n]["glyphs"].append(box)
            if chars:
                a, b = boxes[chars[0][1]], boxes[chars[-1][1]]
                pages[n]["lines"].append(
                    {
                        "start": a["id"],
                        "end": b["id"],
                        "left": a["x"],
                        "right": b["x"] + b["w"],
                        "y": paper.cell(WIDTH, row, 0)[1] + paper.cell(WIDTH, row, 0)[2] / 2,
                        "highlight": title and a["id"] < first_end,
                    }
                )
    validate(pages, glyphs)
    return pages


def validate(pages, glyphs):
    seen = []
    for page in pages:
        previous = []
        for box in page["glyphs"]:
            i = box["id"]
            seen.append(i)
            extra = box["pen"] * 0.64
            x, y = box["x"] - extra, box["y"] - extra
            right, bottom = x + box["w"] + 2 * extra, y + box["h"] + 2 * extra
            if not (0 <= x < right <= page["width"] and 0 <= y < bottom <= page["height"]):
                raise ValueError(f"第 {i} 字超出纸面")
            for a, b, c, d, k in previous:
                if x < c and right > a and y < d and bottom > b:
                    raise ValueError(f"第 {i} 字与第 {k} 字重叠")
            previous.append((x, y, right, bottom, i))
    if seen != list(glyphs):
        raise ValueError("存在漏字、重复或顺序错误")
