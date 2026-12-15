"""Learned notation and the original outlines used for a notebook's mathematical hand."""

import gzip
import json
import random
import string
from collections import defaultdict
from functools import lru_cache

import numpy as np

from inkleaf.generator import stable_seed
from inkleaf.geometry import normalize, vary, width_profile
from inkleaf.symbols import PATHS, symbol

from .masks import centered, contours, crop, draw_prediction, render_masks
from .style import ShapeModel

# Same pen-lift convention as symbols.PATHS. Cover symbols normally traced
# in the original screenshot as well so a notebook works without SDT assets.
SKETCH = {
    "1": "12203028",
    "2": "02103041524335270858",
    "3": "00103041422333444547381807",
    "4": "300555 4148",
    "5": "5010020423334446371706",
    "6": "411103061838474534241304",
    "7": "00604328",
    "8": "3314021120405142331425183847554433",
    "9": "5315040220305143443728",
    "E": "50100858 1444",
    "G": "61301103061848565535",
    "Q": "3011030618385764513020 3659",
    "Y": "003460 3338",
    "Z": "0060240868",
    "g": "43120406182743 43392809",
    "j": "3011 33281909",
    "k": "1008 520646",
    "u": "130618274543 4348",
    "w": "0318334853",
    "y": "03172743 43382909",
    "z": "03530858",
    "+": "034363 3036",
    "-": "0060",
    "=": "0060 0363",
    "(": "3011030618",
    ")": "002132251608",
    "|": "1018",
    "÷": "0363 3030 3636",
    "⇒": "0060 0363 417245",
    "≪": "300438 704478",
    "≫": "003408 407448",
    "ε": "521102132414051738",
    "σ": "53110306183744322171",
    "ρ": "091311304143342405",
    "τ": "0151 312537",
    "η": "1308 13224239",
    "ν": "1317263542",
    "ξ": "4110032212133505183849",
    "ι": "2315162635",
    "ο": "231204061837453322",
    "υ": "0316274543",
    "ς": "42120416274828",
    "Ξ": "0060 1454 0868",
    "Λ": "083068",
    "Υ": "00233138 6323",
    "Θ": "3011030618385764513020 1444",
    "ζ": "11400305273829",
    "χ": "021528 5208",
    "κ": "1308 421548",
    "ψ": "0215375661 4039",
    "Γ": "500008",
    "Π": "08006058",
    "Φ": "0331617356361403 3038",
    "Ψ": "0014265660 3038",
    "∇": "00603800",
    "∂": "10405246381704133446",
    "ℏ": "2018 152343535557 0241",
    "∝": "6213040617376268",
    "∏": "08006068 1070",
    "∈": "60301204163868 0444",
    "∓": "0060 0555 2228",
    "↔": "044484 220426 628466",
    "↦": "024282 0006 608264",
    "∮": "501209 04226445371504",
    "∠": "500858",
    "∥": "1018 4048",
    "∧": "083068",
    "∨": "003860",
    "∅": "3011030618385754513020 7009",
    "°": "2010021323322010",
    "′": "2003",
    "·": "1111",
    "…": "1111 4141 7171",
}
ALIASES = {
    ",": "，",
    ":": "：",
    ";": "；",
    "!": "！",
    "−": "-",
    "＋": "+",
    "＝": "=",
    "∗": "*",
    "⋅": "·",
    "∣": "|",
    "∕": "/",
    "'": "′",
    "ϕ": "φ",
    "ϵ": "ε",
    "µ": "μ",
    "Σ": "∑",
    "ϑ": "θ",
}
LETTERS = string.ascii_letters + string.digits
OPS = "+-=×÷±∓≈≠≤≥→←↔⇒↦∝∈<>≪≫"
MATH = set(SKETCH) | set(PATHS) | set(ALIASES)
PLAIN = set(LETTERS + OPS + "()[]*/|∞∫∑∏√.ℏ∂∇∮−↔∠∅∥°′⋅") | {ch for ch in MATH if "Α" <= ch <= "ω"}
DEFAULT = {
    "gap": 0.11,
    "script": 0.66,
    "fraction": 0.80,
    "num_gap": 0.13,
    "den_gap": 0.14,
    "bar": 0.056,
}


def template(ch):
    if ch not in SKETCH:
        return symbol(ch)
    lines = [np.array(list(map(int, s)), dtype=float).reshape(-1, 2) for s in SKETCH[ch].split()]
    return normalize([width_profile(p) for p in lines])


def extent(ch):
    """A prior for the longer side, in em, before fitting individual letters."""
    if ch in ":：;；":
        return 0.34
    if ch in ".,，·":
        return 0.096 if ch in ".·" else 0.15
    if ch in "′°":
        return 0.25
    if ch in "→←⇒↔↦":
        return 0.85
    if ch in OPS or ch in "*":
        return 0.58
    if ch in "∫∮":
        return 1.48
    if ch in "∑∏":
        return 1.04
    if ch in "()[]{}|∥":
        return 0.83
    if ch in "aceimnorsuvxzαγεκινοπστυω":
        return 0.55 if ch != "i" else 0.69
    if ch in "∞…":
        return 0.85
    if ch == "w":
        return 0.70
    if ch in "gjpqy":
        return 0.70
    return 0.73


def offset(ch, h):
    if ch in ".,，;":
        return 0.295
    if ch in "°′":
        return -0.29
    if ch in OPS or ch in "*/∑∏∫∮|∥()[]{}·∞∂∇:：…":
        return 0.0
    bottom = 0.325 + (0.152 if ch in "gjpqyβγμρφψ" else 0)
    return bottom - 0.5 * h


class Notation:
    def __init__(self, folder, sha=None):
        self.pool = defaultdict(list)
        self.personal = defaultdict(list)
        self.model = None
        self.layout = DEFAULT.copy()
        self.fractions = []
        self.sizes = {}
        self.fallback = lru_cache(maxsize=256)(self._fallback)
        path = folder / "notation.json.gz"
        if not path.is_file():
            return
        with gzip.open(path, "rt", encoding="utf8") as stream:
            result = json.load(stream)
        if sha and result["sha256"] != sha:
            raise ValueError("数理笔迹与当前笔记不匹配，请重新运行 train-math")
        self.model = ShapeModel.load(result["model"])
        self.layout.update(result["layout"])
        self.sizes = result["sizes"]
        self.fractions = result.get("fractions", [])
        for sample in result["samples"]:
            self.pool[sample["ch"]].append(sample)
        for samples in self.pool.values():
            samples.sort(key=lambda s: s["score"], reverse=True)

    def _fallback(self, ch, salt):
        paths = vary(template(ch), salt, "symbol")
        raw = centered(render_masks([paths], draw_prediction)[0])
        learned = self.model is not None and ch not in ".，；：·′°…"
        if learned:
            raw = self.model.correct(raw)
        raw = crop(raw)
        return raw.shape, contours(raw, solid=True), learned

    def fraction_line(self, width, seed, index):
        candidates = sorted(self.fractions, key=lambda s: abs(s["w"] / 13.6 - width))[:5]
        bar = random.Random(stable_seed(seed, index, 11)).choice(candidates)
        sx = width / bar["w"]
        height = min(0.15, self.layout["bar"] * bar["h"] / bar["nib"])
        return {
            "index": index,
            "char": "",
            "source": "bar",
            "paths": bar["paths"],
            "page_in_source": bar["page"],
            "ids": bar["ids"],
            "x": 0.0,
            "y": -height / 2,
            "width": width,
            "height": height,
            "scale": sx,
            "stretch": height / (sx * bar["h"]),
        }

    def glyph(self, ch, seed, index, previous=None):
        key = ALIASES.get(ch, ch)
        rng = random.Random(stable_seed(seed, index, 5))
        span = self.sizes.get(key, extent(key)) * rng.uniform(0.973, 1.028)
        item = {"index": index, "char": ch, "reference": None}
        if key in self.personal:
            paths = rng.choice(self.personal[key])
            width, height = np.ptp(np.concatenate(paths)[:, :2], axis=0) + 0.074
            item.update(ink_strokes=paths, source="math_pen")
        elif key in self.pool:
            choices = self.pool[key]
            # Avoid extreme outliers and consecutive reuse of one pen sample.
            choices = choices[: max(2, min(14, (len(choices) + 1) // 2))]
            eligible = [s for s in choices if s["i"] != previous] or choices
            s = rng.choice(eligible)
            height, width = s["h"], s["w"]
            item.update(
                paths=s["paths"],
                source="math_pdf",
                page_in_source=s["page"],
                reference=s["i"],
                ids=s["ids"],
            )
        else:
            (height, width), shapes, learned = self.fallback(key, rng.randrange(8))
            item.update(shapes=shapes, source="math_model" if learned else "math_template")
        factor = span / max(width, height)
        h = height * factor
        item.update(
            width=width * factor,
            height=h,
            scale=factor,
            gap=self.layout["gap"] * rng.uniform(0.8, 1.17),
            shift=offset(key, h) + rng.uniform(-0.019, 0.019),
        )
        return item
