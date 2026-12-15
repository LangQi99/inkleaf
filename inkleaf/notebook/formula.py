"""Handwritten maths in em coordinates. Parse a small grammar, never execute TeX."""

import re
from dataclasses import dataclass

import numpy as np

from .notation import ALIASES, MATH, OPS

COMMANDS = dict(
    zip(
        [
            "alpha",
            "beta",
            "gamma",
            "delta",
            "epsilon",
            "zeta",
            "eta",
            "theta",
            "kappa",
            "lambda",
            "mu",
            "nu",
            "xi",
            "pi",
            "rho",
            "sigma",
            "tau",
            "phi",
            "chi",
            "psi",
            "omega",
            "Delta",
            "Gamma",
            "Omega",
            "Phi",
            "Psi",
            "Pi",
            "Sigma",
        ],
        "αβγδεζηθκλμνξπρστφχψωΔΓΩΦΨΠΣ",
        strict=True,
    )
)
COMMANDS.update(
    {
        "iota": "ι",
        "omicron": "ο",
        "upsilon": "υ",
        "varsigma": "ς",
        "Theta": "Θ",
        "Xi": "Ξ",
        "Lambda": "Λ",
        "Upsilon": "Υ",
        "varepsilon": "ε",
        "varphi": "φ",
        "vartheta": "θ",
        "infty": "∞",
        "partial": "∂",
        "hbar": "ℏ",
        "nabla": "∇",
        "sum": "∑",
        "prod": "∏",
        "int": "∫",
        "oint": "∮",
        "cdot": "·",
        "times": "×",
        "div": "÷",
        "pm": "±",
        "mp": "∓",
        "le": "≤",
        "leq": "≤",
        "ge": "≥",
        "geq": "≥",
        "ne": "≠",
        "neq": "≠",
        "approx": "≈",
        "propto": "∝",
        "ll": "≪",
        "gg": "≫",
        "to": "→",
        "rightarrow": "→",
        "leftarrow": "←",
        "Rightarrow": "⇒",
        "leftrightarrow": "↔",
        "mapsto": "↦",
        "vert": "|",
        "lvert": "|",
        "rvert": "|",
        "parallel": "∥",
        "dots": "…",
        "ldots": "…",
        "cdots": "…",
        "circ": "°",
        "angle": "∠",
        "emptyset": "∅",
        "prime": "′",
        "ast": "*",
        "varnothing": "∅",
    }
)
COMMANDS["in"] = "∈"
FUNCTIONS = {
    "sin",
    "cos",
    "tan",
    "cot",
    "sec",
    "csc",
    "log",
    "ln",
    "exp",
    "lim",
    "max",
    "min",
    "det",
    "arcsin",
    "arccos",
    "arctan",
    "sinh",
    "cosh",
    "tanh",
}
RAISED = dict(zip("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁽⁾ⁿⁱ", "0123456789+-()ni", strict=True))
LOWERED = dict(
    zip("₀₁₂₃₄₅₆₇₈₉₊₋₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ", "0123456789+-()aehijklmnoprstuvx", strict=True)
)
EXPLICIT = re.compile(r"\$\$(.+?)\$\$|(?<!\$)\$([^$]+?)\$(?!\$)|\\\((.+?)\\\)|\\\[(.+?)\\\]")
IMPLICIT = re.compile(
    r"[a-zA-Z0-9_{}\\^()\[\]+\-*<>=/|'.,: \u0370-\u03ff"
    + re.escape("".join(RAISED) + "".join(LOWERED) + OPS + "×÷∫∑∏√∞∂ℏ∇·−∮∠∅∥°′⋅!")
    + r"]+"
)
TRIGGERS = set("^√∫∮∑∏") | set(RAISED) | set(LOWERED)


@dataclass
class Box:
    width: float
    parts: list
    op: str = ""

    @property
    def top(self):
        return min((v["y"] for v in self.parts), default=0.0)

    @property
    def bottom(self):
        return max((v["y"] + v["height"] for v in self.parts), default=0.0)

    @property
    def height(self):
        return self.bottom - self.top

    def at(self, x, y):
        return [dict(v, x=v["x"] + x, y=v["y"] + y) for v in self.parts]

    def scaled(self, k):
        return Box(
            self.width * k,
            [
                dict(v, **{n: v[n] * k for n in ("x", "y", "scale", "height", "width")})
                for v in self.parts
            ],
            self.op,
        )


def leaf(v):
    return Box(v["width"], [dict(v, x=0.0, y=v["shift"] - v["height"] / 2)], v["char"])


def join(boxes, gap):
    items = []
    x = 0.0
    prev = ""
    for box in boxes:
        if items and box.parts:
            if (prev and prev in "([{") or (box.op and box.op in ")]},，."):
                x += gap * 0.68
            elif (prev and prev in OPS) or (box.op and box.op in OPS):
                x += gap * 1.62
            else:
                x += gap
        items.extend(box.at(x, 0))
        x += box.width
        prev = box.op
    return Box(x, items)


def rule(index, w, weight, kind="bar"):
    if kind == "root":
        # Introduce the hook from the left. It joins the overbar at its high end.
        path = [
            [0.01, 0.57, 0.21],
            [0.12, 0.47, 0.65],
            [0.2, 0.63, 0.82],
            [0.31, 0.95, 0.79],
            [0.385, 0.88, 0.62],
            [0.81, 0.12, 0.76],
            [0.96, 0.028, 0.39],
        ]
    else:
        path = [
            [0.005, 0.42, 0.28],
            [0.14, 0.60, 0.68],
            [0.45, 0.56, 0.74],
            [0.81, 0.47, 0.69],
            [0.996, 0.32, 0.19],
        ]
    return {
        "index": index,
        "char": "",
        "source": kind,
        "rule": np.array(path),
        "weight": weight,
        "x": 0.0,
        "y": 0.0,
        "width": w,
        "height": weight * 1.19,
        "scale": 1.0,
    }


class Parser:
    def __init__(self, source, offset, bank, seed):
        self.source = source
        self.offset = offset
        self.at = 0
        self.bank = bank
        self.layout = bank.layout
        self.seed = seed
        self.last = {}

    def peek(self):
        return self.source[self.at : self.at + 1]

    def space(self):
        while self.peek().isspace():
            self.at += 1

    def error(self, reason):
        raise ValueError(f"公式第 {self.at + 1} 位附近{reason}")

    def glyph(self, ch, index):
        ch = ALIASES.get(ch, ch)
        if ch not in MATH:
            self.error(f"暂不支持「{ch}」")
        v = self.bank.glyph(ch, self.seed, index, self.last.get(ch))
        self.last[ch] = v["reference"]
        return leaf(v)

    def required(self, depth):
        self.space()
        if self.peek() in ("", "}", "^", "_"):
            self.error("缺少参数")
        return self.atom(depth + 1)

    def fraction(self, idx, a, b):
        n = a.scaled(self.layout["fraction"])
        d = b.scaled(self.layout["fraction"])
        w = max(n.width, d.width) + 0.22
        if self.bank.fractions:
            stroke = self.bank.fraction_line(w, self.seed, idx)
        else:
            stroke = rule(idx, w, self.layout["bar"])
            stroke["y"] = -stroke["height"] / 2
        return Box(
            w,
            [
                *n.at((w - n.width) / 2, -self.layout["num_gap"] - n.bottom),
                stroke,
                *d.at((w - d.width) / 2, self.layout["den_gap"] - d.top),
            ],
        )

    def radical(self, idx, arg, root=None):
        h = max(0.83, arg.height + 0.21)
        top = min(arg.top - 0.13, -0.41)
        end = max(arg.bottom + 0.07, top + h)
        height = end - top
        width = min(0.57, max(0.34, height * 0.32))
        lead = max(0.46, width) + (root.width * 0.55 if root else 0)
        base = arg.at(lead, 0)
        if "√" in self.bank.pool:
            hook = self.glyph("√", idx).parts[0]
            # The original radical is its own pen stroke, separate from its overbar.
            hook.update(
                x=lead - width + 0.02,
                y=top,
                width=width,
                height=height,
                scale=hook["scale"] * width / hook["width"],
                stretch=height * hook["width"] / (width * hook["height"]),
            )
        else:
            hook = rule(idx, 0.48, self.layout["bar"] * 1.17, "root")
            hook.update(x=lead - 0.46, y=top, height=end - top)
        line = rule(idx, arg.width + 0.16, self.layout["bar"])
        line.update(x=lead - 0.04, y=top)
        if root:
            base.extend(root.at(0, top + 0.27 - root.bottom))
        return Box(lead + arg.width + 0.12, [hook, line, *base])

    def atom(self, depth):
        if depth > 24:
            self.error("嵌套过深")
        ch = self.peek()
        i = self.offset + self.at
        self.at += 1
        if ch == "{":
            return self.row(depth + 1, "}")
        if ch in ("", "}", "^", "_"):
            self.error("缺少底数或括号不匹配")
        if ch == "√":
            if self.peek() == "(":
                self.at += 1
                value = self.row(depth + 1, ")")
            else:
                value = self.required(depth)
            return self.radical(i, value)
        if ch != "\\":
            return self.glyph(ch, i)
        k = self.at
        while self.peek().isascii() and self.peek().isalpha():
            self.at += 1
        cmd = self.source[k : self.at]
        if not cmd:
            escaped = self.peek()
            self.at += 1
            if escaped in (",", ";", " ", "!"):
                return Box(0.125 if escaped != "!" else 0.0, [])
            if escaped in ("{", "}", "|", "%", "$", "_"):
                return self.glyph(escaped, i)
            self.error("反斜杠后缺少命令")
        if cmd in COMMANDS:
            return self.glyph(COMMANDS[cmd], i)
        if cmd in FUNCTIONS:
            f = join(
                [self.glyph(c, i + j + 1) for j, c in enumerate(cmd)], self.layout["gap"] * 0.68
            )
            f.op = cmd
            return f
        if cmd in ("quad", "qquad"):
            return Box(0.8 if cmd == "quad" else 1.6, [])
        if cmd in ("left", "right", "mathrm", "mathit", "text", "mathbf"):
            return self.required(depth)
        if cmd in ("frac", "tfrac", "dfrac"):
            return self.fraction(i, self.required(depth), self.required(depth))
        if cmd == "sqrt":
            self.space()
            root = None
            if self.peek() == "[":
                self.at += 1
                root = self.row(depth + 1, "]").scaled(0.52)
            return self.radical(i, self.required(depth), root)
        if cmd in ("vec", "bar", "overline", "hat", "dot", "ddot"):
            arg = self.required(depth)
            if cmd in ("bar", "overline"):
                stripe = rule(i, arg.width, 0.048)
                stripe["y"] = arg.top - 0.16
                return Box(arg.width, [stripe, *arg.parts])
            mark = self.glyph({"vec": "→", "hat": "^", "dot": "·", "ddot": "·"}[cmd], i)
            if cmd == "ddot":
                mark = join([mark, mark], 0.12)
            mark = mark.scaled(min(0.8, arg.width / mark.width))
            return Box(
                arg.width,
                [*mark.at((arg.width - mark.width) / 2, arg.top - 0.07 - mark.bottom), *arg.parts],
            )
        self.error(f"暂不支持命令 \\{cmd}")

    def scripts(self, base, depth):
        upper = lower = None
        while True:
            self.space()
            ch = self.peek()
            if ch in ("^", "_"):
                self.at += 1
                script = self.required(depth)
                up = ch == "^"
            elif ch in RAISED or ch in LOWERED:
                up = ch in RAISED
                table = RAISED if up else LOWERED
                chars = []
                while self.peek() in table:
                    chars.append(self.glyph(table[self.peek()], self.offset + self.at))
                    self.at += 1
                script = join(chars, self.layout["gap"])
            else:
                break
            if (upper if up else lower) is not None:
                self.error("同一位置重复标注上下标，请用花括号分组")
            script = script.scaled(self.layout["script"])
            if up:
                upper = script
            else:
                lower = script
        if not upper and not lower:
            return base
        stacked = base.op in ("∑", "∏", "lim")
        sw = max(p.width for p in (upper, lower) if p)
        w = max(base.width, sw) if stacked else base.width + sw + 0.055
        parts = base.at((w - base.width) / 2 if stacked else 0, 0)
        if upper:
            x = (w - upper.width) / 2 if stacked else w - sw
            bottom = base.top - 0.074 if stacked else min(-0.125, base.top + 0.23)
            parts.extend(upper.at(x, bottom - upper.bottom))
        if lower:
            x = (w - lower.width) / 2 if stacked else w - sw
            top = base.bottom + 0.075 if stacked else max(0.14, base.bottom - 0.18)
            parts.extend(lower.at(x, top - lower.top))
        return Box(w, parts, base.op)

    def row(self, depth=0, end=None):
        boxes = []
        while True:
            self.space()
            ch = self.peek()
            if ch == end:
                self.at += 1
                break
            if not ch:
                if end:
                    self.error(f"少了「{end}」")
                break
            boxes.append(self.scripts(self.atom(depth), depth))
        if not any(v.parts for v in boxes):
            self.error("内容为空")
        # Surround built-up fractions and sums with the writer's own delimiters.
        stack = []
        for k, box in enumerate(boxes):
            if box.op in ("(", "["):
                stack.append(k)
            if box.op not in (")", "]") or not stack:
                continue
            opening = stack.pop()
            if k <= opening + 1:
                continue
            inside = boxes[opening + 1 : k]
            top = min(b.top for b in inside)
            bottom = max(b.bottom for b in inside)
            for which in (opening, k):
                side = boxes[which]
                if len(side.parts) != 1 or bottom - top < 1.03:
                    continue
                item = side.parts[0]
                h = bottom - top + 0.14
                item.update(y=top - 0.07, stretch=h / item["height"], height=h)
        return join(boxes, self.layout["gap"])


def spans(line):
    """Keep normal words and numbers on their original source indices."""

    def automatic(start, stop):
        for m in IMPLICIT.finditer(line, start, stop):
            s = m[0].strip()
            if not s or not (
                TRIGGERS.intersection(s) or re.search(r"\\[a-zA-Z]+|[A-Za-z0-9)]_[a-zA-Z0-9{]", s)
            ):
                continue
            a = m.start() + len(m[0]) - len(m[0].lstrip())
            yield a, a + len(s), a, s

    start = 0
    for m in EXPLICIT.finditer(line):
        yield from automatic(start, m.start())
        grp = m.lastindex
        yield m.start(), m.end(), m.start(grp), m[grp]
        start = m.end()
    yield from automatic(start, len(line))


def equations(text, bank, seed):
    masked = list(text)
    runs = {}
    offset = 0
    for line in text.split("\n"):
        for a, b, i, src in spans(line):
            box = Parser(src, offset + i, bank, seed).row()
            masked[offset + a : offset + b] = " " * (b - a)
            runs[offset + a] = {
                "index": offset + a,
                "end": offset + b,
                "char": line[a:b],
                "source": "formula",
                "width": box.width,
                "height": box.height,
                "shift": (box.top + box.bottom) / 2,
                "scale": 1.0,
                "gap": 0.18,
                "parts": box.at(0, -box.top),
                "reference": None,
            }
        offset += len(line) + 1
    return "".join(masked), runs
