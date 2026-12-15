"""Both editing paths use the same renderer. No local models or training data required."""

import base64
import io
import json
import threading
from http.client import HTTPConnection

import pytest
from PIL import Image

from inkleaf.layout import HEIGHT, WIDTH, Settings
from inkleaf.notebook import arrange
from inkleaf.notebook.document import Document, parse
from inkleaf.notebook.llm import Client


@pytest.fixture
def notebook(tmp_path):
    pytest.importorskip("skimage")
    from inkleaf.notebook.writer import Notebook

    return Notebook(tmp_path)


def test_markup_keeps_offsets_and_math_separators():
    text = "# ==A== [[BC]]\n| $|x|$ | __D__ |\n|---|---|"
    clean, lines, styles, hidden = parse(text)
    assert len(clean) == len(text)
    assert [text[a:b] for a, b, _ in styles] == ["A", "BC", "D"]
    assert [style for _, _, style in styles] == ["yellow", "sky", "underline"]
    assert len(lines) == 2 and len(lines[1].cells) == 2
    assert clean.count("|") == 2 and text.index("D") not in hidden


@pytest.mark.parametrize("paper", ["lined", "manuscript", "grid", "letter", "plain"])
def test_blocks_across_papers(notebook, paper):
    text = (
        "# A\n## ==B==\n> C $x^2$\n| D | E |\n| --- | --- |\n| F | G |\n"
        "流程：H | I | J\n---\n分组：K | L | M\n类图：N | O | P\n- [[Q]]"
    )
    marks = [{"start": text.index("G"), "end": text.index("G") + 1, "style": "red"}]
    pdf, heights, meta = notebook.create(text, Settings(paper=paper), studio={"marks": marks})
    assert pdf.startswith(b"%PDF") and len(heights) == 2
    assert meta["formulas"] == 1 and meta["text"] == text
    glyphs = meta["glyphs"]
    assert [g["index"] for g in glyphs] == sorted({g["index"] for g in glyphs})
    assert "".join(g["char"] for g in glyphs if g["source"] != "formula") == "ABCDEFGHIJKLMNOPQ"
    assert next(g["color"] for g in glyphs if g["char"] == "G") == "red"
    assert glyphs[-1]["page"] == 2
    if paper == "manuscript":
        assert heights == [HEIGHT, HEIGHT] and glyphs[0]["x"] < 168
    json.dumps(meta)


def test_mark_whole_formula_and_wrapped_words(notebook):
    text = "A" * 100 + r"$\frac{a}{b}$"
    doc = Document(
        text,
        Settings(),
        marks=[
            {"start": 2, "end": 98, "style": "circle"},
            {"start": 101, "end": 102, "style": "blue"},
            {"start": 0, "end": 3, "style": "wave"},
        ],
    )
    doc.layout(notebook)
    assert doc.glyphs[100]["color"] == "blue"
    assert sum(d[0] == "circle" for d in doc.decor[0]) > 1
    assert any(d[0] == "wave" for d in doc.decor[0])


def test_annotation_anchor_and_image_export(notebook):
    buf = io.BytesIO()
    Image.new("RGB", (10, 8), "red").save(buf, format="PNG")
    picture = base64.b64encode(buf.getvalue()).decode()
    base = {"page": 1, "x": 10, "y": 12, "anchor": 0}
    box = {**base, "w": 120, "h": 70}
    objects = [
        {**base, "kind": "arrow", "x2": 0, "y2": 0, "anchor2": 6, "spanX": 70, "spanY": 30},
        {**box, "kind": "note", "text": "OK"},
        {**box, "kind": "image", "data": picture},
        {**box, "kind": "circle"},
        {**box, "kind": "box"},
    ]
    pdf, _, meta = notebook.create("A\n---\nB", Settings(), studio={"objects": objects})
    assert b"/Image" in pdf
    arrow, note, image, circle, box = meta["objects"]
    assert note == image == circle == box
    assert note["x"] == pytest.approx(meta["glyphs"][0]["x"] + 10)
    assert arrow["page"] == 2 and arrow["x2"] == pytest.approx(meta["glyphs"][1]["x"])
    assert arrow["x2"] - arrow["x"] == pytest.approx(70)
    assert picture not in json.dumps(meta)
    assert all(0 <= o["x"] < WIDTH for o in meta["objects"])


def test_invalid_edits_report_actionable_errors(notebook):
    with pytest.raises(ValueError, match="选区"):
        notebook.create(
            "A", Settings(), studio={"marks": [{"start": 0, "end": 2, "style": "wave"}]}
        )
    with pytest.raises(ValueError, match="列数"):
        notebook.create("| A | B |\n| C |", Settings(), studio={})
    with pytest.raises(ValueError, match="节点"):
        notebook.create("流程：A | | B", Settings(), studio={})


@pytest.mark.parametrize("content", ["# A\n==B==", json.dumps({"notes": "# A\n==B=="})])
def test_arrange_formats_both_replies(monkeypatch, content):
    client = Client("https://api.example.invalid/v1", "chat", "model-a", "")

    def complete(self, system, prompt, budget):
        request = json.loads(prompt)
        assert request["学习材料"] == "C" and "1 页" in request["篇幅"]
        return content

    monkeypatch.setattr(Client, "complete", complete)
    assert arrange.arrange("C", "蓝色荧光", 1, client=client) == {
        "text": "# A\n[[B]]",
        "model": "model-a",
    }


def test_long_material_uses_last_chunk(monkeypatch):
    sections = []

    def ask(client, system, request, budget):
        if "摘录" in request:
            sections.append(request["摘录"])
            return request["摘录"][-1]
        return request["学习材料"]

    client = Client("https://api.example.invalid/v1", "chat", "model-b", "")
    monkeypatch.setattr(arrange, "ask", ask)
    source = "X" * 10000 + "Z"
    assert arrange.arrange(source, "", client=client)["text"].endswith("Z")
    assert "".join(sections) == source


def test_local_editor_routes(tmp_path, monkeypatch):
    pytest.importorskip("skimage")
    from inkleaf.notebook.editor import make_server

    monkeypatch.setenv("OPENAI_API_KEY", "test-env-secret")
    public = {
        "model": "test",
        "protocol": "chat",
        "base_url": "https://example.invalid/v1",
        "api_key": "test-ui-secret",
    }

    def respond(self, system, prompt, budget, *, timeout=10):
        assert self.key == "test-ui-secret"
        return "OK" if prompt == "OK" else "# A\nB"

    monkeypatch.setattr(Client, "complete", respond)
    monkeypatch.setattr(Client, "models", lambda self: ["test"])
    with make_server(0, tmp_path) as app:
        port = app.server_port
        thread = threading.Thread(target=app.serve_forever, daemon=True)
        thread.start()

        def post(path, data, origin=None):
            conn = HTTPConnection("127.0.0.1", port, timeout=20)
            conn.request(
                "POST",
                path,
                json.dumps(data),
                {
                    "Content-Type": "application/json",
                    "Origin": origin or f"http://127.0.0.1:{port}",
                },
            )
            res = conn.getresponse()
            reply = json.loads(res.read())
            conn.close()
            return res.status, reply

        try:
            assert post("/arrange", {}, "https://example.invalid")[0] == 403
            conn = HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/notebook")
            info = json.loads(conn.getresponse().read())
            conn.close()
            assert info["has_openai_key"] is True and "test-env-secret" not in json.dumps(info)
            assert post("/arrange", {"source": "C"})[0] == 400
            for path in ("/llm/models", "/llm/test"):
                assert post(path, {"llm": public}, "https://example.invalid")[0] == 403
                code, result = post(path, {"llm": public})
                assert code == 200 and "secret" not in json.dumps(result)
            status, draft = post("/arrange", {"source": "C", "llm": public})
            assert status == 200
            status, output = post("/studio", {"text": draft["text"] + "D", "options": {}})
            assert status == 200 and output["meta"]["text"] == "# A\nBD"
            assert base64.b64decode(output["pdf"]).startswith(b"%PDF")
            assert base64.b64decode(output["png"][0]).startswith(b"\x89PNG")
            assert post("/studio", {"text": "X" * 8001, "options": {}})[0] == 400
        finally:
            app.shutdown()
            thread.join(5)


def test_ai_definitions_keep_one_label_and_respect_source_sections():
    body = "满带：全部占满。"
    aside = "\n## 补充说明\n> 新的旁注。"
    text = "[[满带]] [[满带]]：全部占满。" + aside
    assert arrange.finish(text, body, "按原文摘录") == "[[满带]]：全部占满。"
    assert arrange.finish(body + aside, body, "需要补充说明") == body + aside
    assert arrange.finish(body + aside, body + aside, "按原文摘录") == body + aside
    assert arrange.finish(body + aside, "", "按主题写作") == body + aside
