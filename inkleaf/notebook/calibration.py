"""Character-disjoint calibration of the frozen writer's output from raster supervision."""

import torch
from torch.nn import functional as F


def transform(x, params):
    # Inverse warp. Width and slant, vertical lean and edge growth share a writer.
    width, lean, rise, growth = params
    z = width * 0
    matrix = torch.stack([width.exp(), lean, z, rise, z + 1, z]).reshape(1, 2, 3)
    grid = F.affine_grid(matrix.expand(len(x), -1, -1), x.shape, align_corners=False)
    a = F.grid_sample(x, grid, align_corners=False)
    edge = F.max_pool2d(a, 3, 1, 1) - a
    return (a + growth * edge).clamp(0, 1)


def features(x):
    axis = torch.linspace(-1, 1, x.shape[-1])
    y, z = torch.meshgrid(axis, axis, indexing="ij")
    pix = x.sum((-2, -1)).clamp_min(1)
    mu = x / pix[:, :, None, None]

    def mean(v):
        return (mu * v).sum((-2, -1))

    x2, y2 = mean(z * z) - mean(z) ** 2, mean(y * y) - mean(y) ** 2
    cov = mean(y * z) - mean(y) * mean(z)
    return torch.cat([0.5 * (x2 / y2).log(), cov / (x2 * y2).sqrt(), (pix / 750).log()], dim=1)


def fit(x, y):
    # Cap the degrees of freedom. No identity labels or individual offsets are inputs.
    raw = torch.zeros(4, requires_grad=True)
    opt = torch.optim.Adam([raw], lr=0.09)
    limit = torch.tensor([0.30, 0.24, 0.17, 0.65])
    ref_feats = features(y)
    for _ in range(60):
        opt.zero_grad()
        params = limit * raw.tanh()
        pred = transform(x, params)
        loss = (features(pred) - ref_feats).abs().mean()
        loss += 1.25 * (F.avg_pool2d(pred, 6) - F.avg_pool2d(y, 6)).abs().mean()
        loss += 0.12 * params.square().mean()
        loss.backward()
        opt.step()
    return limit * raw.detach().tanh()


def correct(mask, theta):
    x = torch.tensor(mask, dtype=torch.float32)[None, None]
    return transform(x, torch.tensor(theta))[0, 0].numpy()
