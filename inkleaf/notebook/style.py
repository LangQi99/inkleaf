"""Learn a bounded, glyph-dependent contour correction from all variants in the PDF."""

import torch
from torch import nn
from torch.nn import functional as F

from .calibration import features


class ShapeModel(nn.Module):
    """Only shape and ink coverage enter the network, never a page or character ID."""

    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(19, 24), nn.Tanh(), nn.Linear(24, 22))
        nn.init.zeros_(self.net[-1].bias)
        nn.init.zeros_(self.net[-1].weight)

    def forward(self, x):
        coarse = F.avg_pool2d(x, 16).flatten(1)
        inp = torch.cat((features(x), 3 * (coarse - 0.17)), dim=1)
        p = self.net(inp).tanh()
        width, lean, rise, spread = p[:, :4].unbind(1)
        one = torch.ones_like(lean)
        zero = torch.zeros_like(lean)
        theta = torch.stack(
            [(0.24 * width).exp(), 0.23 * lean, zero, 0.16 * rise, one, zero], 1
        ).view(-1, 2, 3)
        grid = F.affine_grid(theta, x.size(), align_corners=False)
        # A continuous displacement field moves the original strokes together.
        delta = p[:, 4:].reshape(-1, 2, 3, 3)
        delta = F.interpolate(delta, x.shape[-2:], mode="bilinear", align_corners=True)
        grid = grid + 0.055 * delta.permute(0, 2, 3, 1)
        ink = F.grid_sample(x, grid, align_corners=False)
        edge = F.max_pool2d(ink, 3, 1, 1) - ink
        return (ink + (0.09 + 0.34 * spread[:, None, None, None]) * edge).clamp(0, 1)

    @torch.inference_mode()
    def correct(self, mask):
        x = torch.as_tensor(mask, dtype=torch.float32)[None, None]
        return self(x)[0, 0].numpy()

    def export(self):
        return {k: v.tolist() for k, v in self.state_dict().items()}

    @classmethod
    def load(cls, state):
        model = cls()
        model.load_state_dict({k: torch.tensor(v, dtype=torch.float32) for k, v in state.items()})
        return model.eval().requires_grad_(False)


def aggregate(masks, assignments, size):
    """Reduce the loss targets per character, preserving every variant's contribution."""
    weights = torch.bincount(assignments, minlength=size)
    if (weights == 0).any():
        raise ValueError("每个训练字至少需要一份原稿")

    def mean(t):
        sums = t.new_zeros(size, *t.shape[1:])
        sums.index_add_(0, assignments, t)
        return sums / weights.view(size, *([1] * (t.ndim - 1)))

    return mean(masks), mean(features(masks))


def fit_style(x, target, moments, *, epochs=24):
    # Equal total weight per character. Shuffle full passes so rare letters are never skipped.
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(6791)
        net = ShapeModel()
        opt = torch.optim.AdamW(net.parameters(), lr=0.012, weight_decay=0.04)
        coarse = F.avg_pool2d(target, 5)
        for epoch in range(epochs):
            if epoch == 2 * epochs // 3:
                opt.param_groups[0]["lr"] *= 0.25
            for j in torch.randperm(len(x)).split(96):
                ink = net(x[j])
                shape = (features(ink) - moments[j]).abs().mean()
                detail = (F.avg_pool2d(ink, 5) - coarse[j]).square().mean()
                overlap = 2 * (ink * target[j]).sum((2, 3)) / (ink + target[j]).sum((2, 3))
                area = torch.sigmoid((ink - 0.40) * 19).sum((2, 3)).log()
                mass = (area[:, 0] - moments[j, 2] - 6.60).abs().mean()
                loss = shape + 2.5 * detail + 0.68 * mass - 0.30 * overlap.mean()
                opt.zero_grad()
                loss.backward()
                opt.step()
    return net.eval().requires_grad_(False)
