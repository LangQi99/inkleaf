"""Fine-tune only the residuals. Targets are annotated image traces, not pen telemetry."""

import argparse
import json
import random
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F
from torch.nn.utils.rnn import pad_sequence

from .adapt import Adapter
from .assets import MODEL_SHA, ROOT, sha256
from .capture import read_capture
from .samples import DATA, extract, statistics_for, traces
from .sdt import Backbone

MODELS = ROOT / "models"


def tokens(strokes):
    """Normalize by arc-length-weighted x deviation as in SDT (Dai et al.)."""
    parts = []
    for stroke in strokes:
        distance = np.r_[0.0, np.linalg.norm(np.diff(stroke[:, :2], axis=0), axis=1).cumsum()]
        steps = np.linspace(0, distance[-1], max(2, round(distance[-1] / 0.068) + 1))
        parts.append(np.stack([np.interp(steps, distance, dim) for dim in stroke.T], 1))
    points = np.concatenate(parts)
    end = np.zeros(len(points), bool)
    end[np.cumsum(list(map(len, parts))) - 1] = True
    delta = np.diff(points[:, :2], axis=0)
    length = np.linalg.norm(delta, axis=1) * ~end[:-1]
    mid = (points[:-1, 0] + points[1:, 0]) * 0.5
    center = np.average(mid, weights=length)
    sigma = np.sqrt(np.average((mid - center) ** 2 + delta[:, 0] ** 2 / 12, weights=length))
    seq = np.zeros((len(points), 6), np.float32)
    seq[:-1, :2] = delta / max(sigma, 0.14)
    seq[:-1, 2] = ~end[1:]
    seq[:-1, 3] = end[1:]
    seq[:-1, 5] = points[1:, 2]
    seq[-1, 4] = 1
    return torch.tensor(seq)


def objective(pred, width, target):
    """Correlated 20-component bivariate Gaussian NLL with padding excluded."""
    pen = target[:, :, 2:5]
    valid = pen.sum(-1) > 0
    moving = valid & (pen[:, :, 2] == 0)
    pi, mx, my, sx, sy, r = pred[:, :, 3:].chunk(6, -1)
    sx, sy = sx.clamp(-5, 3), sy.clamp(-5, 3)
    x = (target[:, :, :1] - mx) * (-sx).exp()
    y = (target[:, :, 1:2] - my) * (-sy).exp()
    rho = r.tanh().clamp(-0.98, 0.98)
    residual = 1 - rho**2
    log_pdf = (
        -(x * x + y * y - 2 * rho * x * y) / (2 * residual)
        - sx
        - sy
        - 0.5 * residual.log()
        - 1.837877
    )
    motion = -torch.logsumexp(pi.log_softmax(-1) + log_pdf, dim=-1)[moving].mean()
    state = F.cross_entropy(pred[:, :, :3][valid], pen[valid].argmax(-1))
    pressure = F.mse_loss(width[moving], target[:, :, 5][moving])
    return motion + 2 * state + 4 * pressure


def fit(steps=100, seed=2026, dest=MODELS, capture=None):
    torch.manual_seed(seed)
    rng = random.Random(seed)
    extra = read_capture(capture) if capture else []
    if extra and dest.resolve() == MODELS.resolve():
        dest = ROOT / "local" / "personal"
    model = Backbone(extra)
    raw = extract()
    group = [
        (s.char, tokens(paths))
        for s, paths in zip(raw, traces(raw), strict=True)
        if s.cjk and s.char in model.printed
    ]
    for ch, paths in extra:
        if ch not in model.printed:
            raise ValueError(f"补充训练仅支持 SDT 字表中的汉字，无法使用「{ch}」")
        seq = tokens(paths)
        if len(seq) > 300:
            raise ValueError(f"「{ch}」轨迹过长，请重新分字")
        group.append((ch, seq))
    targets = pad_sequence([v for _, v in group], batch_first=True)
    adapter = Adapter()
    params = list(adapter.parameters())
    optimizer = torch.optim.AdamW(params, lr=0.0015, weight_decay=0.04)
    fixed = model.features([(ch, seed + i) for i, (ch, _) in enumerate(group)])

    def score():
        with torch.no_grad():
            pred, width = adapter.teacher(model.net, *fixed, targets[:, :, :5])
            return round(objective(pred, width, targets).item(), 6)

    scores = {"0": score()}
    print(f"训练 {len(group)} 个样本，初始目标值 {scores['0']}", flush=True)
    for step in range(1, steps + 1):
        ids = rng.sample(range(len(group)), 8)
        target = targets[ids]
        target = target[:, : int(target[:, :, 2:5].sum((1, 2)).max())]
        features = model.features([(group[i][0], rng.randrange(2**32)) for i in ids])
        seq = target[:, :, :5].clone()
        seq[:, :, :2] += torch.randn_like(seq[:, :, :2]) * 0.012
        pred, width = adapter.teacher(model.net, *features, seq)
        loss = objective(pred, width, target)
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
        optimizer.step()
        if step % 20 == 0 or step == steps:
            scores[str(step)] = score()
            print(step, scores[str(step)], flush=True)
    dest.mkdir(exist_ok=True, parents=True)
    path = dest / "adapter.pt"
    torch.save(adapter.state_dict(), path)
    stats = statistics_for(raw)
    stats.update(
        {
            "seed": seed,
            "steps": steps,
            "training_objective": scores,
            "pressure": "estimated",
            "trainable_parameters": sum(p.numel() for p in params),
            "medians_sha256": sha256(DATA / "medians.json"),
            "lines_sha256": sha256(DATA / "lines.json"),
            "sdt_sha256": MODEL_SHA,
            "adapter_sha256": sha256(path),
        }
    )
    if extra:
        stats["capture_sha256"] = sha256(capture)
        stats["capture_glyphs"] = [(ch, [p.tolist() for p in paths]) for ch, paths in extra]
        stats["pressure"] = "mixed"
    (dest / "profile.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
    print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--dest", type=Path, default=MODELS)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.steps <= 0:
        parser.error("--steps 需大于零")
    fit(**vars(args))
