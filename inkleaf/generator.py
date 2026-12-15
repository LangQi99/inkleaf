"""Seeded generation, trace fitting and conservative local candidate selection."""

import hashlib
import json
import random
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, replace

import numpy as np
import torch

from .adapt import Adapter
from .assets import MEDIANS, sha256
from .geometry import decode, guided, normalize, quality, structure, vary
from .samples import extract, traces
from .sdt import Backbone
from .symbols import ALIASES, symbol
from .train import MODELS

VARIANTS = 2  # distinct neural shapes per character; repeats reuse them with fresh jitter
CACHE_LIMIT = 2048  # raw neural variants kept in memory across requests


def stable_seed(seed, index, attempt=0):
    key = f"{seed}/{index}/{attempt}".encode()
    return int.from_bytes(hashlib.blake2s(key, digest_size=4).digest(), "big")


@dataclass
class Glyph:
    index: int
    char: str
    seed: int
    paths: list
    source: str
    score: float = 0
    issues: tuple = ()

    @property
    def bounds(self):
        return np.ptp(np.concatenate(self.paths)[:, :2], axis=0)


@dataclass(frozen=True)
class _Variant:
    glyph: Glyph
    flagged: tuple[float, tuple] | None


def _needs_guide(g):
    return not g.paths or bool(g.issues) or g.score > 0.174


def _rank(g):
    # Prefer an acceptable draft over one that will need structural correction.
    return _needs_guide(g), g.score + 0.04 * len(g.issues)


def _place(paths, salt, source, roughness):
    placed = vary(paths, salt, source, roughness)
    # With jitter disabled, vary() returns the original mutable sample.
    return [p.copy() for p in paths] if placed is paths else placed


class Generator:
    def __init__(self, model_dir=MODELS, intensity=0.48):
        self.profile = json.loads((model_dir / "profile.json").read_text())
        extra = [
            (c, [np.array(p) for p in strokes])
            for c, strokes in self.profile.get("capture_glyphs", [])
        ]
        self.backbone = Backbone(extra)
        self.structures = json.loads(MEDIANS.read_text())
        self.traced = defaultdict(list)
        samples = extract()
        for sample, paths in zip(samples, traces(samples), strict=True):
            self.traced[sample.char].append(normalize(paths))
        for ch, paths in extra:
            self.traced[ch].append(paths)
        self.adapter = Adapter()
        path = model_dir / "adapter.pt"
        if sha256(path) != self.profile["adapter_sha256"]:
            raise ValueError("适配器与训练记录不一致")
        self.adapter.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
        self.adapter.eval().requires_grad_(False)
        self.intensity = intensity
        for layer in (self.adapter.writer, self.adapter.glyph, self.adapter.decoder):
            layer.up.weight.mul_(intensity)
        self.variants = OrderedDict()

    @torch.no_grad()
    def _neural(self, jobs):
        for start in range(0, len(jobs), 64):
            chunk = jobs[start : start + 64]
            seq, states, *_ = self.backbone.batch([(c, s) for _, c, s in chunk], self.adapter)
            pressure = self.adapter.pressure(states).squeeze(-1).numpy()
            for (i, c, seed), row, width in zip(chunk, seq.numpy(), pressure, strict=True):
                paths = decode(row, width)
                score, issues = quality(paths, structure(self.structures[c]))
                yield Glyph(i, c, seed, paths, "sdt", score, tuple(issues))

    def _drafts(self, jobs, force_sdt):
        drafts = list(self._neural(jobs))
        flagged = {
            i: (round(d.score, 4), d.issues)
            for i, d in enumerate(drafts)
            if not d.paths or d.issues or d.score > 0.167
        }
        # Try two alternatives first. Only unresolved shapes need the last two.
        pending = list(flagged)
        for attempts in ((1, 2), (3, 4)):
            if not pending:
                break
            retry = []
            for i in pending:
                slot, ch, salt = jobs[i]
                retry.extend((i, ch, stable_seed(salt, slot, j)) for j in attempts)
            for candidate in self._neural(retry):
                i = candidate.index
                if _rank(candidate) < _rank(drafts[i]):
                    drafts[i] = candidate
            pending = [i for i in pending if _needs_guide(drafts[i])]

        for i, draft in enumerate(drafts):
            if not draft.paths or (not force_sdt and _needs_guide(draft)):
                draft.paths = guided(structure(self.structures[draft.char]), draft.paths)
                draft.source = "guided"
            yield _Variant(draft, flagged.get(i))

    def _variants(self, groups, seed, force_sdt):
        # Keep this request's references alive even if it exceeds the shared LRU.
        plans = defaultdict(list)
        ready, missing = {}, {}
        for ch, occurrences in groups.items():
            for slot in range(min(len(occurrences), VARIANTS)):
                key = (ch, seed, slot, force_sdt)
                plans[ch].append(key)
                if key in self.variants:
                    ready[key] = self.variants[key]
                    self.variants.move_to_end(key)
                else:
                    missing[key] = (slot, ch, stable_seed(seed, f"{slot}/{ch}"))

        if missing:
            new = self._drafts(list(missing.values()), force_sdt)
            for key, variant in zip(missing, new, strict=True):
                ready[key] = self.variants[key] = variant
                while len(self.variants) > CACHE_LIMIT:
                    self.variants.popitem(last=False)

        for ch, keys in plans.items():
            pool = [ready[key] for key in keys]
            # A clean handwriting sample takes priority over alternating with a template.
            yield ch, [v for v in pool if v.glyph.source != "guided"] or pool

    def generate(self, text, seed, *, force_sdt=False, roughness=5):
        result = {}
        groups = defaultdict(list)
        last = {}
        for index, ch in enumerate(text):
            if ch.isspace():
                continue
            salt = stable_seed(seed, index)
            key = ALIASES.get(ch, ch)
            if key in self.traced and not (force_sdt and ch in self.backbone.printed):
                samples = self.traced[key]
                choices = [j for j in range(len(samples)) if j != last.get(key)]
                last[key] = random.Random(salt).choice(choices) if choices else 0
                paths = samples[last[key]]
                source = "trace"
            elif ch in self.backbone.printed:
                groups[ch].append((index, salt))
                continue
            elif ch in self.structures:
                paths = structure(self.structures[ch])
                source = "structure"
            else:
                paths = symbol(ch)
                source = "symbol"
            result[index] = Glyph(index, ch, salt, _place(paths, salt, source, roughness), source)

        log = []
        for ch, pool in self._variants(groups, seed, force_sdt):
            # Count occurrences per character, even when other words intervene.
            for n, (index, salt) in enumerate(groups[ch]):
                variant = pool[n % len(pool)]
                draft = variant.glyph
                paths = _place(draft.paths, salt, draft.source, roughness)
                result[index] = replace(draft, index=index, seed=salt, paths=paths)
                if variant.flagged:
                    before, issues = variant.flagged
                    log.append(
                        {
                            "id": index,
                            "char": ch,
                            "stage": "local",
                            "before": before,
                            "issues": list(issues),
                            "selected": round(draft.score, 4),
                            "source": draft.source,
                        }
                    )
        log.sort(key=lambda row: row["id"])
        return dict(sorted(result.items())), log
