"""Match the pen weight of different glyph sources at their final layout scale."""

from itertools import islice

import numpy as np
from scipy import ndimage
from skimage.morphology import skeletonize

from .masks import render_masks

# Measure in em, independently of the export resolution. A glyph can be up to 1.35 em.
EM = 144
SIDE = 208
PEN = 0.072


def edge_shift(mask, area):
    """Estimate a per-side correction, ignoring narrow tips and wide intersections."""
    binary = mask > 0.5
    radii = ndimage.distance_transform_edt(binary)[skeletonize(binary)]
    if not radii.size:
        return 0.0, 0.0
    lo, mid, hi = np.quantile(radii, [0.2, 0.5, 0.8])
    typical = radii[(radii >= lo) & (radii <= hi)]
    # Distance to a background pixel slightly exceeds distance to the actual edge.
    width = (mid + (typical.mean() if typical.size else mid) - 0.7) / EM
    # Leave breathing room inside dense characters. A single horizontal line has a
    # tiny bounding box, so use a minimum area when estimating coverage.
    coverage = mask.sum() / (EM**2 * max(0.6, area))
    target = PEN * (1 - np.clip(0.6 * (coverage - 0.345), 0, 0.08))
    shift = np.clip(0.55 * (target - width), -min(0.016, 0.17 * width), min(0.011, 0.16 * width))
    return float(width), float(shift)


def adjust(item, mask):
    width, shift = edge_shift(mask, item["width"] * item["height"])
    if abs(shift) < 0.001:
        return {}
    if "ink_strokes" in item:
        return {"pen_width": 0.075 * (1 + 2 * shift / width)}

    # Across a straight edge the peak gradient of a blurred step is 1/(sqrt(2π) σ).
    # Near tips, junctions and narrow gaps opposing normals cancel. Keep that damping
    # instead of normalizing each direction and breaking fine joins.
    sigma = 0.019 * EM
    soft = ndimage.gaussian_filter(mask, sigma)
    field = np.stack(np.gradient(soft)[::-1]) * (sigma * np.sqrt(2 * np.pi))
    scale = item["scale"]
    origin = (SIDE - 1 - EM * np.array([item["width"], item["height"]])) / 2

    def move(points):
        coords = (points * (EM * scale) + origin).T[::-1]
        inward = np.column_stack([ndimage.map_coordinates(f, coords, order=1) for f in field])
        return points - inward * (shift / scale)

    if "shapes" in item:
        return {"shapes": [[move(ring) for ring in layer] for layer in item["shapes"]]}

    # Move the original Bézier control points together, retaining the curve commands,
    # subpaths and fill rules. Never rewrite the source library.
    paths = item["paths"]
    flat = (n for _, commands in paths for cmd in commands for n in cmd[1:])
    points = np.fromiter(flat, dtype=float).reshape(-1, 2)
    values = iter(move(points).ravel().tolist())
    return {
        "paths": [
            (odd, [[cmd[0], *islice(values, len(cmd) - 1)] for cmd in commands])
            for odd, commands in paths
        ]
    }


def balance(glyphs, draw):
    """Measure a batch of isolated glyphs before adding rules, highlights or ink color."""

    def probe(c, item, side):
        c.translate((side - item["width"] * EM) / 2, (side - item["height"] * EM) / 2)
        c.scale(item["scale"] * EM, item["scale"] * EM)
        draw(c, item, (0, 0, 0))

    # A PDF sample is a shared form, so correct it only once per document.
    groups = {}
    for i, item in glyphs.items():
        if item.get("source", "").startswith("math_"):
            ref = item.get("reference")
            # Tall brackets and radical hooks are stretched to the expression,
            # so they no longer have an isotropic correction in pen coordinates.
            if "stretch" not in item and 0.19 < max(item["height"], item["width"]) < 1.39:
                key = ("math", ref, round(item["scale"], 3)) if ref is not None else ("glyph", i)
                groups.setdefault(key, []).append(i)
        elif "\u4e00" <= item["char"] <= "\u9fff":
            ref = item["reference"]
            key = ("sample", ref) if ref is not None else ("glyph", i)
            groups.setdefault(key, []).append(i)

    result = glyphs.copy()
    pending = iter(groups.values())
    while batch := list(islice(pending, 60)):
        items = [glyphs[indices[0]] for indices in batch]
        masks = render_masks(items, probe, side=SIDE)
        for indices, item, mask in zip(batch, items, masks, strict=True):
            changes = adjust(item, mask)
            for i in indices:
                result[i] = glyphs[i] | changes
    return result
