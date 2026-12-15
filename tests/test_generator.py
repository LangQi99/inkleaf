"""Exercise SDT batching and reuse without loading any private samples or model weights."""

from collections import OrderedDict
from types import SimpleNamespace

import numpy as np
import pytest

from inkleaf import generator
from inkleaf.generator import Generator, Glyph, stable_seed


def stroke(value):
    return [np.array([[0.0, 0.0, 0.5], [1.0, value, 0.5]])]


@pytest.fixture
def engine():
    g = Generator.__new__(Generator)
    g.backbone = SimpleNamespace(printed=set("甲乙丙丁"))
    g.structures = {ch: [[[0, 0], [1, 1]]] for ch in g.backbone.printed}
    g.traced = {"手": [stroke(0.25), stroke(0.75)]}
    g.variants = OrderedDict()
    g.jobs = []

    def neural(jobs):
        g.jobs.extend(jobs)
        for slot, ch, seed in jobs:
            yield Glyph(slot, ch, seed, stroke(seed / 2**32), "sdt", 0.09)

    g._neural = neural
    return g


def shapes(glyphs):
    return [g.paths[0].tobytes() for g in glyphs.values()]


def test_two_drafts_per_repeated_character_and_independent_placement(engine):
    text = "甲乙甲 甲\n甲乙甲甲"
    plain, _ = engine.generate(text, 42, roughness=0)
    assert list(plain) == [i for i, ch in enumerate(text) if not ch.isspace()]
    assert len(engine.jobs) == 4
    repeated = [g for g in plain.values() if g.char == "甲"]
    a, b = repeated[:2]
    assert not np.array_equal(a.paths[0], b.paths[0])
    for i, g in enumerate(repeated):
        assert np.array_equal(g.paths[0], (a, b)[i % 2].paths[0])
        assert g.seed == stable_seed(42, g.index)
    jittered, _ = engine.generate(text, 42, roughness=5)
    assert len(set(shapes(jittered))) == len(jittered)
    assert shapes(engine.generate(text, 42)[0]) == shapes(jittered)
    assert len(engine.jobs) == 4


def test_cache_does_not_share_writable_strokes_with_output(engine):
    glyphs, _ = engine.generate("甲甲甲", 11, roughness=0)
    original = glyphs[0].paths[0].copy()
    glyphs[0].paths[0][:] = 0
    assert np.array_equal(glyphs[2].paths[0], original)
    fresh, _ = engine.generate("甲", 11, roughness=0)
    assert np.array_equal(fresh[0].paths[0], original)
    assert len(engine.jobs) == 2


def test_lru_hit_survives_eviction_and_oversized_requests(engine, monkeypatch):
    monkeypatch.setattr(generator, "CACHE_LIMIT", 2)
    engine.generate("甲乙", 42)
    assert len(engine.generate("甲丙", 42)[0]) == 2
    engine.generate("甲", 42)
    assert len(engine.jobs) == 3
    engine.generate("乙", 42)
    assert len(engine.jobs) == 4
    text = "甲甲乙乙丙丙丁丁"
    first, _ = engine.generate(text, 42)
    assert len(first) == len(text)
    assert len(engine.variants) == 2
    assert shapes(engine.generate(text, 42)[0]) == shapes(first)
    assert len(engine.variants) == 2


def test_seed_mode_and_position_are_independent(engine):
    engine.generate("甲", 31)
    engine.generate(" 甲甲", 31)
    assert len(engine.jobs) == 2
    engine.generate("甲", 32)
    engine.generate("甲", 31, force_sdt=True)
    assert len(engine.jobs) == 4
    engine.generate("甲", 31)
    assert len(engine.jobs) == 4


def test_traces_avoid_the_previous_sample_across_intervening_text(engine):
    glyphs, _ = engine.generate("手 手\n手手手手", 42, roughness=0)
    seen = shapes(glyphs)
    assert len(set(seen)) == 2
    assert seen == seen[:2] * 3
    glyphs[0].paths[0][:] = 0
    assert shapes(engine.generate("手", 42, roughness=0)[0]) == seen[:1]
    assert not engine.jobs


def test_retry_only_unresolved_drafts_and_report_each_use(engine):
    batches = []

    def neural(jobs):
        if not jobs:
            return
        batches.append([ch for _, ch, _ in jobs])
        for slot, ch, seed in jobs:
            ok = len(batches) >= (2 if ch == "甲" else 3)
            yield Glyph(slot, ch, seed, stroke(0.4), "sdt", 0.1 if ok else 0.3)

    engine._neural = neural
    text = "甲乙 甲乙甲"
    glyphs, log = engine.generate(text, 42)
    assert batches == [list("甲甲乙乙"), list("甲甲甲甲乙乙乙乙"), list("乙乙乙乙")]
    assert all(g.source == "sdt" and g.score == 0.1 for g in glyphs.values())
    assert [row["id"] for row in log] == list(glyphs)
    assert all(row["before"] == 0.3 and row["selected"] == 0.1 for row in log)
    assert engine.generate(text, 42)[1] == log
    assert len(batches) == 3


def test_prefer_clean_variant_over_guided_and_keep_fallback(engine):
    good_seed = stable_seed(42, "1/甲")

    def neural(jobs):
        for slot, ch, seed in jobs:
            ok = seed == good_seed
            yield Glyph(slot, ch, seed, stroke(0.4), "sdt", 0.08 if ok else 0.3)

    engine._neural = neural
    glyphs, log = engine.generate("甲乙甲乙甲", 42)
    assert [g.source for g in glyphs.values()] == ["sdt", "guided", "sdt", "guided", "sdt"]
    assert [item["id"] for item in log] == [1, 3]
    assert all(item["source"] == "guided" for item in log)
    assert engine.generate("乙", 42, force_sdt=True)[0][0].source == "sdt"
