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
from reportlab.pdfgen.canvas import Canvas
from scipy import ndimage

from inkleaf import paper
from inkleaf.capture import read_capture
from inkleaf.generator import Generator, stable_seed
from inkleaf.geometry import vary
from inkleaf.layout import HEIGHT, LOW, NO_END, NO_START, WIDTH, break_before, extent
from inkleaf.render import DPI, add_stroke, correction

from . import LOCAL, PROFILE
from .calibration import correct
from .formula import equations
from .masks import centered, contours, crop, draw_prediction, outline, render_masks
from .motion import load_motion
from .notation import LETTERS, PLAIN, Notation
from .style import ShapeModel
from .weight import balance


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


def draw_glyph(c, item, ink):
    c.setFillColorRGB(*ink)
    if "parts" in item:
        for part in item["parts"]:
            c.saveState()
            c.translate(part["x"], part["y"])
            c.scale(part["scale"], part["scale"] * part.get("stretch", 1.0))
            draw_glyph(c, part, ink)
            c.restoreState()
    elif "rule" in item:
        # Nested fractions and radicals already inherit the parent transform.
        f = item["scale"]
        add_stroke(c, item["rule"] * [item["width"] / f, item["height"] / f, 1], item["weight"])
    elif "paths" in item:
        paint(c, item["paths"])
    elif "ink_strokes" in item:
        c.translate(0.037, 0.037)
        for stroke in item["ink_strokes"]:
            add_stroke(c, stroke, item.get("pen_width", 0.075))
    else:
        outline(c, item["shapes"], ink)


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


def perturb(paths, opts, index):
    phase = random.Random(stable_seed(opts.seed, index)).uniform(-3, 3)
    amp = (opts.roughness / 100) ** 0.5 * 0.37

    def shift(cmd):
        values = np.array(cmd[1:]).reshape(-1, 2)
        return [cmd[0], *(values + amp * np.sin(phase + values[:, ::-1] * 0.4)).ravel()]

    return [[odd, [shift(cmd) for cmd in commands]] for odd, commands in paths]


def manuscript(text, glyphs, opts):
    """Preserve a complete expression in adjacent cells instead of indexing TeX tokens."""
    pages = []
    em = opts.em
    row = 0
    start = 0
    for para in text.split("\n"):
        col = 0
        items = []

        def flush(row, items, start=start):
            page, line = divmod(row, 20)
            while len(pages) <= page:
                pages.append([])
            if items:
                _, top, side = paper.cell(WIDTH, line, 0)
                pages[page].append(
                    (top + side / 2, opts.heading and start == 0 and "\n" in text, items)
                )

        pos = start
        while pos < start + len(para):
            g = glyphs.get(pos)
            _, _, side = paper.cell(WIDTH, 0, 0)
            count = 1
            if g and "parts" in g:
                count = min(20, max(1, int(np.ceil(em * g["width"] / side + 0.25))))
            if col + count > 20:
                flush(row, items)
                row += 1
                items = []
                col = 0
            if g:
                item = g.copy()
                if count == 1:
                    x, y, factor = paper.cell_fit(
                        WIDTH, row % 20, col, em * g["width"], em * g["height"], opts, pos
                    )
                else:
                    x, y, _ = paper.cell(WIDTH, row % 20, col)
                    factor = min(
                        1,
                        side * 0.94 / (em * g["height"]),
                        side * (count - 0.16) / (em * g["width"]),
                    )
                    x += (count * side - g["width"] * factor * em) / 2
                    y += (side - g["height"] * factor * em) / 2
                for key in ("width", "height", "scale"):
                    item[key] *= factor
                items.append(dict(item, x=x, y=y))
            col += count
            pos = g.get("end", pos + 1) if g else pos + 1
        flush(row, items)
        row += 1
        start += len(para) + 1
    return pages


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
    def __init__(self, directory=LOCAL, *, motion=True):
        folder = directory / "pdf"
        self.motion_path = folder / "motion.pt" if motion else None
        self.motion_loaded = False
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
        self.notation = Notation(folder, self.sha)
        self.index_sha = doc.get("index_sha256")
        if "model" in stats["unseen"] and (
            stats["sha256"] != self.sha or stats.get("index_sha256") != self.index_sha
        ):
            stats = json.loads(PROFILE.read_text())
        state = stats["unseen"].get("model")
        self.model = ShapeModel.load(state) if state else None
        self.records = doc["samples"]
        self.samples = {v["i"]: v for v in self.records}
        self.pool = defaultdict(list)
        group = defaultdict(list)
        for v in self.records:
            self.pool[v["ch"]].append(v)
            group[v["row"]].append(v)
        self.em = median(max(v["w"], v["h"]) for v in self.records) if self.records else 14.0
        self.row_scale = {}
        for row, vs in group.items():
            # Small margin notes and large headings must work in the same line.
            # Apply one isotropic scale to the row, leaving the PDF paths untouched.
            sizes = [max(v["w"], v["h"]) for v in vs if v["ch"] not in "一二三"]
            typical = median(sizes) if sizes else self.em
            self.row_scale[row] = float(np.clip(self.em / typical, 0.69, 1.58))
            mid = median(r["y"] + r["h"] / 2 for r in vs)
            for v in vs:
                v["dy"] = float(np.clip(v["y"] + v["h"] / 2 - mid, -2.15, 2.15))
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
            if ch in LETTERS:
                self.notation.personal[ch].append(paths)
            else:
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

    def predict(self, omitted, seed, roughness=0):
        if self.fallback is None:
            generator = Generator()
            if self.motion_path is not None:
                self.motion_loaded = load_motion(self.motion_path, self, generator)
            self.fallback = generator
        glyphs, _ = self.fallback.generate(omitted, seed, roughness=5 + roughness)
        masks = render_masks([g.paths for g in glyphs.values()], draw_prediction)
        result = {}
        for (i, g), mask in zip(glyphs.items(), masks, strict=True):
            ch = g.char
            rng = random.Random(stable_seed(seed, i))
            ink = centered(mask)
            if g.source in ("guided", "sdt", "structure"):
                if self.model:
                    # Keep the learned 0.4 outline sharp when tracing its contour layers.
                    ink = ndimage.gaussian_filter(self.model.correct(ink), 0.35)
                    ink = np.clip(0.4 + 2.4 * (ink - 0.4), 0, 1)
                else:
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
                "shapes": contours(ink, solid="\u4e00" <= ch <= "\u9fff"),
            }
        return result

    def make(self, text, seed, roughness=0):
        omitted = "".join(
            " "
            if ch in self.pool or ch in self.derived or ch in self.personal or ch in PLAIN
            else ch
            for ch in text
        )
        pred = self.predict(omitted, seed, roughness) if omitted.strip() else {}
        last = {}
        out = {}
        first = text.find("\n")
        active = 0
        for i, ch in enumerate(text):
            if ch.isspace():
                active = 0
                continue
            rng = random.Random(stable_seed(seed, i))
            if ch in PLAIN and ch not in self.personal:
                v = self.notation.glyph(ch, seed, i, last.get(ch))
                last[ch] = v["reference"]
                out[i] = v
                active = 0
                continue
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
                v = vary(rng.choice(self.personal[ch]), stable_seed(seed, i), "trace", roughness)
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
                    return (
                        0.58 * (phrase - 1)
                        + 0.42 * isref
                        + 0.52 * match
                        - 0.30 * s.get("blue", False)
                        + rng.random()
                    )

                s = max(group, key=score)
                active = self.run_length(s, text[i : i + 5]) - 1
            sid = s["i"]
            last[ch] = sid
            scale = self.row_scale.get(s["row"], 1.0) / self.em
            length = max(s["w"], s["h"])
            limits = (0.44, 0.91) if ch in "一二三" else (0.75, 1.32)
            scale = float(np.clip(scale * length, *limits)) / length * rng.uniform(0.984, 1.016)
            gap = self.gap + rng.uniform(-0.5, 0.6)
            dy = s.get("dy", 0) * scale + rng.uniform(-0.018, 0.018)
            prev = out.get(i - 1)
            if (
                prev
                and sid > 0
                and prev["source"] == "pdf"
                and prev["reference"] == sid - 1
                and self.samples[sid - 1]["row"] == s["row"]
            ):
                a = self.samples[sid - 1]
                gap = (s["x"] - a["x"] - a["w"]) * self.row_scale[s["row"]]
                dy = prev["shift"] + s["dy"] * scale - a["dy"] * prev["scale"]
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
        masked, formulas = equations(text, self.notation, opts.seed)
        glyphs = balance(self.make(masked, opts.seed, opts.roughness), draw_glyph)
        # Scripts have a different physical line weight from the same glyph in the body.
        parts = (part for run in formulas.values() for part in run["parts"])
        corrected = iter(balance(dict(enumerate(parts)), draw_glyph).values())
        for run in formulas.values():
            run["parts"] = list(itertools.islice(corrected, len(run["parts"])))
        glyphs = dict(sorted((glyphs | formulas).items()))
        for i, g in glyphs.items():
            if opts.position != 10 and g["source"] != "formula":
                drift = random.Random(stable_seed(opts.seed, i)).uniform(-0.15, 0.15)
                g["shift"] = (
                    g["shift"] * min(1.0, opts.position / 10)
                    + drift * max(0, opts.position - 10) / 90
                )
            if opts.roughness and g["source"] in ("pdf", "component"):
                g["paths"] = perturb(g["paths"], opts, i)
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
                x = left
                current = []
                for i in ids[start:]:
                    item = glyphs[i].copy()
                    if current:
                        prev = current[-1]
                        gap = item["gap"] + sum(
                            0.45 if ch != "　" else 1
                            for ch in text[prev.get("end", prev["index"] + 1) : i]
                        )
                    else:
                        gap = 0 if start else min(4, (i - offset) * 0.45)
                    x += gap * em
                    if not current and "parts" in item and item["width"] * em > right - x:
                        ratio = (right - x) / (em * item["width"])
                        if ratio < 0.42:
                            raise ValueError("公式太长，请在等号或加号处拆成两行")
                        for key in ("scale", "width", "height", "shift"):
                            item[key] *= ratio
                    item.update(x=x)
                    x += item["width"] * em
                    current.append(item)
                    if x > right:
                        current = current[: break_before(text, [a["index"] for a in current])]
                        break
                above = max(v["height"] * 0.5 - v["shift"] for v in current)
                below = max(v["height"] * 0.5 + v["shift"] for v in current)
                extra = max(0.0, above - 0.81)
                baseline += extra * em
                if (above + below) * em > HEIGHT - 2 * top - 2 * em:
                    raise ValueError("公式嵌套太高，请拆成多行")
                if baseline + max(1.0, below + 0.13) * em > HEIGHT - top:
                    if pages[-1]:
                        pages.append([])
                    baseline = top + (0.91 + extra) * em
                for item in current:
                    item["y"] = baseline + (item["shift"] - 0.5 * item["height"]) * em
                pages[-1].append((baseline, opts.heading and index == 0 and "\n" in text, current))
                baseline += em * (1.94 + max(0.0, below - 0.81))
                start += len(current)
            offset += len(para) + 1
        heights = [HEIGHT] * len(pages)
        if opts.size == "note":
            y, _, last_line = pages[-1][-1]
            bottom = max(v["y"] + v["height"] * em for v in last_line)
            heights[-1] = min(HEIGHT, int(max(y + em * 1.02, bottom + em * 0.15) + top))
        if opts.paper == "manuscript":
            pages = manuscript(text, glyphs, opts)
            heights = [HEIGHT] * len(pages)
        pdfbuf = io.BytesIO()
        pdf = Canvas(pdfbuf, invariant=1, pageCompression=1)
        pdf.setTitle("墨页 · 笔记试写")
        ink = (0.015, 0.018, 0.025) if opts.ink == "black" else (0.125, 0.24, 0.50)
        manifest = []
        forms = set()
        for n, lines in enumerate(pages):
            h = heights[n]
            rules = [
                paper.Rule(
                    y=baseline + em * 0.41,
                    left=row[0]["x"],
                    right=row[-1]["x"] + row[-1]["width"] * em,
                    highlight=bool(heading),
                    baseline=baseline,
                )
                for baseline, heading, row in lines
            ]
            with paper.page(pdf, WIDTH, h, rules, opts, n):
                for _baseline, _heading, row in lines:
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
                            key = ("math" if item["source"] == "math_pdf" else "sample") + str(
                                item["reference"] + 1
                            )
                            if opts.roughness:
                                key += "_" + str(item["index"])
                            if key not in forms:
                                pdf.beginForm(key, -1, -1, 40, 40)
                                draw_glyph(pdf, item, ink)
                                pdf.endForm()
                                forms.add(key)
                            pdf.doForm(key)
                        else:
                            draw_glyph(pdf, item, ink)
                        pdf.restoreState()
                        if correction(
                            pdf,
                            item["index"],
                            item["char"],
                            x,
                            ty,
                            item["width"] * em,
                            item["height"] * em,
                            opts,
                        ):
                            item["crossed_out"] = True
                        manifest.append(
                            dict(
                                page=n + 1,
                                **{
                                    k: v
                                    for k, v in item.items()
                                    if k not in ("paths", "shapes", "ink_strokes", "parts")
                                },
                            )
                        )
                        if "parts" in item:
                            manifest[-1]["parts"] = [
                                {
                                    k: v
                                    for k, v in part.items()
                                    if k not in ("paths", "shapes", "rule", "ink_strokes")
                                }
                                for part in item["parts"]
                            ]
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
        symbols = [
            p for v in manifest for p in v.get("parts", [v]) if p["source"].startswith("math_")
        ]
        meta = {
            "text": text,
            "settings": asdict(opts),
            "source_sha256": self.sha,
            "motion_loaded": self.motion_loaded,
            "dpi": opts.dpi,
            "coordinate_dpi": DPI,
            "heights": heights,
            "hanzi": dict(counts),
            "notation": dict(Counter(p["source"] for p in symbols)),
            "missing_notation": "".join(
                dict.fromkeys(
                    p["char"]
                    for p in symbols
                    if p["char"] in LETTERS and p["source"] in ("math_model", "math_template")
                )
            ),
            "formulas": len(formulas),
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
            clear = opts.background == paper.INK
            bm = src.render(
                scale=paper.render_scale(opts),
                **({"fill_color": (255, 255, 255, 0), "maybe_alpha": True} if clear else {}),
            )
            try:
                buf = io.BytesIO()
                ratio = opts.dpi / DPI
                bm.to_pil().crop((0, 0, round(WIDTH * ratio), round(h * ratio))).save(
                    buf, format="PNG", dpi=paper.output_dpi(opts)
                )
                images.append(buf.getvalue())
            finally:
                bm.close()
                src.close()
    return pdf, images, meta
