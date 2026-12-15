"""Rebuild the verified glyph library using PDF object IDs, keeping all curves local."""

import gzip
import json
from collections import defaultdict

import numpy as np

from inkleaf.assets import sha256

from . import INDEX, LOCAL


def to_curves(ss, x0, y0):
    out = []
    for s in ss:
        cmds = []
        pen = None
        for seg in s["items"]:
            if seg[0] not in ("l", "c"):
                raise ValueError("笔画含有未知曲线")
            if seg[1] != pen:
                cmds.append(["m", round(seg[1][0] - x0, 5), round(seg[1][1] - y0, 5)])
            coords = []
            for x, y in seg[2:]:
                coords += [round(x - x0, 5), round(y - y0, 5)]
            cmds.append([seg[0], *coords])
            pen = seg[-1]
        out.append([s["even_odd"], cmds])
    return out


def read_index(path=INDEX):
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["sha256"], [dict(zip(data["columns"], row, strict=True)) for row in data["samples"]]


def prepare(pdf, directory=LOCAL):
    # Prefer the complete local annotations, which are kept next to the outlines.
    index = directory / "pdf" / "index.json"
    if not index.is_file():
        index = INDEX
    expected, records = read_index(index)
    if sha256(pdf) != expected:
        raise ValueError("该 PDF 与分字标注不匹配，请使用最初的 25 页笔记。")
    import pymupdf

    groups = defaultdict(list)
    for rec in records:
        groups[rec["page"]].append(rec)
    with pymupdf.open(pdf) as doc:
        for page, items in groups.items():
            objects = {v["seqno"]: v for v in doc[page - 1].get_cdrawings()}
            for rec in items:
                strokes = [objects[i] for i in rec["ids"] if i in objects]
                if len(strokes) != len(rec["ids"]) or any(s["type"] != "f" for s in strokes):
                    raise ValueError(f"第 {page} 页的笔画编号与标注不符")
                bb = np.array([s["rect"] for s in strokes])
                x, y = bb[:, :2].min(0)
                a, b = bb[:, 2:].max(0)
                rec.update(x=x, y=y, w=a - x, h=b - y, valid=True, paths=to_curves(strokes, x, y))
    folder = directory / "pdf"
    folder.mkdir(exist_ok=True, parents=True)
    target = folder / "ink.json.gz"
    temp = folder / "ink.json.gz.tmp"
    try:
        with gzip.open(temp, "wt", encoding="utf-8", compresslevel=3) as f:
            json.dump(
                {"sha256": expected, "index_sha256": sha256(index), "samples": records},
                f,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target
