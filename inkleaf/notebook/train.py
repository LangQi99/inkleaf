"""Fit the local shape correction and evaluate it with disjoint character folds."""

import json
from collections import Counter

import numpy as np
import torch

from inkleaf.assets import ROOT
from inkleaf.generator import Generator

from . import LOCAL
from .calibration import fit, transform
from .masks import centered, dice, draw_prediction, render_masks
from .writer import Notebook, paint


def draw(c, s, side):
    scale = (side - 9) / max(s["w"], s["h"])
    c.translate((side - s["w"] * scale) / 2, (side - s["h"] * scale) / 2)
    c.scale(scale, scale)
    paint(c, s["paths"])


def condition(gen, rows):
    # Use the visual style encoder on the actual outlines, not on guessed skeletons.
    bb = gen.backbone
    refs = [s for s in rows if s["ch"] in bb.printed and not s["blue"]]
    bb.labels = [s["ch"] for s in refs]
    z = torch.tensor(np.stack([s["mask"] for s in refs]))[:, None]
    z = torch.nn.functional.interpolate(
        z, (60, 60), mode="bilinear", align_corners=False, antialias=True
    )
    z = torch.nn.functional.pad(z, (2, 2, 2, 2))
    mem = [bb.net.encode(1 - b, style=True) for b in z.split(64)]
    bb.memory = tuple(torch.cat(b) for b in zip(*mem))
    return gen


def predict(gen, text, seed):
    glyphs, _ = gen.generate(text, seed)
    assert all(g.source in ("sdt", "guided") for g in glyphs.values())
    masks = render_masks([g.paths for g in glyphs.values()], draw_prediction)
    return np.stack([centered(p) for p in masks])


def calibrate(chars, ref, base, folds, target):
    y = torch.tensor(target)[:, None]
    x = torch.tensor(base)[:, None]
    refx = torch.tensor(ref)[:, None]
    out = torch.empty_like(x)
    alt = torch.empty_like(x)
    splits = []
    for k in range(5):
        selected = torch.from_numpy(folds == k)
        params = fit(x[~selected], y[~selected])
        out[selected] = transform(x[selected], params)
        alt[selected] = transform(refx[selected], params)
        splits.append(
            {
                "letters": "".join(c for c, v in zip(chars, folds) if v == k),
                "params": params.tolist(),
            }
        )

    def score(batch):
        pred = np.stack([centered(m[0]) for m in batch.numpy()])
        return dice(pred, target)

    d0 = score(x)
    d1 = score(out)
    d2 = score(refx)
    d3 = score(alt)
    params = fit(x, y)
    return {
        "folds": splits,
        "training": len(chars),
        "params": params.tolist(),
        "baseline": float(d0.mean()),
        "adjusted": float(d1.mean()),
        "references": float(d2.mean()),
        "combined": float(d3.mean()),
        "improved": int((d1 > d0).sum()),
    }


def train(directory=LOCAL):
    torch.set_num_threads(3)
    engine = Notebook(directory)
    if not engine.records:
        raise ValueError("复训前请先用 prepare 导入原笔记")
    rows = engine.records
    masks = render_masks(rows, draw, side=93)
    for row, mask in zip(rows, masks, strict=True):
        row["mask"] = mask
    g = Generator()
    # Entire character identities held out. The original adapter has seen none of these.
    chars = "".join(
        sorted({s["ch"] for s in rows if s["ch"] not in g.traced and s["ch"] in g.backbone.printed})
    )
    target = np.stack([centered(next(s["mask"] for s in rows if s["ch"] == ch)) for ch in chars])
    print(f"留出测试共 {len(chars)} 个不同汉字", flush=True)
    old = predict(g, chars, 42)
    folds = np.random.default_rng(123).permutation(len(chars)) % 5
    alt = np.zeros_like(old)
    for k in range(5):
        letters = "".join(c for c, j in zip(chars, folds) if j == k)
        condition(g, [r for r in rows if r["ch"] not in letters])
        assert not set(letters) & set(g.backbone.labels)
        # Keep the per-position seeds identical across methods, including between folds.
        ans, _ = g.generate("".join(ch if ch in letters else " " for ch in chars), 42)
        pred = render_masks([a.paths for a in ans.values()], draw_prediction)
        for i, m in zip(ans, pred):
            alt[i] = centered(m)
        print(f"第 {k + 1} 组测试完成", flush=True)
    stats = calibrate(chars, alt, old, folds, target)
    test = [c for c in (ROOT / "examples/bands.txt").read_text() if "\u4e00" <= c <= "\u9fff"]
    report = {
        "sha256": engine.sha,
        "count": len(rows),
        "unique": len(engine.pool),
        "pages": Counter(s["page"] for s in rows),
        "test": len(test),
        "matches": sum(ch in engine.pool for ch in test),
        "missing": "".join(sorted(set(test) - engine.pool.keys())),
        "unseen": stats,
    }
    target = directory / "pdf" / "summary.json"
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    tmp.replace(target)
    return stats
