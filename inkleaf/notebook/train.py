"""Fit a local contour model. Hold out whole character identities, including their variants."""

import json
from collections import Counter

import numpy as np
import torch

from inkleaf.assets import ROOT
from inkleaf.generator import Generator

from . import LOCAL, PROFILE
from .calibration import transform
from .masks import centered, dice, draw_prediction, render_masks
from .style import aggregate, fit_style
from .writer import Notebook, paint


def draw(c, s, side):
    scale = (side - 9) / max(s["w"], s["h"])
    c.translate((side - s["w"] * scale) / 2, (side - s["h"] * scale) / 2)
    c.scale(scale, scale)
    paint(c, s["paths"])


def rasterize(items, draw_item, side):
    # Keep the PDFium page and the temporary RGBA image bounded even for long notebooks.
    return np.stack(
        [
            centered(mask)
            for start in range(0, len(items), 256)
            for mask in render_masks(items[start : start + 256], draw_item, side=side)
        ]
    )


def partition(letters, traced, profile):
    # Preserve positions (hence sampling seeds) and folds of the original comparison set.
    old = {ch: k for k, f in enumerate(profile["folds"]) for ch in f["letters"]}
    eligible = set(letters) - set(traced)
    known = sorted(eligible.intersection(old))
    extra = sorted(eligible.difference(old))
    train_only = sorted(set(letters).intersection(traced))
    extra_folds = np.random.default_rng(132).permutation(len(extra)) % 5
    folds = np.array([old[c] for c in known] + extra_folds.tolist() + [-1] * len(train_only))
    return "".join(known + extra + train_only), folds, len(known)


def validate(chars, folds, prior_count, inputs, labels, masks, prior):
    lookup = {ch: i for i, ch in enumerate(chars)}
    ids = np.asarray([lookup[ch] for ch in labels])
    x = torch.from_numpy(inputs)[:, None]
    target, moments = aggregate(torch.from_numpy(masks)[:, None], torch.from_numpy(ids), len(x))
    results = []
    previous = torch.empty_like(x)
    corrected = torch.empty_like(x)
    for k in range(5):
        selected = torch.from_numpy(folds == k)
        if not selected.any():
            continue
        model = fit_style(x[~selected], target[~selected], moments[~selected])
        corrected[selected] = model(x[selected])
        # The old calibrator never trained on the extra identities. For the old set, use
        # only its matching out-of-fold parameters, never its full-data parameters.
        for take, params in (
            (selected & (torch.arange(len(x)) < prior_count), prior["folds"][k]["params"]),
            (selected & (torch.arange(len(x)) >= prior_count), prior["params"]),
        ):
            if take.any():
                previous[take] = transform(x[take], torch.tensor(params))
        letters = "".join(c for c, v in zip(chars, folds, strict=True) if v == k)
        results.append({"letters": letters, "examples": int((folds[ids] == k).sum())})
        print(f"第 {k + 1} 折验证完成，留出 {len(letters)} 种字", flush=True)

    n = int((folds >= 0).sum())
    first = np.stack([masks[labels.index(ch)] for ch in chars[:n]])

    def normalize(batch):
        return np.stack([centered(m) for m in batch[:n, 0].numpy()])

    raw, old, new = (normalize(b) for b in (x, previous, corrected))
    original = dice(raw, first)
    before, after = dice(old, first), dice(new, first)

    def variants(batch):
        valid = ids < n
        scores = dice(batch[ids[valid]], masks[valid])
        return float(np.mean(np.bincount(ids[valid], weights=scores) / np.bincount(ids[valid])))

    # Only after computing independent predictions, refit on all pages for inference.
    final = fit_style(x, target, moments)
    stats = {
        "folds": results,
        "training": len(chars),
        "variants": len(labels),
        "tested": n,
        "params": prior["params"],
        "model": final.export(),
        "baseline": float(original.mean()),
        "previous": float(before.mean()),
        "adjusted": float(after.mean()),
        "improved": int((after > before).sum()),
        "all_variants_previous": variants(old),
        "all_variants_adjusted": variants(new),
    }
    if prior_count:
        stats["overlap"] = {
            "tested": prior_count,
            "previous": float(before[:prior_count].mean()),
            "adjusted": float(after[:prior_count].mean()),
            "improved": int((after[:prior_count] > before[:prior_count]).sum()),
        }
    return stats, {
        "chars": chars[:n],
        "raw": raw,
        "previous": old,
        "adjusted": new,
        "target": first,
    }


def save_result(engine, directory, stats, check):
    test = [c for c in (ROOT / "examples/bands.txt").read_text() if "\u4e00" <= c <= "\u9fff"]
    report = {
        "sha256": engine.sha,
        "index_sha256": engine.index_sha,
        "count": len(engine.records),
        "unique": len(engine.pool),
        "pages": Counter(s["page"] for s in engine.records),
        "test": len(test),
        "matches": sum(ch in engine.pool for ch in test),
        "missing": "".join(sorted(set(test) - engine.pool.keys())),
        "unseen": stats,
    }
    folder = directory / "pdf"
    np.savez_compressed(folder / "holdout.npz", **check)
    tmp = folder / "summary.tmp"
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    tmp.replace(folder / "summary.json")


def train(directory=LOCAL):
    torch.set_num_threads(3)
    engine = Notebook(directory)
    if not engine.records:
        raise ValueError("复训前请先用 prepare 导入原笔记")
    gen = Generator()
    prior = json.loads(PROFILE.read_text())["unseen"]
    chars, folds, count = partition(engine.pool, gen.traced, prior)
    if len(set(folds) - {-1}) < 2:
        raise ValueError("可独立验证的字太少，请增加不同汉字")
    print(
        f"共 {len(engine.records)} 份原稿，{len(chars)} 种字，{len({s['page'] for s in engine.records})} 页",
        flush=True,
    )
    masks = rasterize(engine.records, draw, 93)
    labels = "".join(s["ch"] for s in engine.records)
    glyphs, _ = gen.generate(chars, 42)
    inputs = rasterize([g.paths for g in glyphs.values()], draw_prediction, 128)
    stats, check = validate(chars, folds, count, inputs, labels, masks, prior)
    save_result(engine, directory, stats, check)
    return stats
