import io
import json

import numpy as np
import pytest
import torch
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from inkleaf import paper
from inkleaf.assets import CONTENT, MEDIANS, MODEL_SHA, WEIGHTS, sha256
from inkleaf.capture import read_capture
from inkleaf.generator import Generator
from inkleaf.geometry import decode, quality, retraces, width_profile
from inkleaf.layout import HEIGHT, WIDTH, Settings, layout, validate
from inkleaf.pipeline import compose, save
from inkleaf.samples import DATA, IMAGE, extract, medians, statistics_for, traces
from inkleaf.symbols import PATHS, symbol
from inkleaf.train import MODELS, tokens
from inkleaf.vision import Vision, plan_layout, review


@pytest.fixture(scope="session")
def model():
    if not all(p.exists() for p in [WEIGHTS, CONTENT, MEDIANS]):
        pytest.skip("需要 python -m inkleaf.assets")
    return Generator()


def test_training_provenance():
    samples = extract()
    profile = json.loads((MODELS / "profile.json").read_text())
    assert sha256(IMAGE) == profile["source_sha256"]
    assert sha256(DATA / "medians.json") == profile["medians_sha256"]
    assert sha256(DATA / "lines.json") == profile["lines_sha256"]
    assert sha256(MODELS / "adapter.pt") == profile["adapter_sha256"]
    assert profile["sdt_sha256"] == MODEL_SHA
    assert len(medians()) == len(samples) == 61
    assert sum(s.cjk for s in samples) == 34
    assert len({s.char for s in samples if s.cjk}) == 21
    assert profile["chars"] == statistics_for(samples)["chars"]
    assert profile["training_objective"]["0"] > profile["training_objective"][str(profile["steps"])]
    assert profile["pressure"] == "estimated"
    for s, strokes in zip(samples, traces(samples), strict=True):
        if s.cjk:
            rows = tokens(strokes)
            assert torch.isfinite(rows).all()
            assert (rows[:, 2:5].sum(-1) == 1).all()
            assert int(rows[:, 3].sum()) == len(strokes)
            assert rows[-1, 4] == 1


def test_stroke_break_and_end():
    coords = np.array([[1.0, 1, 0, 1, 0], [1, 2, 1, 0, 0], [0, 1, 0, 1, 0], [0, 0, 0, 0, 1]])
    paths = decode(coords, np.array([0.3, 0.4, 0.5, 0.6]))
    assert list(map(len, paths)) == [2, 2]
    np.testing.assert_allclose(paths[-1][-1], [0.5, 1.0, 0.5])
    assert not decode(coords[-1:], np.ones(1))


def test_duplicate_is_not_crossing():
    a = width_profile(np.array([[0.0, 0], [1.0, 1]]))
    b = width_profile(np.array([[0.0, 1], [1.0, 0]]))
    assert not retraces([a, b])
    assert retraces([a, b, a[::-1]]) == [3]
    assert quality([a, b], [a, b])[0] < quality([a], [a, b])[0]


def test_symbol_table():
    for char in PATHS:
        assert np.isfinite(np.concatenate(symbol(char))).all()
    with pytest.raises(ValueError, match="U\\+"):
        symbol("🍋")


def test_pencil(tmp_path):
    p = tmp_path / "capture.json"
    s = [
        {"x": x, "y": 1, "pressure": 0.42, "t": x, "state": state}
        for x, state in [(0, "down"), (10, "up")]
    ]
    row = {"text": "一", "owners": [0], "strokes": [s]}
    p.write_text(json.dumps({"version": 1, "lines": [row]}))
    assert read_capture(p)[0][1][0][-1].tolist() == [1.0, 0.0, 0.42]
    row["owners"] = [12]
    p.write_text(json.dumps({"version": 1, "lines": [row]}))
    with pytest.raises(ValueError, match="归属"):
        read_capture(p)


def test_unseen_and_repeat(model):
    refs = model.backbone.references("带", 13)
    assert len(set(refs)) == 12 and all(model.backbone.labels[i] != "带" for i in refs)
    assert len(model.backbone.printed) == 6763
    assert set(model.backbone.printed) <= set(model.structures)
    assert all(not p.requires_grad for p in model.backbone.net.parameters())
    assert all(
        layer.up.weight.abs().max() > 0
        for layer in [model.adapter.writer, model.adapter.glyph, model.adapter.decoder]
    )
    gs, _ = model.generate("能带你好能", 123)
    assert gs[0].source == "trace"
    assert all(gs[i].source in {"sdt", "guided"} for i in [2, 3])
    assert gs[0].seed != gs[4].seed and gs[0].paths[0].tolist() != gs[4].paths[0].tolist()
    assert all(np.isfinite(np.concatenate(g.paths)).all() for g in gs.values())


def test_decoder_cache_matches_teacher(model):
    net = model.backbone.net
    inputs = model.backbone.features([("学", 11), ("写", 37)])
    with torch.no_grad():
        rows, states = net.generate(*inputs, steps=9, adapter=model.adapter)
        pred, pressure = model.adapter.teacher(net, *inputs, rows)
        torch.testing.assert_close(pred, net.EmbtoSeq(states), rtol=1e-4, atol=8e-5)
        torch.testing.assert_close(
            pressure, model.adapter.pressure(states).squeeze(-1), atol=1e-5, rtol=1e-5
        )


def test_photo_ink_aligns_with_paper(monkeypatch):
    canvas = Canvas(io.BytesIO())
    width, height = 240, 320
    corners = []

    def record_sheet(image, x, y, w, h):
        corners.extend([canvas.absolutePosition(x, y + h), canvas.absolutePosition(x + w, y)])

    monkeypatch.setattr(canvas, "drawImage", record_sheet)
    monkeypatch.setattr(paper, "_custom_paper", lambda *args: None)
    with paper.page(canvas, width, height, [], Settings(background="photo")):
        assert canvas.absolutePosition(0, 0) == pytest.approx(corners[0])
        assert canvas.absolutePosition(width, height) == pytest.approx(corners[1])
    assert canvas.absolutePosition(width, height) == pytest.approx((width, height))


def test_pdf_png_json_and_seed(model, tmp_path):
    text = "晶体能带的对称性\n1. E(k) = E(-k)\n2. 时间反演"
    first = compose(model, text, Settings())
    pdf, images, meta = first
    assert not meta["vision"]
    assert images == compose(model, text, Settings())[1]
    assert images != compose(model, text, Settings(seed=54))[1]
    save(tmp_path, first)
    assert len(PdfReader(io.BytesIO(pdf)).pages) == len(images) == 1
    assert json.loads((tmp_path / "strokes.json").read_text()) == meta
    for page, data in zip(meta["pages"], images, strict=True):
        image = Image.open(io.BytesIO(data))
        assert image.size == (page["width"], page["height"])
        assert image.convert("L").getextrema()[0] < 65
        assert "".join(g["char"] for g in page["glyphs"]) == "".join(text.split())
        for g in page["glyphs"]:
            pts = np.concatenate(g["strokes"])
            assert pts[:, 2].min() > 0 and pts[:, 2].max() <= 1
            assert np.all(pts[:, :2] >= 0) and np.all(pts[:, :2] < image.size)
    with pytest.raises(ValueError):
        compose(model, "  \n", Settings())


def test_page_wrapping(model):
    text = ("晶体能带的对称性，时间反演。" * 4 + "\n") * 18
    gs, _ = model.generate(text, 33)
    for em in (36, 56, 88):
        doc = layout(text, gs, model.profile, Settings(em=em, size="a4", pen=1.35))
        assert len(doc) >= 2
        assert all(p["height"] == HEIGHT and p["width"] == WIDTH for p in doc)
        assert all(text[line["start"]] not in "，。" for p in doc for line in p["lines"])
        validate(doc, gs)
    doc[0]["glyphs"][0]["x"] = -4
    with pytest.raises(ValueError, match="纸面"):
        validate(doc, gs)


class Answers:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.images = []

    def ask(self, task, data, images):
        self.images.extend(image.size for image in images)
        return next(self.responses)


def test_review_limits_and_decline(model):
    gs, _ = model.generate("E", 10)
    original = gs[0]
    mock = Answers(
        {"suspects": [{"id": 9}, {"id": 0}, {"id": 0}]},
        {"rewrite": True},
        {"choice": -1},
        {"choice": 0},
    )
    log = []
    review(mock, model, gs, log)
    assert gs[0] is original
    assert len(mock.images) == 4 and log[0]["rounds"] == 2 and log[0]["replacement"] is None


def test_review_accepts_valid_choice(model):
    gs, _ = model.generate("EE", 20)
    before = gs[1].seed
    log = []
    review(Answers({"suspects": [{"id": 1}]}, {"rewrite": True}, {"choice": 2}), model, gs, log)
    assert gs[1].index == 1 and gs[1].seed != before and log[0]["replacement"] == 2


def test_vision_plan_retry(model):
    text = "能带\n周期"
    gs, _ = model.generate(text, 2)
    bad = {"lines": [{"end": 4}]}
    good = {"lines": [{"end": 1}, {"end": 4}], "glyph_extents_pct": {"0": 99}}
    for mock, accepted in [(Answers(bad, good), True), (Answers({}, bad, bad), False)]:
        log = []
        pages = plan_layout(mock, text, gs, model.profile, Settings(), log)
        assert log[-1]["accepted"] is accepted
        assert len(log) == (2 if accepted else 3)
        validate(pages, gs)


def test_no_automatic_endpoint(monkeypatch):
    monkeypatch.delenv("INKLEAF_VISION_URL", raising=False)
    with pytest.raises(ValueError):
        Vision()
