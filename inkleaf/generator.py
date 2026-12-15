"""Seeded generation, trace fitting and conservative local candidate selection."""

import hashlib
import json
import random
from collections import OrderedDict, defaultdict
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

VARIANTS = 2  # distinct neural shapes per character; repeats reuse them with fresh jitter
CACHE_LIMIT = 2048  # raw neural variants kept in memory across requests
RETRIES = 2  # extra neural drafts tried for a character that looks off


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

    def generate(self, text, seed, *, force_sdt=False, roughness=5):
        result = {}
        groups = defaultdict(list)
        for index, ch in enumerate(text):
            if ch.isspace():
                continue
            salt = stable_seed(seed, index)
            key = ALIASES.get(ch, ch)
            if key in self.traced and not (force_sdt and ch in self.backbone.printed):
                paths = random.Random(salt).choice(self.traced[key])
                result[index] = Glyph(
                    index, ch, salt, vary(paths, salt, "trace", roughness), "trace"
                )
            elif ch in self.backbone.printed:
                groups[ch].append((index, salt))
            elif ch in self.structures:
                paths = structure(self.structures[ch])
                result[index] = Glyph(
                    index, ch, salt, vary(paths, salt, "structure", roughness), "structure"
                )
            else:
                paths = symbol(ch)
                result[index] = Glyph(
                    index, ch, salt, vary(paths, salt, "symbol", roughness), "symbol"
                )

        plans = {}
        jobs, job_keys = [], []
        for ch, occurrences in groups.items():
            entries = []
            for slot in range(min(len(occurrences), VARIANTS)):
                vsalt = stable_seed(seed, f"{slot}/{ch}")
                cache_key = (ch, vsalt, force_sdt)
                entries.append(cache_key)
                if cache_key not in self.variants:
                    jobs.append((slot, ch, vsalt))
                    job_keys.append(cache_key)
            plans[ch] = entries

        if jobs:
            drafts = dict(zip(job_keys, self._neural(jobs), strict=True))
            flagged = {
                key: (round(d.score, 4), list(d.issues))
                for key, d in drafts.items()
                if d.issues or d.score > 0.167
            }
            retry, retry_keys = [], []
            for cache_key, draft in drafts.items():
                if cache_key in flagged:
                    retry.extend(
                        (draft.index, draft.char, stable_seed(draft.seed, draft.index, j + 1))
                        for j in range(RETRIES)
                    )
                    retry_keys.extend([cache_key] * RETRIES)
            for cache_key, candidate in zip(retry_keys, self._neural(retry), strict=True):
                original = drafts[cache_key]
                if candidate.score + 0.04 * len(candidate.issues) < original.score + 0.04 * len(
                    original.issues
                ):
                    drafts[cache_key] = candidate
            for cache_key, draft in drafts.items():
                ch = draft.char
                if not draft.paths or (not force_sdt and (draft.score > 0.174 or draft.issues)):
                    draft.paths = guided(structure(self.structures[ch]), draft.paths)
                    source = "guided"
                else:
                    source = draft.source
                self.variants[cache_key] = {
                    "paths": draft.paths,
                    "source": source,
                    "score": draft.score,
                    "issues": tuple(draft.issues),
                    "flagged": flagged.get(cache_key),
                }
                self.variants.move_to_end(cache_key)
            while len(self.variants) > CACHE_LIMIT:
                self.variants.popitem(last=False)

        log = []
        for ch, occurrences in groups.items():
            entries = plans[ch]
            variants = [self.variants[cache_key] for cache_key in entries]
            for cache_key in entries:
                self.variants.move_to_end(cache_key)
            for n, (index, salt) in enumerate(occurrences):
                variant = variants[n] if n < len(variants) else random.Random(salt).choice(variants)
                result[index] = Glyph(
                    index,
                    ch,
                    salt,
                    vary(variant["paths"], salt, variant["source"], roughness),
                    variant["source"],
                    variant["score"],
                    variant["issues"],
                )
            for slot, cache_key in enumerate(entries):
                variant = variants[slot]
                if variant["flagged"]:
                    before, issues = variant["flagged"]
                    log.append(
                        {
                            "id": occurrences[slot][0],
                            "char": ch,
                            "stage": "local",
                            "before": before,
                            "issues": issues,
                            "selected": round(variant["score"], 4),
                            "source": variant["source"],
                        }
                    )
        return dict(sorted(result.items())), log
