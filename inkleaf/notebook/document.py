"""Flow handwritten text, annotations and structured blocks in logical page pixels."""

import itertools
import math
import re
from dataclasses import dataclass
from statistics import median

from inkleaf import paper
from inkleaf.layout import HEIGHT, NO_END, NO_START, WIDTH

from .marks import COLORS, STYLES, TINTS, Annotations, pen

LEFT = 111
RIGHT = WIDTH - 95
ROOM = RIGHT - LEFT
BLOCK = re.compile(r"^(流程图?|分组|树状图|类图)[：:]\s*")
PREFIX = re.compile(r"^(#{1,3}|>|[-*])\s+")
SPAN = re.compile(r"(\$[^$\n]+\$)|(==|\*\*|__|~~)(.+?)\2|\[\[(.+?)\]\]")
KINDS = {"流程": "flow", "流程图": "flow", "分组": "tree", "树状图": "tree", "类图": "class"}


@dataclass
class Line:
    kind: str
    cells: list
    start: int
    end: int


def parse(text):
    """Mask markup without changing character offsets used by the web editor."""
    clean = list(
        text.translate(
            str.maketrans(
                {
                    "•": "·",
                    "●": "·",
                    "▪": "·",
                    "｜": "|",
                    "「": "“",
                    "」": "”",
                    "\u200b": " ",
                    "\ufeff": " ",
                }
            )
        )
    )
    lines = []
    styles = []
    hidden = set()

    def hide(a, b):
        clean[a:b] = " " * (b - a)
        hidden.update(range(a, b))

    off = 0
    for raw in text.split("\n"):
        end = off + len(raw)
        start = off + len(raw) - len(raw.lstrip())
        s = raw.strip()
        off = end + 1
        kind = "text"
        if not s or s == "---":
            hide(start, end)
            lines.append(Line("break" if s else "space", [], start, end))
            continue
        if s.startswith("|") and s.endswith("|") and s.count("|") >= 2:
            if re.fullmatch(r"[| :\-\t]+", s):
                hide(start, end)
                continue
            kind = "table"
        elif (block := BLOCK.match(s)) and "|" in s:
            kind = KINDS[block[1]]
            hide(start, start + block.end())
            start += block.end()
        elif prefix := PREFIX.match(s):
            kind = {
                "#": "title",
                "##": "section",
                "###": "sub",
                ">": "aside",
                "-": "bullet",
                "*": "bullet",
            }[prefix[1]]
            hide(start, start + prefix.end())
            start += prefix.end()
        math_bars = set()
        for m in SPAN.finditer(text, start, end):
            if m[1]:
                math_bars.update(i for i in range(m.start(), m.end()) if text[i] == "|")
                continue
            a, b = m.span(3 if m[2] else 4)
            hide(m.start(), a)
            hide(b, m.end())
            styles.append(
                (
                    a,
                    b,
                    {None: "sky", "==": "yellow", "**": "pink", "__": "underline", "~~": "wave"}[
                        m[2]
                    ],
                )
            )
        cells = []
        if kind in ("table", "tree", "flow", "class"):
            sep = [i for i in range(start, end) if text[i] == "|" and i not in math_bars]
            for j in sep:
                clean[j] = "\n"
            cuts = sep if kind == "table" else [start - 1, *sep, end]
            cells = [(x + 1, y) for x, y in itertools.pairwise(cuts)]
            if not cells or len(cells) > 12:
                raise ValueError("表格和图示每行最多 12 项，请拆分")
        else:
            cells = [(start, end)]
        lines.append(Line(kind, cells, start, end))
    return "".join(clean), lines, styles, hidden


def _rows(items, width, size):
    """Typeset on the measured glyphs, breaking a line only between whole expressions."""
    result = []
    k = 0
    while k < len(items):
        used = 0
        j = k
        while j < len(items):
            g = items[j]
            extra = (g["width"] + (g["gap"] if j != k else 0)) * size
            if j > k and used + extra > width:
                break
            used += extra
            j += 1
        if (
            j < len(items)
            and j > k + 1
            and (items[j]["char"] in NO_START or items[j - 1]["char"] in NO_END)
        ):
            j -= 1
        group = items[k:j]
        length = sum(g["width"] + (g["gap"] if i else 0) for i, g in enumerate(group))
        em = min(size, width / max(length, 0.01))
        if em < 0.36 * size:
            raise ValueError("公式或表格内容太宽，请拆开书写")
        above = max(0.5, max(g["height"] / 2 - g["shift"] for g in group))
        below = max(0.5, max(g["height"] / 2 + g["shift"] for g in group))
        height = max(1.54, above + below + 0.35) * em
        result.append((group, em, length * em, height, (height + (above - below) * em) / 2))
        k = j
    return result


class Document:
    def __init__(self, text, opts, marks=None, objects=None):
        self.text = text
        self.opts = opts
        self.em = opts.em
        self.clean, self.lines, base, self.hidden = parse(text)
        self.objects = Annotations(objects or [])
        self.styles = base
        if marks:
            if not isinstance(marks, list) or len(marks) > 1500:
                raise ValueError("标记过多，请分段书写")
            for m in marks:
                a, b, kind = m["start"], m["end"], m["style"]
                if (
                    type(a) is not int
                    or type(b) is not int
                    or not 0 <= a < b <= len(text)
                    or kind not in STYLES
                ):
                    raise ValueError("选区已改变，请重新标记")
                self.styles.append((a, b, kind))
        self.pages = [[]]
        self.decor = [[]]
        self.y = 84
        self.angles = []
        self.reserved = [[]]

    def next_page(self):
        if self.pages[-1]:
            self.pages.append([])
            self.decor.append([])
            self.reserved.append([])
        self.y = 84

    def reserve(self, height):
        if height > HEIGHT - 162:
            raise ValueError("单行表格或图示超过一页，请拆成多行")
        if self.y + height > HEIGHT - 78:
            self.next_page()

    def stroke(self, op, x, y, a, b, color="black", width=2.45):
        self.decor[-1].append((op, x, y, a, b, color, width))

    def cell(self, span):
        start, end = span
        group = []
        for idx in range(start, end):
            if idx not in self.glyphs:
                continue
            g = self.glyphs[idx]
            if group:
                prev = group[-1]
                gap = sum(
                    1 if self.text[j] == "　" else 0.45
                    for j in range(prev.get("end", prev["index"] + 1), idx)
                    if j not in self.hidden and self.text[j].isspace()
                )
                g["gap"] += gap
            group.append(g)
        return group

    def place(self, row, x, y, *, ruled=False, tint=None, color=None):
        group, em, length, _height, center = row
        ratio = em / self.em
        if tint:
            self.stroke(
                "mark",
                x - 3,
                y + center + 0.11 * em,
                x + length + 3,
                y + center + 0.075 * em,
                tint,
                0.71 * em,
            )
        for j, g in enumerate(group):
            if j:
                x += g["gap"] * em
            g.update(x=x, y=y + center + (g["shift"] - g["height"] / 2) * em)
            if color:
                g["color"] = color
            x += em * g["width"]
            for key in ("height", "width", "scale", "shift"):
                g[key] *= ratio
        self.pages[-1].append((y + center if ruled else None, False, group))

    def paragraph(self, block, first):
        kind = block.kind
        size = self.em * {"title": 1.25, "section": 1.09, "sub": 1.01, "aside": 0.86}.get(kind, 1)
        indent = {"bullet": 54, "aside": 68, "sub": 27}.get(kind, 0)
        x = LEFT + indent
        group = self.cell(block.cells[0])
        if not group:
            return
        rows = _rows(group, RIGHT - x, size)
        header = kind in ("title", "section", "sub")
        if header and not first:
            self.reserve(rows[0][3] + size * 2.5)
            self.y += size * 0.38
        for j, row in enumerate(rows):
            height = row[3] + 0.26 * size
            self.reserve(height)
            cy = self.y + row[4]
            tint = {"section": "sky"}.get(kind)
            if kind == "title" or (first and self.opts.heading and "\n" in self.text):
                tint = "pink" if self.opts.heading else None
            if kind == "bullet" and not j:
                self.stroke("dot", x - 28, cy, 0, 0, "blue", 4.8)
            if kind == "aside":
                self.stroke("line", x - 27, self.y + 3, x - 28, self.y + row[3] - 2, "blue", 3.4)
            self.place(
                row,
                x,
                self.y,
                ruled=True,
                tint=tint,
                color="blue" if kind in ("aside", "sub") else None,
            )
            self.y += height

    def table(self, blocks, diagram=False):
        count = len(blocks[0].cells)
        if not all(len(b.cells) == count for b in blocks):
            raise ValueError("表格各行的列数需要一致")
        grid = [[self.cell(span) for span in b.cells] for b in blocks]
        if diagram:
            grid = [[c] for c in grid[0]]
            count = 1
        size = self.em * 0.88

        def span(g):
            return sum(item["width"] + item["gap"] for item in g)

        weights = [max(2.5, max(map(span, col))) ** 0.62 for col in zip(*grid)]
        width = min(
            ROOM,
            max(
                ROOM * (0.34 if diagram else 0.58),
                sum((max(map(span, col)) + 1.2) * size for col in zip(*grid)),
            ),
        )
        minimum = min(width / count, size * 2)
        widths = [minimum + (width - count * minimum) * w / sum(weights) for w in weights]
        rows = []
        for cells in grid:
            cell_rows = [_rows(items, w - 26, size) for items, w in zip(cells, widths)]
            h = max(size * 1.66, max(sum(r[3] for r in cr) for cr in cell_rows) + size * 0.28)
            rows.append((cell_rows, h))
        height = sum(h for _, h in rows)
        if height < HEIGHT - 200:
            self.reserve(height + size * 0.5)
        self.y += size * 0.22
        for row, (cell_rows, h) in enumerate(rows):
            self.reserve(h + 5)
            x = LEFT + 15 if width < ROOM - 15 else LEFT
            y = self.y
            self.reserved[-1].append((y - 3, y + h + 3))
            self.stroke("line", x, y, x, y + h)
            if not row or not self.pages[-1]:
                self.stroke("line", x, y, x + width, y)
            self.stroke("line", x, y + h, x + width, y + h, width=3 if not row else 2.25)
            for w, cr in zip(widths, cell_rows):
                top = y + (h - sum(r[3] for r in cr)) / 2
                for line in cr:
                    self.place(line, x + (w - line[2]) / 2, top, tint="sky" if not row else None)
                    top += line[3]
                x += w
                self.stroke("line", x, y, x, y + h)
            self.y += h
        self.y += size * 0.45

    def diagram(self, block):
        tree = block.kind == "tree"
        if len(block.cells) < 2 or (not tree and len(block.cells) > 7):
            raise ValueError("流程图每行可放 2 到 7 个节点")
        parts = [self.cell(span) for span in block.cells]
        if not all(parts):
            raise ValueError("请填写每个节点的内容")
        size = 0.89 * self.em
        gap = 67
        count = len(parts)
        width = min(
            ROOM,
            max(
                ROOM * 0.65, sum(max(140, size * (len(g) + 1.1)) for g in parts) + gap * (count - 1)
            ),
        )
        w = (width - gap * (count - 1)) / count
        if tree:
            width = ROOM
            w = width * 0.33
        rows = [
            _rows(items, (width - w - gap if tree and j else w) - 28, size)
            for j, items in enumerate(parts)
        ]
        heights = [sum(r[3] for r in row) for row in rows]
        h = (max(heights[0], sum(heights[1:])) if tree else max(heights)) + 24
        self.reserve(h + 24)
        self.reserved[-1].append((self.y, self.y + h + 24))
        self.y += 12
        cy = self.y + h / 2
        x = LEFT
        ty = cy - sum(heights[1:]) / 2
        for j, (cr, rh) in enumerate(zip(rows, heights)):
            top = ty if tree and j else cy - rh / 2
            if tree:
                if j == 0:
                    self.stroke(
                        "brace", x + w + 10, self.y + 5, x + w + 42, self.y + h - 5, "blue", 3
                    )
                else:
                    ty += rh
            else:
                self.stroke("box", x, self.y, x + w, self.y + h, "blue", 2.8)
                if j:
                    self.stroke("arrow", x - gap + 8, cy, x - 8, cy, "blue", 3)
            for row in cr:
                self.place(
                    row,
                    x + (0 if tree and j else (w - row[2]) / 2),
                    top,
                    tint="mint" if not j else None,
                )
                top += row[3]
            if not tree or j == 0:
                x += w + gap
        self.y += h + 12

    def grid_paragraph(self, block, first):
        """Use contiguous cells for each formula and skip hidden formatting characters."""
        opts, em = self.opts, self.em
        _, top, side = paper.cell(WIDTH, 0, 0)
        step = paper.cell(WIDTH, 1, 0)[1] - top
        pos = block.start if block.kind != "text" else self.text.rfind("\n", 0, block.start) + 1
        while pos < block.end:
            row = max(0, math.ceil((self.y - top) / step - 1e-8))
            if row >= 20:
                self.next_page()
                row = 0
            col = 0
            items = []
            while pos < block.end:
                if pos in self.hidden:
                    pos += 1
                    continue
                g = self.glyphs.get(pos)
                count = 1
                if g and "parts" in g:
                    count = min(20, max(1, math.ceil(em * g["width"] / side + 0.25)))
                if col + count > 20:
                    break
                if g:
                    w, h = em * g["width"], em * g["height"]
                    if count == 1:
                        x, y, factor = paper.cell_fit(WIDTH, row, col, w, h, opts, pos)
                    else:
                        x, y, _ = paper.cell(WIDTH, row, col)
                        factor = min(1, side * 0.94 / h, side * (count - 0.16) / w)
                        x += (count * side - w * factor) / 2
                        y += (side - h * factor) / 2
                    for key in ("width", "height", "scale"):
                        g[key] *= factor
                    g.update(x=x, y=y)
                    items.append(g)
                col += count
                pos = g.get("end", pos + 1) if g else pos + 1
            if items:
                heading = opts.heading and first and "\n" in self.text
                self.pages[-1].append((top + step * row + side / 2, heading, items))
            self.y = top + step * (row + 1)

    def layout(self, engine):
        self.glyphs, formulas = engine.shape(self.clean, self.opts)
        if not self.glyphs:
            raise ValueError("请输入正文后再生成")
        i = 0
        while i < len(self.lines):
            b = self.lines[i]
            i += 1
            if b.kind == "break":
                self.next_page()
            elif b.kind == "space":
                if self.pages[-1]:
                    self.y += self.em * 0.54
            elif b.kind == "table":
                begin = i - 1
                while i < len(self.lines) and self.lines[i].kind == "table":
                    i += 1
                self.table(self.lines[begin:i])
            elif b.kind == "class":
                self.table([b], True)
            elif b.kind in ("flow", "tree"):
                self.diagram(b)
            elif self.opts.paper == "manuscript":
                self.grid_paragraph(b, not any(self.pages))
            else:
                self.paragraph(b, not any(self.pages))
        if not self.pages[-1]:
            self.pages.pop()
            self.decor.pop()
            self.reserved.pop()
            if self.reserved[-1]:
                self.y = self.reserved[-1][-1][1]
        heights = [HEIGHT] * len(self.pages)
        if self.opts.size == "note" and self.opts.paper != "manuscript":
            end = max(
                g["y"] + g["height"] * self.em for _, _, group in self.pages[-1] for g in group
            )
            heights[-1] = min(HEIGHT, max(430, math.ceil(max(end, self.y) + 90)))
        self.style()
        self.objects.resolve(engine, self.opts, self.pages, heights)
        return self.glyphs, formulas, self.pages, heights

    def style(self):
        for n, page in enumerate(self.pages):
            for _, _, group in page:
                for a, b, kind in self.styles:
                    if group[0]["index"] >= b or group[-1].get("end", group[-1]["index"] + 1) <= a:
                        continue
                    chosen = [
                        g for g in group if g["index"] < b and g.get("end", g["index"] + 1) > a
                    ]
                    if not chosen:
                        continue
                    if kind in COLORS and kind not in TINTS:
                        for g in chosen:
                            g["color"] = kind
                        continue
                    x = chosen[0]["x"] - 3
                    x2 = chosen[-1]["x"] + chosen[-1]["width"] * self.em + 3
                    y = min(g["y"] for g in chosen)
                    bottom = max(g["y"] + g["height"] * self.em for g in chosen)
                    cy = median(g["y"] + g["height"] * self.em / 2 for g in chosen)
                    if kind in TINTS:
                        op = ("mark", x, cy + 5, x2, cy + 3, kind, 0.72 * self.em)
                    elif kind == "circle":
                        op = ("circle", x - 7, y - 6, x2 + 6, bottom + 7, "red", 3.2)
                    else:
                        pos = cy if kind == "strike" else bottom + 5
                        op = (kind, x, pos, x2, pos - 1, "red" if kind == "wave" else "blue", 3.2)
                    self.decor[n].append(op)

    def paint(self, c, n, under):
        for op in self.decor[n]:
            if (op[0] == "mark") == under:
                pen(c, self.opts.seed, *op)
        if not under:
            self.objects.draw(c, n, self.opts.seed)
