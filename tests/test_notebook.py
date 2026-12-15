"""The checked-in index and an isolated pen sample suffice to exercise the editor."""

import gzip
import json
import threading
from http.client import HTTPConnection

import pytest

from inkleaf.notebook import PROFILE
from inkleaf.notebook.prepare import prepare, read_index, to_curves


def test_index_contains_identifiers_only():
    sha, rows = read_index()
    profile = json.loads(PROFILE.read_text())
    assert sha == profile["sha256"]
    assert len(rows) == profile["count"] == 646
    assert len({row["ch"] for row in rows}) == 222
    assert all(set(row) == {"i", "ch", "page", "row", "blue", "ids"} for row in rows)
    ids = [(row["page"], seq) for row in rows for seq in row["ids"]]
    assert len(ids) == len(set(ids)) == 3510
    letters = "".join(fold["letters"] for fold in profile["unseen"]["folds"])
    assert len(letters) == len(set(letters)) == 201


def test_different_pdf_preserves_existing_library(tmp_path):
    path = tmp_path / "other.pdf"
    path.write_bytes(b"other")
    saved = tmp_path / "pdf" / "ink.json.gz"
    saved.parent.mkdir()
    saved.write_bytes(b"existing")
    with pytest.raises(ValueError, match="不匹配"):
        prepare(path, tmp_path)
    assert saved.read_bytes() == b"existing"


def test_curve_offsets_and_subpaths():
    items = [("c", (1, 2), (1, 3), (2, 3), (2, 4)), ("l", (2, 4), (3, 4)), ("l", (4, 4), (4, 5))]
    assert to_curves([{"items": items, "even_odd": True}], 1, 2) == [
        [True, [["m", 0, 0], ["c", 0, 1, 1, 1, 1, 2], ["l", 2, 2], ["m", 3, 2], ["l", 3, 3]]]
    ]


def test_repeated_glyphs_and_pagination(tmp_path):
    pytest.importorskip("skimage")
    from inkleaf.layout import Settings
    from inkleaf.notebook.writer import Notebook

    folder = tmp_path / "pdf"
    folder.mkdir()
    paths = [[False, [["m", 0, 0], ["l", 7, 7], ["l", 0, 7]]]]
    rows = [
        {
            "i": i,
            "page": 1,
            "row": 0,
            "ch": "一",
            "x": i * 9,
            "y": 2,
            "w": 7,
            "h": 7,
            "ids": [i],
            "paths": paths,
        }
        for i in range(2)
    ]
    with gzip.open(folder / "ink.json.gz", "wt") as stream:
        json.dump({"sha256": "test", "samples": rows}, stream)
    engine = Notebook(tmp_path)
    pdf, heights, meta = engine.create("一一\n" * 20, Settings(em=88, size="a4"))
    assert pdf.startswith(b"%PDF") and len(heights) > 1
    assert meta["hanzi"] == {"pdf": 40}
    assert meta["missing"] == ""
    assert [v["index"] for v in meta["glyphs"]] == [i for i in range(60) if i % 3 != 2]


def test_capture_is_local_and_reloads(tmp_path):
    pytest.importorskip("skimage")
    from inkleaf.layout import Settings
    from inkleaf.notebook.editor import make_server
    from inkleaf.notebook.writer import Notebook

    points = [
        {"state": "down", "x": 0, "y": 0, "t": 0, "pressure": 0.7},
        {"state": "up", "x": 8, "y": 4, "t": 1, "pressure": 0},
    ]
    payload = {"version": 1, "lines": [{"text": "一", "strokes": [points], "owners": [0]}]}
    with make_server(0, tmp_path) as app:
        thread = threading.Thread(target=app.serve_forever, daemon=True)
        thread.start()
        client = HTTPConnection("127.0.0.1", app.server_port, timeout=10)
        try:
            headers = {"Content-Type": "application/json"}
            for expected in (403, 200, 200):
                client.request("POST", "/add", json.dumps(payload), headers)
                response = client.getresponse()
                response.read()
                assert response.status == expected
                headers["Origin"] = f"http://127.0.0.1:{app.server_port}"
            assert len(app.engine.personal["一"]) == 1
        finally:
            client.close()
            app.shutdown()
            thread.join()
    assert len(list((tmp_path / "captures").glob("*.json"))) == 1
    _, _, meta = Notebook(tmp_path).create("一", Settings())
    assert meta["hanzi"] == {"pen": 1}


def test_character_partition_preserves_comparison_set():
    pytest.importorskip("skimage")
    import numpy as np

    from inkleaf.notebook.train import partition

    prior = json.loads(PROFILE.read_text())["unseen"]
    original = sorted("".join(row["letters"] for row in prior["folds"]))
    chars, splits, count = partition(original + ["外", "鲸", "鲸", "能"], {"能"}, prior)
    assert chars[:count] == "".join(original)
    assert chars.count("鲸") == 1 and splits[chars.index("鲸")] >= 0
    assert chars[-1] == "能" and splits[-1] == -1
    for i, row in enumerate(prior["folds"]):
        assert set(np.array(list(chars))[splits == i]).intersection(original) == set(row["letters"])


def test_style_uses_all_variants_and_roundtrips():
    import torch

    from inkleaf.notebook.style import ShapeModel, aggregate, fit_style

    masks = torch.zeros(3, 1, 64, 64)
    masks[0, :, 10:50, 15:20] = 1
    masks[1, :, 10:50, 35:40] = 1
    masks[2, :, 10:15, 20:50] = 1
    target, moments = aggregate(masks, torch.tensor([0, 0, 1]), 2)
    assert torch.equal(target[0], (masks[0] + masks[1]) / 2)
    assert torch.equal(target[1], masks[2])
    assert torch.isfinite(moments).all()
    with pytest.raises(ValueError, match="原稿"):
        aggregate(masks, torch.tensor([0, 0, 1]), 3)

    x = masks[[0, 2]]
    model = fit_style(x, target, moments, epochs=2)
    loaded = ShapeModel.load(json.loads(json.dumps(model.export(), allow_nan=False)))
    assert torch.equal(model(x), loaded(x))
    assert torch.isfinite(loaded(x)).all()
    assert not torch.equal(model(x), x)


def test_stale_style_weights_are_ignored(tmp_path):
    pytest.importorskip("skimage")
    from inkleaf.notebook.style import ShapeModel
    from inkleaf.notebook.writer import Notebook

    folder = tmp_path / "pdf"
    folder.mkdir()
    stats = json.loads(PROFILE.read_text())
    stats["index_sha256"] = "same"
    stats["unseen"]["model"] = ShapeModel().export()
    (folder / "summary.json").write_text(json.dumps(stats))
    for index in ("same", "different"):
        with gzip.open(folder / "ink.json.gz", "wt") as stream:
            json.dump({"sha256": stats["sha256"], "index_sha256": index, "samples": []}, stream)
        engine = Notebook(tmp_path)
        assert (engine.model is not None) == (index == "same")
