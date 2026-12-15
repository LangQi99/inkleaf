"""Geometry shared by the generator, local proofreader and renderer."""

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

from .samples import densify


def normalize(paths):
    all_xy = np.concatenate(paths)[:, :2]
    low = all_xy.min(0)
    side = max(np.ptp(all_xy, axis=0).max(), 1e-6)
    return [np.column_stack([(s[:, :2] - low) / side, s[:, 2:]]) for s in paths]


def decode(row, pressure):
    end = np.flatnonzero(row[:, 4])
    n = int(end[0]) if end.size else len(row)
    if n == 0 or not np.isfinite(row[:n]).all():
        return []
    xy = np.vstack(([0.0, 0.0], row[:n, :2].cumsum(0)))
    points = np.column_stack([xy, np.r_[pressure[0], pressure[:n]]])
    paths = np.split(points, np.flatnonzero(row[:n, 3]) + 2)
    paths = [p for p in paths if p.size]
    return normalize(paths)


def width_profile(xy):
    # Generic pen taper for structural templates lacking their own pressure.
    t = np.linspace(0, 1, len(xy))
    return np.column_stack([xy, 0.36 + 0.26 * np.sin((0.09 + t * 0.89) * np.pi)])


def structure(raw):
    return normalize([width_profile(np.asarray(line) * [1.0, -1.0]) for line in raw])


def vary(paths, seed, source, roughness=5):
    if roughness == 0 or stroke_length(paths) < 1e-7:
        return paths
    rng = np.random.default_rng(seed)
    trace = source == "trace"
    slope = rng.normal(0.0 if trace else 0.075, 0.032)
    rot = rng.normal(-0.015, 0.035)
    width = rng.normal(1 if trace else 0.92, 0.037)
    warp = rng.normal(0, 0.012, (2, 2))
    power = rng.normal(1, 0.045)
    result = []
    for path in paths:
        xy = path[:, :2] @ np.array([[width, rot], [-slope - rot, 1.0]])
        xy += np.sin(xy * 4) @ warp + rng.normal(0, 0.009, (1, 2))
        xy += rng.normal(0, 0.005, xy.shape)
        if len(path) >= 4:
            xy = gaussian_filter1d(xy, 0.53, axis=0, mode="nearest")
        pressure = np.clip(path[:, 2] * power + rng.normal(0, 0.03), 0.12, 0.96)
        strength = (roughness / 5) ** 0.5
        xy = path[:, :2] + strength * (xy - path[:, :2])
        pressure = np.clip(path[:, 2] + strength * (pressure - path[:, 2]), 0.12, 0.96)
        result.append(np.column_stack([xy, pressure]))
    return normalize(result)


def cloud(paths, step=0.032):
    return np.concatenate([densify(p[:, :2], step) for p in paths])


def stroke_length(paths):
    return sum(np.linalg.norm(np.diff(p[:, :2], axis=0), axis=1).sum() for p in paths)


def retraces(paths):
    """Find long, nearly coincident runs. A crossing alone is not a retrace."""
    bad, prior = [], []
    for i, p in enumerate(paths):
        samples = densify(p[:, :2], 0.018)
        if prior and len(samples) >= 12:
            close = cKDTree(np.concatenate(prior)).query(samples)[0] < 0.022
            if (
                close.mean() > 0.73
                and np.convolve(close.astype(int), np.ones(11), "valid").max() >= 10
            ):
                bad.append(i + 1)
        prior.append(samples)
    return bad


def quality(paths, template):
    if not paths or stroke_length(paths) < 0.1:
        return 10.0, ["空笔迹"]
    a, b = cloud(paths), cloud(template)
    a -= (a.max(0) + a.min(0)) / 2
    b -= (b.max(0) + b.min(0)) / 2
    da, db = cKDTree(b).query(a)[0], cKDTree(a).query(b)[0]
    ratio = stroke_length(paths) / max(stroke_length(template), 0.01)
    missing = float((db > 0.173).mean())
    excess = float((da > 0.19).mean())
    repeated = retraces(paths)
    score = float(
        da.mean()
        + db.mean()
        + 0.37 * missing
        + 0.25 * excess
        + 0.052 * abs(np.log(max(0.01, ratio)))
        + 0.08 * len(repeated)
    )
    issues = []
    if missing > 0.11 or ratio < 0.66:
        issues.append("结构覆盖不足")
    if excess > 0.15 or ratio > 1.78:
        issues.append("偏离结构")
    if len(template) >= 6 and len(paths) < len(template) * 0.45 and ratio > 1.20:
        issues.append("长距离连笔可能遮挡部件")
    if repeated:
        issues.append(f"疑似回描 {repeated}")
    return score, issues


def guided(template, draft):
    """Preserve all template strokes, borrowing smooth displacement and widths from SDT."""
    if not draft:
        return [width_profile(densify(p[:, :2], 0.07)) for p in template]
    xy = np.concatenate(draft)
    result = []
    for stroke in template:
        sample = densify(stroke[:, :2], 0.061)
        diff = xy[None, :, :2] - sample[:, None, :]
        weights = np.exp(-np.sum(diff**2, axis=2) / 0.024)
        weights /= weights.sum(1, keepdims=True) + 0.18
        shift = (diff * weights[:, :, None]).sum(1)
        moved = sample + gaussian_filter1d(shift, 1.1, axis=0) * 0.68
        pressure = width_profile(moved)[:, 2] + 0.60 * (weights @ (xy[:, 2] - 0.5))
        result.append(np.column_stack([moved, pressure.clip(0.16, 0.9)]))
    return normalize(result)
