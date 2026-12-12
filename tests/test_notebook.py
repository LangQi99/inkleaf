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
