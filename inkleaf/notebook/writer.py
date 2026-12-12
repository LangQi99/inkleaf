"""Personal notebook edition. All notebook data and outputs stay on this machine."""

import gzip
import io
import itertools
import json
import random
from collections import Counter, defaultdict
from dataclasses import asdict
from statistics import median

import numpy as np
import pypdfium2 as pdfium
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas
from scipy import ndimage

from inkleaf.capture import read_capture
from inkleaf.generator import Generator, stable_seed
from inkleaf.layout import HEIGHT, LOW, NO_END, NO_START, WIDTH, break_before, extent
from inkleaf.render import DPI, add_stroke

from . import LOCAL, PROFILE
from .calibration import correct
from .masks import centered, contours, crop, draw_prediction, outline, render_masks


def paint(c, paths):
    for odd, cmds in paths:
        p = c.beginPath()
        for kind, *values in cmds:
            if kind == "m":
                p.moveTo(*values)
            elif kind == "c":
                p.curveTo(*values)
            elif kind == "l":
                p.lineTo(*values)
            else:
                raise ValueError(kind)
        c.drawPath(p, stroke=0, fill=1, fillMode=int(not odd))


def map_paths(paths, sx, sy, dx=0, dy=0):
    out = []
    for odd, cmds in paths:
        buf = []
        for kind, *vals in cmds:
            buf.append(
                [kind, *[t * sx + dx if j % 2 == 0 else t * sy + dy for j, t in enumerate(vals)]]
            )
        out.append([odd, buf])
    return out


def compose_gong(byid):
    # Standalone 共 and the two 亻 marks from 体. Track this as a synthesis.
    left = byid[506]
    right = byid[344]
    assert left["ids"][:2] == [481, 482] and left["ch"] == "体" and right["ch"] == "共"
    a = map_paths(left["paths"][:2], 0.93, 1.0)
    b = map_paths(right["paths"], 0.88, 1.12, 4.35, 1.0)
    ink = a + b
    xy = np.array([v for _, cmds in ink for op, *vals in cmds for v in zip(vals[0::2], vals[1::2])])
    x, y = xy.min(0)
    w, h = np.ptp(xy, axis=0)
    return {
        "ch": "供",
        "i": -1,
        "page": None,
        "row": None,
        "w": w,
        "h": h,
        "paths": map_paths(ink, 1, 1, -x, -y),
        "components": [
            {
                "ch": "体",
                "part": "亻",
                "page": left["page"],
                "sample": left["i"],
                "ids": left["ids"][:2],
            },
            {"ch": "共", "page": right["page"], "sample": right["i"], "ids": right["ids"]},
        ],
    }


class Notebook:
    def __init__(self, directory=LOCAL):
        folder = directory / "pdf"
        self.captures = directory / "captures"
        library = folder / "ink.json.gz"
        summary = folder / "summary.json"
        stats = json.loads((summary if summary.exists() else PROFILE).read_text())
        if library.exists():
            with gzip.open(library, "rt", encoding="utf-8") as stream:
                doc = json.load(stream)
        else:
            doc = {"sha256": None, "samples": []}

        self.sha = doc["sha256"]
        self.records = doc["samples"]
        self.samples = {v["i"]: v for v in self.records}
        self.pool = defaultdict(list)
        group = defaultdict(list)
        for v in self.records:
            self.pool[v["ch"]].append(v)
            group[v["row"]].append(v)
        for vs in group.values():
            mid = median(r["y"] + r["h"] / 2 for r in vs)
            for v in vs:
                v["dy"] = float(np.clip(v["y"] + v["h"] / 2 - mid, -2.15, 2.15))
        self.em = median(max(v["w"], v["h"]) for v in self.records) if self.records else 14.0
        gaps = [
            b["x"] - a["x"] - a["w"] for vs in group.values() for a, b in itertools.pairwise(vs)
        ]
        self.gap = median(gaps) if gaps else 3.2
        self.derived = (
            {"供": compose_gong(self.samples)} if {344, 506} <= self.samples.keys() else {}
        )
        self.cal = stats["unseen"]["params"]
        self.fallback = None
        self.personal = defaultdict(list)
        for path in sorted(self.captures.glob("*.json")):
            self.update_pen(read_capture(path))

    def update_pen(self, items):
        for ch, paths in items:
            self.personal[ch].append(paths)

    def run_length(self, start, text):
        last = start
        n = 1
        for ch in text[1:5]:
            b = self.samples.get(last["i"] + 1)
            if not b or b["ch"] != ch or b["row"] != last["row"]:
                break
            n += 1
            last = b
        return n

    def predict(self, omitted, seed):
        if self.fallback is None:
            self.fallback = Generator()
        glyphs, _ = self.fallback.generate(omitted, seed)
        masks = render_masks([g.paths for g in glyphs.values()], draw_prediction)
        result = {}
        for (i, g), mask in zip(glyphs.items(), masks, strict=True):
            ch = g.char
            rng = random.Random(stable_seed(seed, i))
            ink = centered(mask)
            if g.source in ("guided", "sdt", "structure"):
                ink = ndimage.gaussian_filter(correct(ink, self.cal), 0.66)
            ink = crop(ink)
            size = extent(g, self.fallback.profile["chars"])
            if ch == "一":
                size = 0.52
            if ch in ".,·":
                size = 0.073
            if ch == "。":
                size = 0.15
            if ch in "：:":
                size = 0.41
            if ch in "，。：,.;:、":
                ink = ndimage.maximum_filter(np.pad(ink, 7), size=11)
            factor = size / max(ink.shape) * rng.uniform(0.984, 1.016)
            gap = float(np.clip(self.gap * 2 + rng.uniform(-0.85, 0.85), 1.0, 7.0)) / (2 * self.em)
            if ch in LOW:
                gap *= 0.45
            shift = (0.255 if ch in LOW else 0.0) + rng.uniform(-0.024, 0.024)
            result[i] = {
                "index": i,
                "char": ch,
                "source": g.source,
                "reference": None,
                "height": ink.shape[0] * factor,
                "width": ink.shape[1] * factor,
                "shift": shift,
                "gap": gap,
                "scale": factor,
                "shapes": contours(ink),
            }
        return result

    def make(self, text, seed):
        omitted = "".join(
            " " if ch in self.pool or ch in self.derived or ch in self.personal else ch
            for ch in text
        )
        pred = self.predict(omitted, seed) if omitted.strip() else {}
        last = {}
        out = {}
        first = text.find("\n")
        active = 0
        for i, ch in enumerate(text):
            if ch.isspace():
                active = 0
                continue
            rng = random.Random(stable_seed(seed, i))
            if i in pred:
                v = pred[i]
                if "\u4e00" <= ch <= "\u9fff":
                    v["gap"] = self.gap / self.em
                    for a in ("scale", "width", "height"):
                        v[a] *= 0.975
                if ch in NO_START or (i and text[i - 1] in NO_END):
                    v["gap"] = 0.09
                out[i] = v
                active = 0
                continue
            if ch in self.personal:
                v = rng.choice(self.personal[ch])
                wh = np.ptp(np.concatenate(v)[:, :2], axis=0)
                out[i] = {
                    "index": i,
                    "char": ch,
                    "source": "pen",
                    "reference": None,
                    "ink_strokes": v,
                    "height": float(wh[1] + 0.074),
                    "width": float(wh[0] + 0.074),
                    "gap": 0.18,
                    "scale": 1.0,
                    "shift": 0.0,
                }
                active = 0
                continue
            if ch in self.derived and ch not in self.pool:
                s = self.derived[ch]
                active = 0
            elif active:
                s = self.samples[out[i - 1]["reference"] + 1]
                active -= 1
                assert s["ch"] == ch
            else:
                group = self.pool[ch]
                if len(group) > 1:
                    group = [s for s in group if last.get(ch) != s["i"]]

                def score(s, i=i, rng=rng):
                    phrase = self.run_length(s, text[i : i + 5])
                    isref = s["page"] == 17
                    match = isref and (s["row"] < 11) == (i < first)
                    return 0.58 * (phrase - 1) + 0.42 * isref + 0.52 * match + rng.random()

                s = max(group, key=score)
                active = self.run_length(s, text[i : i + 5]) - 1
            sid = s["i"]
            last[ch] = sid
            scale = (1 / self.em) * rng.uniform(0.984, 1.016)
            if s.get("blue"):
                scale *= 1.21 if s["ch"] == "未" else 1.11
            gap = self.gap + rng.uniform(-0.5, 0.6)
            dy = s.get("dy", 0) / self.em + rng.uniform(-0.018, 0.018)
            prev = out.get(i - 1)
            if (
                prev
                and sid > 0
                and prev["reference"] == sid - 1
                and self.samples[sid - 1]["row"] == s["row"]
            ):
                a = self.samples[sid - 1]
                scale = prev["scale"]
                gap = s["x"] - a["x"] - a["w"]
                dy = prev["shift"] + (s["dy"] - a["dy"]) * scale
            if i and text[i - 1] in NO_END:
                gap = 1.25
            shape = {
                "index": i,
                "char": ch,
                "source": "pdf" if sid >= 0 else "component",
                "reference": sid,
                "page_in_source": s["page"],
                "paths": s["paths"],
                "width": s["w"] * scale,
                "height": s["h"] * scale,
                "scale": scale,
                "shift": float(dy),
                "gap": float(np.clip(gap, 0.42, 5.3) / self.em),
            }
            if sid >= 0:
                shape["ids"] = s["ids"]
            else:
                shape["components"] = s["components"]
            out[i] = shape
        return out

    def create(self, text, opts):
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n").expandtabs(4)
        if not text.strip():
            raise ValueError("先写一段文字吧")
        glyphs = self.make(text, opts.seed)
        em = opts.em
        pages = [[]]
        top = 78
        left = 135
        right = WIDTH - 66
        baseline = top + em * 0.91
        offset = 0
        for index, para in enumerate(text.split("\n")):
            ids = [i for i in range(offset, offset + len(para)) if i in glyphs]
            if not ids:
                baseline += em * 0.98
            start = 0
            while start < len(ids):
                if baseline + em > HEIGHT - top:
                    if pages[-1]:
                        pages.append([])
                    baseline = top + em * 0.91
                x = left
                current = []
                for i in ids[start:]:
                    item = glyphs[i].copy()
                    if current:
                        gap = item["gap"] + sum(
                            0.45 if ch != "　" else 1 for ch in text[current[-1]["index"] + 1 : i]
                        )
                    else:
                        gap = 0 if start else min(4, (i - offset) * 0.45)
                    x += gap * em
                    item.update(x=x, y=baseline + (item["shift"] - 0.5 * item["height"]) * em)
                    x += item["width"] * em
                    current.append(item)
                    if x > right:
                        current = current[: break_before(text, [a["index"] for a in current])]
                        break
                assert current
                pages[-1].append((baseline, opts.heading and index == 0 and "\n" in text, current))
                baseline += em * 1.94
                start += len(current)
            offset += len(para) + 1
        heights = [HEIGHT] * len(pages)
        if opts.size == "note":
            heights[-1] = min(HEIGHT, int(pages[-1][-1][0] + em * 1.02 + top))
        pdfbuf = io.BytesIO()
        pdf = Canvas(pdfbuf, invariant=1, pageCompression=1)
        pdf.setTitle("墨页 · 笔记试写")
        ink = (0.015, 0.018, 0.025) if opts.ink == "black" else (0.125, 0.24, 0.50)
        manifest = []
        forms = set()
        for n, lines in enumerate(pages):
            h = heights[n]
            pdf.setPageSize((WIDTH * 72 / DPI, h * 72 / DPI))
            pdf.translate(0, h * 72 / DPI)
            pdf.scale(72 / DPI, -72 / DPI)
            pdf.setLineCap(1)
            if opts.paper == "lined":
                pdf.setStrokeColorRGB(0.78, 0.785, 0.80)
                pdf.setLineWidth(1.52)
                rules = [line[0] + em * 0.41 for line in lines]
                if opts.size == "a4":
                    while rules[-1] + 2 * em < h - 47:
                        rules.append(rules[-1] + em * 1.94)
                for y in rules:
                    pdf.line(36, y, WIDTH - 38, y)
            if opts.paper == "grid":
                pdf.setStrokeColor(HexColor("#DAE6E4"))
                pdf.setLineWidth(1)
                for x in np.arange(37, WIDTH - 37, em * 0.73):
                    pdf.line(x, 30, x, h - 30)
                for y in np.arange(30, h - 30, em * 0.73):
                    pdf.line(37, y, WIDTH - 37, y)
            for y, heading, row in lines:
                if heading:
                    pdf.setLineWidth(0.63 * em)
                    pdf.setStrokeColorRGB(0.98, 0.825, 0.872)
                    pdf.line(
                        row[0]["x"] - 4,
                        y + 0.075 * em,
                        row[-1]["x"] + row[-1]["width"] * em + 5,
                        y + 0.049 * em,
                    )
                for item in row:
                    x, ty = item["x"], item["y"]
                    assert (
                        0 <= x
                        and x + item["width"] * em < WIDTH
                        and 0 <= ty
                        and ty + item["height"] * em < h
                    )
                    pdf.saveState()
                    pdf.translate(x, ty)
                    pdf.scale(item["scale"] * em, item["scale"] * em)
                    if "paths" in item:
                        key = "sample" + str(item["reference"] + 1)
                        if key not in forms:
                            pdf.beginForm(key, -1, -1, 40, 40)
                            pdf.setFillColorRGB(*ink)
                            paint(pdf, item["paths"])
                            pdf.endForm()
                            forms.add(key)
                        pdf.doForm(key)
                    elif "ink_strokes" in item:
                        pdf.setFillColorRGB(*ink)
                        pdf.translate(0.037, 0.037)
                        for stroke in item["ink_strokes"]:
                            add_stroke(pdf, stroke, 0.075)
                    else:
                        outline(pdf, item["shapes"], ink)
                    pdf.restoreState()
                    manifest.append(
                        dict(
                            page=n + 1,
                            **{
                                k: v
                                for k, v in item.items()
                                if k not in ("paths", "shapes", "ink_strokes")
                            },
                        )
                    )
            pdf.showPage()
        pdf.save()
        assert [v["index"] for v in manifest] == list(glyphs)
        counts = Counter(v["source"] for v in manifest if "\u4e00" <= v["char"] <= "\u9fff")
        unseen = "".join(
            dict.fromkeys(
                v["char"]
                for v in manifest
                if "\u4e00" <= v["char"] <= "\u9fff" and v["source"] not in ("pdf", "pen")
            )
        )
        meta = {
            "text": text,
            "settings": asdict(opts),
            "source_sha256": self.sha,
            "dpi": DPI,
            "heights": heights,
            "hanzi": dict(counts),
            "missing": unseen,
            "glyphs": manifest,
        }
        return pdfbuf.getvalue(), heights, meta


def compose(engine, text, opts):
    pdf, heights, meta = engine.create(text, opts)
    images = []
    with pdfium.PdfDocument(pdf) as doc:
        assert len(doc) == len(heights)
        for n, h in enumerate(heights):
            src = doc[n]
            bm = src.render(scale=DPI / 72)
            try:
                buf = io.BytesIO()
                bm.to_pil().crop((0, 0, WIDTH, h)).save(buf, format="PNG", dpi=(DPI, DPI))
                images.append(buf.getvalue())
            finally:
                bm.close()
                src.close()
    return pdf, images, meta
