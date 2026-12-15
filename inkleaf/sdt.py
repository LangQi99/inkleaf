"""SDT backbone (Dai et al., CVPR 2023). See LICENSE-SDT.

Batch-first equivalent of the released Chinese checkpoint. Decode one token
per step, keeping past keys/values instead of recomputing the whole sequence.
"""

import math
import random
from copy import deepcopy

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import resnet18

from .assets import MODEL_SHA, WEIGHTS, sha256, templates
from .samples import extract, reference_strokes, traces

D = 512
# The checkpoint predicts 3 pen logits, 20 mixture logits, then the x/y means.
MOTION = slice(23, 63)


def motion_means(pred):
    mix = pred[..., 3:23].argmax(-1, keepdim=True)
    return torch.cat([pred[..., j : j + 20].gather(-1, mix) for j in (23, 43)], -1)


def cnn():
    layers = list(resnet18(weights=None).children())[1:-2]
    return nn.Sequential(nn.Conv2d(1, 64, 7, 2, 3, bias=False), *layers)


def encoder(depth, heads=8, norm=True):
    layer = nn.TransformerEncoderLayer(D, heads, norm_first=True, batch_first=True)
    return nn.TransformerEncoder(
        layer, depth, nn.LayerNorm(D) if norm else None, enable_nested_tensor=False
    )


def decoder():
    layer = nn.TransformerDecoderLayer(D, 8, norm_first=True, batch_first=True)
    return nn.TransformerDecoder(layer, 2, norm=nn.LayerNorm(D))


class Projection(nn.Module):
    def __init__(self, source, dest):
        super().__init__()
        self.fc_1 = nn.Linear(source, 256)
        self.fc_2 = nn.Linear(256, dest)

    def forward(self, x):
        return self.fc_2(F.relu(self.fc_1(x)))


def heads(x):
    return x.view(x.size(0), -1, 8, 64).transpose(1, 2)


class LayerCache:
    def __init__(self, layer, style, steps):
        self.layer = layer
        self.k = style.new_empty((len(style), 8, steps, 64))
        self.v = torch.empty_like(self.k)
        cross = layer.multihead_attn
        self.mk, self.mv = map(
            heads, F.linear(style, cross.in_proj_weight[D:], cross.in_proj_bias[D:]).chunk(2, -1)
        )

    @staticmethod
    def attend(q, k, v, attn):
        value = F.scaled_dot_product_attention(heads(q), k, v)
        return attn.out_proj(value.reshape(len(q), 1, D))

    def step(self, x, index):
        layer = self.layer
        attn = layer.self_attn
        q, k, v = F.linear(layer.norm1(x), attn.in_proj_weight, attn.in_proj_bias).chunk(3, -1)
        self.k[:, :, index : index + 1] = heads(k)
        self.v[:, :, index : index + 1] = heads(v)
        x = x + self.attend(q, self.k[:, :, : index + 1], self.v[:, :, : index + 1], attn)
        attn = layer.multihead_attn
        q = F.linear(layer.norm2(x), attn.in_proj_weight[:D], attn.in_proj_bias[:D])
        x = x + self.attend(q, self.mk, self.mv, attn)
        return x + layer.linear2(F.relu(layer.linear1(layer.norm3(x))))


class SDT(nn.Module):
    def __init__(self):
        super().__init__()
        self.Feat_Encoder = cnn()
        self.base_encoder = encoder(2, norm=False)
        self.writer_head = encoder(1)
        self.glyph_head = encoder(1)
        # Upstream calls Content_TR(512, 2): 2 attention heads, 3 layers.
        self.content_encoder = nn.Module()
        self.content_encoder.Feat_Encoder = cnn()
        self.content_encoder.encoder = encoder(3, 2)
        self.wri_decoder, self.gly_decoder = decoder(), decoder()
        self.SeqtoEmb = Projection(5, D)
        self.EmbtoSeq = Projection(D, 123)
        self.prefix_head = None
        if sha256(WEIGHTS) != MODEL_SHA:
            raise ValueError("权重已变化，请重新运行 python -m inkleaf.assets")
        state = torch.load(WEIGHTS, weights_only=True, map_location="cpu")
        pos = state.pop("add_position.pe").transpose(0, 1)
        state.pop("content_encoder.add_position.pe")
        self.load_state_dict({k: v for k, v in state.items() if not k.startswith("pro_mlp_")})
        self.register_buffer("pos", pos)
        self.eval().requires_grad_(False)

    def encode(self, images, style=False):
        trunk = self if style else self.content_encoder
        x = trunk.Feat_Encoder(images).flatten(2).transpose(1, 2)
        x = x * math.sqrt(D) + self.pos[:, :4]
        if style:
            memory = self.base_encoder(x)
            return self.writer_head(memory), self.glyph_head(memory)
        return trunk.encoder(x).mean(1, keepdim=True)

    @torch.no_grad()
    def set_motion(self, weight, bias):
        """Replace SDT's coordinate rows while preserving the original decoding history."""
        layer = self.EmbtoSeq.fc_2
        for src, dst in ((weight, layer.weight[MOTION]), (bias, layer.bias[MOTION])):
            if src.shape != dst.shape or src.dtype != dst.dtype or not src.isfinite().all():
                raise ValueError("笔迹微调参数无效")
        if self.prefix_head is None:
            self.prefix_head = deepcopy(self.EmbtoSeq)
        layer.weight[MOTION].copy_(weight)
        layer.bias[MOTION].copy_(bias)

    def generate(self, content, writer, glyph, steps=124, adapter=None):
        if adapter is not None:
            writer, glyph = adapter.writer(writer), adapter.glyph(glyph)
        x = content
        w = [LayerCache(layer, writer, steps) for layer in self.wri_decoder.layers]
        g = [LayerCache(layer, glyph, steps) for layer in self.gly_decoder.layers]
        rows, states = [], []
        head = self.EmbtoSeq if self.prefix_head is None else self.prefix_head
        done = torch.zeros(x.size(0), dtype=torch.bool, device=x.device)
        for i in range(steps):
            x = x * math.sqrt(D) + self.pos[:, i : i + 1]
            for layer in w:
                x = layer.step(x, i)
            x = self.wri_decoder.norm(x)
            for layer in g:
                x = layer.step(x, i)
            x = self.gly_decoder.norm(x)
            if adapter is not None:
                x = adapter.decoder(x)
            states.append(x)
            pred = head(x)
            pen = pred[:, :, :3].argmax(-1)
            row = torch.cat([motion_means(pred), F.one_hot(pen, 3).float()], -1)
            rows.append(row)
            done |= pen[:, 0] == 2
            if done.all():
                break
            x = self.SeqtoEmb(row)
        rows, states = torch.cat(rows, 1), torch.cat(states, 1)
        if self.prefix_head is not None:
            # Match the frozen prefixes used during training. Feeding tuned coordinates
            # back into the next step can change pen-up decisions in long characters.
            rows = torch.cat([motion_means(self.EmbtoSeq(states)), rows[..., 2:]], -1)
        return rows, states


class Backbone:
    def __init__(self, extra=()):
        torch.set_num_threads(min(torch.get_num_threads(), 4))
        self.printed = templates()
        self.net = SDT()
        source = extract()
        samples = [s for s in source if s.cjk]
        self.labels = [s.char for s in samples]
        images = [reference_strokes(p) for s, p in zip(source, traces(source)) if s.cjk]
        for ch, paths in extra:
            if ch in self.printed:
                images.append(reference_strokes(paths))
                self.labels.append(ch)
        images = np.stack(images)
        self.memory = self.net.encode(torch.tensor(images[:, None]).float() / 255, style=True)

    def references(self, ch, seed):
        pool = [i for i, c in enumerate(self.labels) if c != ch]
        return random.Random(seed).sample(pool, min(12, len(pool)))

    @torch.no_grad()
    def features(self, requests):
        refs = [self.references(*r) for r in requests]
        images = np.stack([self.printed[c] for c, _ in requests])
        content = self.net.encode(torch.tensor(images[:, None]).float() / 255)
        writer, glyph = [
            m[torch.tensor(refs)].transpose(1, 2).reshape(len(requests), -1, D) for m in self.memory
        ]
        return content, writer, glyph

    @torch.no_grad()
    def batch(self, requests, adapter=None):
        content, writer, glyph = self.features(requests)
        seq, states = self.net.generate(content, writer, glyph, adapter=adapter)
        return seq, states, writer, glyph, content
