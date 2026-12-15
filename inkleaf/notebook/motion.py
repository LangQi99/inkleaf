"""Fine-tune the SDT mixture means from offline outlines, without inventing pen timing."""

import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import torch
from torch.nn import functional as F
from torch.nn.utils.rnn import pad_sequence

from inkleaf.assets import MODEL_SHA
from inkleaf.generator import Generator, stable_seed
from inkleaf.sdt import MOTION

from . import LOCAL, PROFILE


def signature(engine, generator):
    return {
        "version": 1,
        "pdf": engine.sha,
        "index": engine.index_sha,
        "base": MODEL_SHA,
        "adapter": generator.profile["adapter_sha256"],
        "intensity": generator.intensity,
    }


def load_motion(path, engine, generator):
    if not engine.sha or not engine.index_sha or not path.is_file():
        return False
    ck = torch.load(path, weights_only=True, map_location="cpu")
    if ck.get("signature") != signature(engine, generator):
        return False
    generator.backbone.net.set_motion(ck["weight"], ck["bias"])
    return True


@torch.no_grad()
def prefixes(generator, chars):
    """Collect the frozen state and discrete choices once per glyph, up to EOS."""
    head = generator.backbone.net.EmbtoSeq
    parts = []
    for start in range(0, len(chars), 64):
        jobs = [(ch, stable_seed(42, i)) for i, ch in enumerate(chars[start : start + 64], start)]
        seq, states, *_ = generator.backbone.batch(jobs, generator.adapter)
        hidden = F.relu(head.fc_1(states))
        modes = head.fc_2(hidden)[..., 3:23].argmax(-1)
        for features, mode, row in zip(hidden, modes, seq, strict=True):
            eos = torch.where(row[:, 4] > 0)[0]
            n = eos[0].item() if len(eos) else len(row)
            if n == 0:
                raise ValueError(f"底模未生成有效笔画，字库位置 {len(parts)}")
            parts.append((features[:n], mode[:n], row[:n]))
    return tuple(pad_sequence(items, batch_first=True) for items in zip(*parts, strict=True))


def raster(motion, draw, size=32):
    """Soft rasterizer. Lifted moves displace the pen but deposit no ink."""
    end = motion.cumsum(1)
    hi, lo = end.amax(1).clamp_min(0), end.amin(1).clamp_max(0)
    side = (hi - lo).amax(1).clamp_min(0.5)[:, None, None]
    # Match the 48/64 em of masks.centered, including the starting point.
    delta = motion / side * 0.75
    end = (end - ((hi + lo) / 2)[:, None, :]) / side * 0.75
    offsets = motion.new_tensor([0.125, 0.375, 0.625, 0.875])
    points = (end[:, :, None, :] - delta[:, :, None, :] * offsets[None, None, :, None]).flatten(
        1, 2
    )
    mass = (delta.norm(dim=-1) * draw * 0.25).repeat_interleave(4, dim=1)
    axis = (torch.arange(size, device=motion.device) + 0.5) / size - 0.5
    kernels = torch.exp(-0.5 * ((points[..., None] - axis) / 0.036).square())
    density = torch.bmm(kernels[:, :, 1].transpose(1, 2), kernels[:, :, 0] * mass[:, :, None])
    return 1 - torch.exp(-12 * density)


def shape(ink):
    axis = torch.linspace(-1, 1, ink.size(-1), device=ink.device)
    y, x = torch.meshgrid(axis, axis, indexing="ij")
    p = ink / ink.sum((1, 2), keepdim=True).clamp_min(0.1)

    def mean(t):
        return (t * p).sum((1, 2))

    cx, cy = mean(x), mean(y)
    vx = (mean(x * x) - cx**2).clamp_min(0.003)
    vy = (mean(y * y) - cy**2).clamp_min(0.003)
    return torch.stack(
        [cx, cy, 0.5 * (vx / vy).log(), (mean(x * y) - cx * cy) / (vx * vy).sqrt()], dim=-1
    )


def targets(masks, assignments, count):
    """Each variant contributes within its character. Each character has equal weight."""
    small = F.avg_pool2d(masks, 2)
    counts = torch.bincount(assignments, minlength=count)
    if (counts == 0).any():
        raise ValueError("笔迹微调缺少目标字形")

    def mean(data):
        sums = data.new_zeros(count, *data.shape[1:]).index_add_(0, assignments, data)
        return sums / counts.reshape(-1, *([1] * (data.ndim - 1)))

    return mean(small), mean(shape(small))


def fit_motion(layer, inputs, goals, *, steps=65, rate=0.00028):
    """Fit copies of the original SDT rows, retaining the base checkpoint for rollback."""
    hidden, modes, rows = inputs
    target, features = goals
    chosen = torch.stack((modes, 20 + modes), dim=-1)
    valid = rows[:, :, 2:4].sum(-1)
    # The previous token's pen state controls the segment ending at this token.
    down = valid * F.pad(1 - rows[:, :-1, 3], (1, 0), value=1)
    w0, b0 = layer.weight[MOTION].detach(), layer.bias[MOTION].detach()
    w, b = torch.nn.Parameter(w0.clone()), torch.nn.Parameter(b0.clone())
    opt = torch.optim.Adam([w, b], lr=rate)
    rnd = torch.Generator().manual_seed(23)
    batches = math.ceil(len(hidden) / 96)
    steps = max(steps, batches)
    for step in range(steps):
        if step == int(0.67 * steps):
            opt.param_groups[0]["lr"] = rate * 0.3
        if step % batches == 0:
            rest = torch.randperm(len(hidden), generator=rnd)
        j, rest = rest[:96], rest[96:]
        motion = F.linear(hidden[j], w, b).gather(-1, chosen[j]) * valid[j, :, None]
        pred = raster(motion, down[j])
        norm = pred.mean((1, 2), keepdim=True).clamp_min(0.04)
        truth_norm = target[j].mean((1, 2), keepdim=True).clamp_min(0.04)
        diff = pred / norm - target[j] / truth_norm
        pixels = diff.square().mean() + 0.65 * F.avg_pool2d(diff, 5).square().mean()
        moments = (shape(pred) - features[j]).abs().mean()
        # Anchor the original local displacements so fitting a silhouette cannot freely
        # rearrange the pen path. The PDF does not contain ground-truth trajectories.
        base = rows[j, :, :2]
        anchor = ((motion - base) / (0.2 + base.abs())).square().sum() / valid[j].sum()
        reg = (w - w0).square().mean() + (b - b0).square().mean()
        loss = pixels + 4 * moments + 42 * anchor + 13000 * reg
        opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_([w, b], 50, error_if_nonfinite=True)
        opt.step()
    return w.detach(), b.detach()


def finetune(directory=LOCAL):
    from .train import draw, partition, rasterize
    from .writer import Notebook

    torch.set_num_threads(3)
    engine = Notebook(directory)
    if not engine.records or not engine.index_sha:
        raise ValueError("请先用 prepare 从已标注的 PDF 重建本地字库")
    generator = Generator()
    prior = json.loads(PROFILE.read_text())["unseen"]
    chars, _, _ = partition(engine.pool, generator.traced, prior)
    if set(chars) - generator.backbone.printed.keys():
        raise ValueError("部分训练字不在底模字表内")
    pages = len({s["page"] for s in engine.records})
    print(f"共 {pages} 页，{len(engine.records)} 份原稿，{len(chars)} 种字", flush=True)
    ix = {c: i for i, c in enumerate(chars)}
    assignment = torch.tensor([ix[s["ch"]] for s in engine.records])
    masks = torch.from_numpy(rasterize(engine.records, draw, 93))
    goals = targets(masks, assignment, len(chars))
    inputs = prefixes(generator, chars)
    net = generator.backbone.net
    weight, bias = fit_motion(net.EmbtoSeq.fc_2, inputs, goals)
    net.set_motion(weight, bias)
    state = {
        "signature": signature(engine, generator),
        "weight": weight,
        "bias": bias,
        "pages": pages,
        "variants": len(engine.records),
        "identities": len(chars),
    }
    path = directory / "pdf" / "motion.pt"
    with TemporaryDirectory(dir=path.parent) as temp:
        stage = Path(temp) / path.name
        torch.save(state, stage)
        stage.replace(path)
    return path
