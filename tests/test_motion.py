"""Small CPU-only checks, independent of the user's PDF or SDT weights."""

from types import SimpleNamespace

import pytest
import torch
from torch import nn

from inkleaf.notebook.motion import fit_motion, load_motion, raster, signature, targets
from inkleaf.sdt import MOTION, SDT, Projection, motion_means


def test_pen_up_moves_do_not_draw_connectors():
    delta = torch.tensor([[[0.0, 1.0], [1.0, -1.0], [0.0, 1.0]]], requires_grad=True)
    ink = raster(delta, torch.tensor([[1.0, 0.0, 1.0]]))
    assert ink[:, :, 3:6].max() > 0.5 and ink[:, :, -6:-3].max() > 0.5
    assert ink[:, 10:22, 10:22].max() < 0.001
    ink.sum().backward()
    assert delta.grad.isfinite().all() and delta.grad.abs().max() > 0


def test_finetune_uses_all_variants_and_does_not_mutate_source():
    masks = torch.zeros((3, 64, 64))
    masks[0, 10:55, 12:20] = 1
    masks[1, 10:55, 40:48] = 1
    masks[2, 30:38, 10:55] = 1
    goals = targets(masks, torch.tensor([0, 0, 1]), 2)
    pooled = nn.functional.avg_pool2d(masks, 2)
    assert torch.equal(goals[0][0], pooled[:2].mean(0))
    with pytest.raises(ValueError, match="缺少"):
        targets(masks, torch.tensor([0, 0, 1]), 3)
    layer = nn.Linear(4, 123).requires_grad_(False)
    original = layer.weight.clone()
    features = torch.arange(24, dtype=torch.float32).reshape(2, 3, 4) / 12
    modes = torch.tensor([[2, 3, 7], [4, 5, 2]])
    seq = torch.zeros((2, 3, 5))
    seq[..., :2] = layer(features)[..., MOTION].gather(-1, torch.stack([modes, modes + 20], -1))
    seq[..., 2] = 1
    w, b = fit_motion(layer, (features, modes, seq), goals, steps=3)
    assert torch.equal(layer.weight, original)
    assert w.isfinite().all() and b.isfinite().all()
    assert not torch.equal(w, original[MOTION])
    assert torch.equal(w[0], original[23])  # This mixture was never chosen.


def test_motion_checkpoint_and_frozen_prefix(tmp_path):
    # No CNN or external checkpoint is required for testing the SDT output projection.
    net = SDT.__new__(SDT)
    nn.Module.__init__(net)
    net.EmbtoSeq = Projection(5, 123).eval().requires_grad_(False)
    net.prefix_head = None
    generator = SimpleNamespace(
        backbone=SimpleNamespace(net=net), profile={"adapter_sha256": "adapter"}, intensity=0.48
    )
    engine = SimpleNamespace(sha="source", index_sha="index")
    x = torch.ones((3, 2, 5))
    before = net.EmbtoSeq(x)
    layer = net.EmbtoSeq.fc_2
    path = tmp_path / "motion.pt"
    assert not load_motion(path, engine, generator)
    w, b = layer.weight[MOTION].clone(), layer.bias[MOTION] + 0.125
    torch.save({"signature": signature(engine, generator), "weight": w, "bias": b}, path)
    engine.index_sha = "changed"
    assert not load_motion(path, engine, generator)
    assert net.prefix_head is None
    engine.index_sha = "index"
    assert load_motion(path, engine, generator)
    after = net.EmbtoSeq(x)
    assert torch.equal(net.prefix_head(x), before)
    assert torch.equal(before[..., :23], after[..., :23])
    assert torch.equal(before[..., 63:], after[..., 63:])
    torch.testing.assert_close(motion_means(after), motion_means(before) + 0.125)
    with pytest.raises(ValueError):
        net.set_motion(w, b * float("nan"))
    assert torch.equal(net.EmbtoSeq(x), after)
