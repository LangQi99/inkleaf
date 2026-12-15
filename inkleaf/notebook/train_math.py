"""Train the separate mathematical hand from labelled PDF pen strokes."""

import gzip
import json
from collections import Counter, defaultdict
from statistics import median

import numpy as np
import torch

from inkleaf.assets import sha256

from . import LOCAL
from .masks import centered, dice, draw_prediction, render_masks
from .notation import ALIASES, DEFAULT, LETTERS, MATH, extent, template
from .prepare import to_curves
from .style import aggregate, fit_style
from .train import draw, rasterize


def extract(pdf, index):
    import pymupdf

    data = json.loads(index.read_text(encoding="utf8"))
    if sha256(pdf) != data["sha256"]:
        raise ValueError("数理标注与原笔记的摘要不一致")
    groups = defaultdict(list)
    for label in data["samples"]:
        ch = label.get("ch")
        ids = label.get("ids")
        page = label.get("page")
        if (
            not isinstance(ch, str)
            or len(ch) != 1
            or ch not in MATH
            or type(page) is not int
            or not isinstance(ids, list)
            or not ids
            or any(type(seq) is not int for seq in ids)
        ):
            raise ValueError(f"数理笔迹标注错误 {ch!r}")
        groups[page].append({"ch": ALIASES.get(ch, ch), "page": page, "ids": ids})
    samples = []
    bars = defaultdict(list)
    with pymupdf.open(pdf) as doc:
        for page, labels in groups.items():
            if not 1 <= page <= len(doc):
                raise ValueError("数理标注中的页码无效")
            objs = {
                s["seqno"]: s
                for s in doc[page - 1].get_cdrawings()
                if s["type"] == "f" and s["fill_opacity"] > 0.94
            }
            used = set()
            for label in labels:
                strokes = []
                for seq in label["ids"]:
                    if seq in used or seq not in objs:
                        raise ValueError(f"第 {page} 页数理笔画 {seq} 重复或缺失")
                    used.add(seq)
                    strokes.append(objs[seq])
                points = np.array([s["rect"] for s in strokes])
                x, y = points[:, :2].min(0)
                w, h = points[:, 2:].max(0) - (x, y)
                if min(w, h) <= 0:
                    raise ValueError("标注含空白笔画")
                samples.append(
                    dict(label, i=len(samples), x=x, y=y, w=w, h=h, paths=to_curves(strokes, x, y))
                )
            for seq, s in objs.items():
                l, t, r, b = s["rect"]
                if (
                    seq not in used
                    and 8 < r - l < 100
                    and 0 < b - t < min(4, (r - l) * 0.17)
                    and max(s["fill"]) < 0.18
                    and all(v[0] in ("c", "l") for v in s["items"])
                ):
                    bars[page].append(s)
    return data["sha256"], samples, bars


def metrics(samples, bars):
    """Robust estimates from collinear pairs, raised/lowered scripts and stacked fractions."""
    rows = defaultdict(list)
    for s in samples:
        rows[s["page"]].append(s)
    obs = defaultdict(list)
    fractions = []
    for page, group in rows.items():
        letters = [s for s in group if s["ch"] in LETTERS + "ΔπΩ"]
        units = [s for s in letters if s["h"] >= 5.5]
        if not units:
            continue
        cap = median([v["h"] for v in units])
        for a in units:
            x = a["x"] + a["w"]
            y = a["y"] + 0.5 * a["h"]
            for b in letters:
                dx = (b["x"] - x) / a["h"]
                if not -0.06 < dx < 0.39:
                    continue
                dy = abs((b["y"] + 0.5 * b["h"] - y) / a["h"])
                ratio = b["h"] / a["h"]
                if 0.01 < dx < 0.37 and dy < 0.22 and 0.76 < ratio < 1.32:
                    obs["gap"].append(0.72 * dx)
                if 0.29 < dy < 0.84 and 0.4 < ratio < 0.81 and b["ch"] in "0123456789ijkmnx":
                    obs["script"].append(ratio)
        for bar in bars[page]:
            l, t, r, b = bar["rect"]
            y = (t + b) / 2
            near = [
                s
                for s in letters
                if l <= s["x"] + 0.5 * s["w"] <= r and 0.39 * cap < s["h"] < 1.24 * cap
            ]
            above = [s for s in near if -1 < y - s["y"] - s["h"] < 0.57 * cap]
            below = [s for s in near if -1 < s["y"] - y < 0.57 * cap]
            if not above or not below:
                continue
            fractions.append(
                {
                    "page": page,
                    "ids": [bar["seqno"]],
                    "w": r - l,
                    "h": b - t,
                    "paths": to_curves([bar], l, t),
                }
            )
            obs["num_gap"].append(0.72 * min(y - s["y"] - s["h"] for s in above) / cap)
            obs["den_gap"].append(0.72 * min(s["y"] - y for s in below) / cap)
            obs["fraction"].append(median(s["h"] for s in above + below) / cap)
    # A tilted fraction line has a much taller bounding box than its nib.
    # Estimate pen width along the middle of the line before stretching it in x.
    if fractions:
        side = 128
        for bar, mask in zip(fractions, render_masks(fractions, draw, side), strict=True):
            nib = (
                float(np.median(mask[:, side // 4 : 3 * side // 4].sum(axis=0)))
                * bar["w"]
                / (side - 9)
            )
            bar["nib"] = max(0.05, nib)
            obs["bar"].append(nib / 13.6)
    layout = DEFAULT.copy()
    for k, v in obs.items():
        center = DEFAULT[k]
        layout[k] = float(
            np.clip((median(v) * len(v) + 8 * center) / (len(v) + 8), 0.82 * center, 1.16 * center)
        )
    return layout, {k: len(v) for k, v in obs.items()}, fractions


def fit(samples):
    letters = sorted({a["ch"] for a in samples})
    if len(letters) < 5:
        raise ValueError("数理模型至少需要五个不同的符号")
    ids = np.array([letters.index(v["ch"]) for v in samples])
    masks = rasterize(samples, draw, 112)
    inputs = rasterize([template(ch) for ch in letters], draw_prediction, 128)
    x = torch.from_numpy(inputs)[:, None]
    target, moments = aggregate(torch.from_numpy(masks)[:, None], torch.from_numpy(ids), len(x))
    folds = np.random.default_rng(735).permutation(len(x)) % 5
    predictions = np.empty_like(inputs)
    for fold in range(5):
        selected = torch.from_numpy(folds == fold)
        model = fit_style(x[~selected], target[~selected], moments[~selected], epochs=38)
        result = model(x[selected])[:, 0].numpy()
        predictions[selected.numpy()] = np.stack([centered(m) for m in result])

    def score(batch):
        values = dice(batch[ids], masks)
        return np.bincount(ids, weights=values) / np.bincount(ids)

    before, after = score(inputs), score(predictions)
    model = fit_style(x, target, moments, epochs=38)
    sizes = {}
    for i, ch in enumerate(letters):
        chosen = np.flatnonzero(ids == i)
        items = [samples[j] for j in chosen]
        sims = dice(masks[chosen], target[i, 0].numpy(), 0.34)
        ratios = [s["w"] / s["h"] for s in items]
        ratio = median(ratios)
        spans = [max(s["w"], s["h"]) / 13.6 for s in items]
        norm = extent(ch)
        sizes[ch] = float(
            np.clip(0.56 * norm + 0.44 * np.quantile(spans, 0.7), 0.89 * norm, 1.11 * norm)
        )
        for j, s in enumerate(items):
            s["score"] = float(
                sims[j]
                - 0.19 * abs(np.log(ratios[j] / ratio))
                - 0.25 * abs(np.log(spans[j] / norm))
            )
    return (
        model.export(),
        sizes,
        {
            "letters": "".join(letters),
            "identities": len(letters),
            "before": float(before.mean()),
            "after": float(after.mean()),
            "improved": int((after > before).sum()),
        },
    )


def train_math(directory=LOCAL, *, pdf=None, index=None):
    folder = directory / "pdf"
    pdf = pdf or folder / "notebook.pdf"
    index = index or folder / "notation-index.json"
    sha, samples, bars = extract(pdf, index)
    layout, observations, fractions = metrics(samples, bars)
    previous = torch.get_num_threads()
    try:
        torch.set_num_threads(min(3, previous))
        state, sizes, validation = fit(samples)
    finally:
        torch.set_num_threads(previous)
    info = {
        "sha256": sha,
        "index_sha256": sha256(index),
        "count": len(samples),
        "pages": Counter(s["page"] for s in samples),
        "sizes": sizes,
        "layout": layout,
        "observations": observations,
        "validation": validation,
    }
    path = folder / "notation.json.gz"
    folder.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    try:
        with gzip.open(tmp, "wt", encoding="utf8", compresslevel=3) as stream:
            json.dump(
                dict(info, model=state, samples=samples, fractions=fractions),
                stream,
                allow_nan=False,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return info
