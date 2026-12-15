"""Check the final drawing pass without any personal data or model downloads."""

from copy import deepcopy

import numpy as np
import pytest

pytest.importorskip("skimage")

from inkleaf.notebook.masks import contours, render_masks
from inkleaf.notebook.weight import balance, edge_shift
from inkleaf.notebook.writer import draw_glyph


def raster(items):
    def draw(c, item, side):
        c.translate(side / 2, side / 2)
        c.scale(side * 0.7 * item["scale"], side * 0.7 * item["scale"])
        c.translate(-50, -50)
        draw_glyph(c, item, (0, 0, 0))

    return render_masks(items, draw, side=256)


def test_mixed_weight_preserves_geometry_and_reuses_originals():
    # A tapered Bézier stroke from the notebook and a thin model outline.
    commands = [
        ["m", 0, 45],
        ["c", 25, 45, 75, 44, 100, 44],
        ["l", 100, 56],
        ["l", 0, 55],
        ["l", 0, 45],
    ]
    base = {"char": "一", "width": 1.0, "height": 1.0, "scale": 0.01}
    original = base | {"reference": 7, "paths": [[False, commands]]}
    copy = deepcopy(original)
    mask = np.zeros((100, 100))
    mask[48:53, 10:90] = 1
    prediction = base | {"reference": None, "shapes": contours(mask, solid=True)}
    glyphs = {0: original, 1: prediction, 2: original.copy(), 3: prediction | {"char": "。"}}
    balanced = balance(glyphs, draw_glyph)
    assert balanced[3] is glyphs[3]
    assert original == copy and balanced[0]["paths"] is balanced[2]["paths"]
    assert [v[0] for v in balanced[0]["paths"][0][1]] == ["m", "c", "l", "l", "l"]
    assert all(balanced[j][attr] == glyphs[j][attr] for j in glyphs for attr in base)

    def widths(data):
        return [m[:, 128].sum() for m in raster([data[0], data[1]])]

    thick, thin = widths(glyphs)
    a, b = widths(balanced)
    assert thin < b < a < thick
    assert a - b < 0.5 * (thick - thin)


def test_solid_ink_keeps_counters_and_fine_details():
    mask = np.zeros((100, 100))
    mask[15:85, 15:85] = 1
    mask[20:80, 20:80] = 0
    mask[47:52, 30:70] = 1
    shapes = contours(mask, solid=True)
    assert len(shapes) == 1 and len(shapes[0]) == 3
    assert all(np.array_equal(ring[0], ring[-1]) for ring in shapes[0])
    item = {
        "char": "日",
        "reference": None,
        "scale": 0.01,
        "width": 1,
        "height": 1,
        "shapes": shapes,
    }
    [ink] = raster([balance({0: item}, draw_glyph)[0]])
    assert ink[128, 128] > 0.9
    assert ink[100, 128] == 0
    assert len(contours(mask)) == 4
    assert edge_shift(np.zeros((12, 12)), 1) == (0, 0)


def test_pen_correction_does_not_change_captured_pressure():
    points = np.array([[0, 0, 0.2], [0.4, 0, 0.3], [0.8, 0, 0.1]])
    item = {
        "char": "一",
        "reference": None,
        "ink_strokes": [points.copy()],
        "width": 0.874,
        "height": 0.074,
        "scale": 1.0,
    }
    fixed = balance({0: item}, draw_glyph)[0]
    assert 0.075 < fixed["pen_width"] <= 0.1
    np.testing.assert_array_equal(fixed["ink_strokes"][0], points)
    assert "pen_width" not in item
