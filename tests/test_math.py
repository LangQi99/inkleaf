"""Notation is usable and testable without anyone's original notebook."""

import json
import string
import threading
from http.client import HTTPConnection

import pytest

from inkleaf.layout import WIDTH, Settings


@pytest.fixture
def notebook(tmp_path):
    pytest.importorskip("skimage")
    from inkleaf.notebook.writer import Notebook

    return Notebook(tmp_path)


def test_plain_numbers_and_letters_need_no_hanzi_assets(notebook):
    text = string.digits + ".5\n" + string.ascii_uppercase + "\n" + string.ascii_lowercase
    pdf, heights, meta = notebook.create(text, Settings())
    assert pdf.startswith(b"%PDF") and len(heights) == 1
    assert notebook.fallback is None
    assert meta["notation"] == {"math_template": len(text) - 2}
    assert (
        meta["missing_notation"] == string.digits + string.ascii_uppercase + string.ascii_lowercase
    )
    assert "".join(v["char"] for v in meta["glyphs"]) == text.replace("\n", "")
    assert all(v["height"] > 0 and v["width"] > 0 for v in meta["glyphs"])


def test_equations_keep_all_source_indices_and_script_levels(notebook):
    from inkleaf.notebook.formula import equations

    text = "设 $x_1^2$，则 a₁² 与 E=mc²\n" + r"\(\alpha\cdot k\) 和 $$\sqrt[3]{y}$$"
    masked, runs = equations(text, notebook.notation, 83)
    assert len(masked) == len(text)
    assert "".join(masked.split()) == "设，则与和"
    assert len(runs) == 5
    for i, row in runs.items():
        assert text[i : row["end"]] == row["char"]
        for part in row["parts"]:
            assert i <= part["index"] < row["end"]
            assert 0 <= part["x"] <= row["width"] - part["width"] + 1e-6
            assert 0 <= part["y"] <= row["height"] - part["height"] + 1e-6
    for v in list(runs.values())[:2]:
        base, upper, lower = v["parts"]
        assert upper["char"] == "2" and lower["char"] == "1"
        assert upper["y"] < base["y"] < lower["y"]
        assert upper["y"] + upper["height"] < lower["y"]


def test_nested_fraction_radical_and_page_bounds(notebook):
    text = r"$x_{1,2}=\frac{-b\pm\sqrt{b^2-4ac}}{2a}$"
    options = Settings(em=88)
    pdf, heights, meta = notebook.create((text + "\n") * 15, options)
    assert len(heights) > 1 and pdf.startswith(b"%PDF")
    assert meta["formulas"] == len(meta["glyphs"]) == 15
    assert "paths" not in json.dumps(meta, allow_nan=False)
    last = {}
    for row in meta["glyphs"]:
        n = row["page"]
        assert row["y"] >= last.get(n, 0)
        last[n] = row["y"] + row["height"] * options.em
        assert last[n] < heights[n - 1]
        assert row["x"] + row["width"] * options.em < WIDTH
        outer, inner = sorted(
            (v for v in row["parts"] if v["source"] == "bar"), key=lambda part: part["index"]
        )
        c = next(v for v in row["parts"] if v["char"] == "c")
        assert inner["y"] < c["y"] < outer["y"]
        assert c["x"] + c["width"] < inner["x"] + inner["width"]
        assert inner["x"] + inner["width"] < outer["x"] + outer["width"]


@pytest.mark.parametrize(
    "source",
    [r"\frac{x}", r"\sqrt{}", r"\input{x}", "a^^2", "b^2^3", "x_{y", "{" * 25 + "x" + "}" * 25],
)
def test_rejects_bad_formula_without_invoking_tex(notebook, source):
    with pytest.raises(ValueError, match="公式"):
        notebook.create("$" + source + "$", Settings())


def test_local_supplements_reach_body_and_equations(tmp_path, notebook):
    from inkleaf.notebook.editor import make_server
    from inkleaf.notebook.writer import Notebook

    points = [
        {"state": "down", "x": 0, "y": 0, "pressure": 0.7, "t": 0},
        {"state": "up", "x": 8, "y": 10, "pressure": 0, "t": 1},
    ]
    data = {"version": 1, "lines": [{"text": "9Q", "owners": [0, 1], "strokes": [points, points]}]}
    with make_server(0, tmp_path) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        try:
            conn.request("GET", "/formulas")
            assert r"\frac" in json.load(conn.getresponse())["text"]
            conn.request(
                "POST",
                "/add",
                json.dumps(data),
                {
                    "Content-Type": "application/json",
                    "Origin": f"http://127.0.0.1:{server.server_port}",
                },
            )
            assert json.load(conn.getresponse())["ok"]
            assert set(server.engine.notation.personal) == set("9Q")
        finally:
            conn.close()
            server.shutdown()
            thread.join()
    _, _, meta = Notebook(tmp_path).create("9 Q $Q^9$", Settings())
    assert meta["notation"] == {"math_pen": 4}
    assert not meta["missing_notation"] and "ink_strokes" not in json.dumps(meta, allow_nan=False)


def test_train_math_from_labelled_vectors_and_preserve_original_on_error(tmp_path, notebook):
    fitz = pytest.importorskip("pymupdf")
    from inkleaf.assets import sha256
    from inkleaf.notebook.notation import Notation
    from inkleaf.notebook.train_math import train_math
    from inkleaf.notebook.writer import Notebook

    pdf, index = tmp_path / "ink.pdf", tmp_path / "labels.json"
    with fitz.open() as doc:
        page = doc.new_page()
        for x, y in [(20, 20), (20, 36), (40, 20), (52, 20), (64, 20), (76, 20)]:
            page.draw_polyline(
                [(x, y), (x + 4, y + 10), (x + 6, y + 9)], color=None, fill=(0, 0, 0)
            )
        page.draw_polyline([(16, 33), (31, 33), (31, 34), (16, 34)], color=None, fill=(0, 0, 0))
        doc.save(pdf)
    with fitz.open(pdf) as doc:
        ids = [o["seqno"] for o in doc[0].get_cdrawings()]
    labels = [
        {"ch": ch, "ids": [seq], "page": 1} for ch, seq in zip("xy123x", ids[:-1], strict=True)
    ]

    def save(sha):
        index.write_text(json.dumps({"sha256": sha, "samples": labels}))

    save(sha256(pdf))
    info = train_math(tmp_path, pdf=pdf, index=index)
    assert info["count"] == 6 and info["validation"]["identities"] == 5
    assert info["observations"]["fraction"] == 1
    _, _, meta = Notebook(tmp_path).create(r"xx $\frac{x}{y}=9$", Settings())
    assert meta["notation"] == {"math_pdf": 4, "math_model": 2}
    assert meta["glyphs"][0]["reference"] != meta["glyphs"][1]["reference"]
    bar = next(v for v in meta["glyphs"][-1]["parts"] if v["source"] == "bar")
    assert bar["ids"] == ids[-1:] and bar["page_in_source"] == 1
    assert "paths" not in json.dumps(meta, allow_nan=False)
    bank = tmp_path / "pdf" / "notation.json.gz"
    original = sha256(bank)
    with pytest.raises(ValueError, match="不匹配"):
        Notation(tmp_path / "pdf", "different notebook")
    save("wrong")
    with pytest.raises(ValueError, match="摘要"):
        train_math(tmp_path, pdf=pdf, index=index)
    labels.append(labels[0])
    save(sha256(pdf))
    with pytest.raises(ValueError, match="重复"):
        train_math(tmp_path, pdf=pdf, index=index)
    assert sha256(bank) == original


def test_formula_scaling_and_operator_limits(notebook):
    source = (
        r"$\lim_{x\to0}\frac{\sin x}{x}=1$" + "\n" + r"$\sum_{i=1}^n \int_0^\infty x^i e^{-x}\,dx$"
    )
    _, _, meta = notebook.create(source, Settings())
    second = meta["glyphs"][1]["parts"]
    sigma = next(v for v in second if v["char"] == "∑")
    n = next(v for v in second if v["char"] == "n")
    i = next(v for v in second if v["char"] == "i")
    assert n["y"] + n["height"] < sigma["y"] < sigma["y"] + sigma["height"] < i["y"]
    _, _, meta = notebook.create("$" + "=".join(["a"] * 17) + "$", Settings(em=88))
    assert meta["glyphs"][0]["scale"] < 1
    with pytest.raises(ValueError, match="太长"):
        notebook.create("$" + "=".join(["a"] * 80) + "$", Settings(em=88))


def test_manuscript_reserves_formula_cells(notebook):
    text = "0" * 19 + r"$x_1^2=\frac{1}{2}$" + "Z"
    _, _, meta = notebook.create(text, Settings(paper="manuscript"))
    row = meta["glyphs"]
    assert len(row) == 21 and row[19]["source"] == "formula"
    assert row[19]["y"] > row[18]["y"]
    assert row[-1]["x"] > row[19]["x"] + row[19]["width"] * meta["settings"]["em"]
    assert not any("crossed_out" in v for v in row)


def test_export_resolution_and_alpha(notebook):
    import io

    from PIL import Image

    from inkleaf.notebook.writer import compose

    for dpi in [200, 300, 600]:
        _, images, meta = compose(notebook, r"$E=mc^2$", Settings(background="ink", dpi=dpi))
        with Image.open(io.BytesIO(images[0])) as page:
            assert page.size == (round(WIDTH * dpi / 200), round(meta["heights"][0] * dpi / 200))
            assert page.mode == "RGBA" and page.getchannel("A").getextrema() == (0, 255)
        assert meta["coordinate_dpi"] == 200 and meta["dpi"] == dpi
