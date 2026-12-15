"""Seeded generation, trace fitting and conservative local candidate selection."""

import hashlib
import json
import random
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
import torch

from .adapt import Adapter
from .assets import MEDIANS, sha256
from .geometry import decode, guided, normalize, quality, structure, vary
from .samples import extract, traces
from .sdt import Backbone
from .symbols import ALIASES, symbol
from .train import MODELS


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

    def generate(self, text, seed, *, force_sdt=False, roughness=5):
        result = {}
        candidates = []
        for index, ch in enumerate(text):
            if ch.isspace():
                continue
            salt = stable_seed(seed, index)
            key = ALIASES.get(ch, ch)
            if key in self.traced and not (force_sdt and ch in self.backbone.printed):
                paths = random.Random(salt).choice(self.traced[key])
                source = "trace"
            elif ch in self.backbone.printed:
                candidates.append((index, ch, salt))
                continue
            elif ch in self.structures:
                paths = structure(self.structures[ch])
                source = "structure"
            else:
                paths = symbol(ch)
                source = "symbol"
            result[index] = Glyph(index, ch, salt, vary(paths, salt, source, roughness), source)
        log, retry = [], []
        for draft in self._neural(candidates):
            result[draft.index] = draft
            if draft.issues or draft.score > 0.167:
                retry.extend(
                    (draft.index, draft.char, stable_seed(draft.seed, draft.index, j + 1))
                    for j in range(4)
                )
                log.append(
                    {
                        "id": draft.index,
                        "char": draft.char,
                        "stage": "local",
                        "before": round(draft.score, 4),
                        "issues": list(draft.issues),
                    }
                )
        for candidate in self._neural(retry):
            original = result[candidate.index]
            if candidate.score + 0.04 * len(candidate.issues) < original.score + 0.04 * len(
                original.issues
            ):
                result[candidate.index] = candidate
        for index, ch, _ in candidates:
            g = result[index]
            if not g.paths or (not force_sdt and (g.score > 0.174 or g.issues)):
                g.paths = guided(structure(self.structures[ch]), g.paths)
                g.source = "guided"
            g.paths = vary(g.paths, g.seed, g.source, roughness)
        for entry in log:
            g = result[entry["id"]]
            entry.update(selected=round(g.score, 4), source=g.source)
        return dict(sorted(result.items())), log
