"""Low-rank residuals and a bounded width/pressure predictor for frozen SDT."""

import torch
from torch import nn

from .sdt import D


class Residual(nn.Module):
    def __init__(self, rank=8):
        super().__init__()
        self.down = nn.Linear(D, rank, bias=False)
        self.up = nn.Linear(rank, D, bias=False)
        nn.init.zeros_(self.up.weight)

    def forward(self, x):
        return x + self.up(self.down(x))


class Adapter(nn.Module):
    def __init__(self):
        super().__init__()
        self.writer = Residual()
        self.glyph = Residual()
        self.decoder = Residual()
        self.pressure = nn.Sequential(nn.Linear(D, 24), nn.SiLU(), nn.Linear(24, 1), nn.Sigmoid())

    def teacher(self, net, content, writer, glyph, seq):
        x = torch.cat([content, net.SeqtoEmb(seq[:, :-1])], 1)
        x = x * D**0.5 + net.pos[:, : x.size(1)]
        mask = torch.ones((x.size(1), x.size(1)), dtype=torch.bool, device=x.device).triu(1)
        x = net.wri_decoder(x, self.writer(writer), tgt_mask=mask)
        x = net.gly_decoder(x, self.glyph(glyph), tgt_mask=mask)
        x = self.decoder(x)
        return net.EmbtoSeq(x), self.pressure(x).squeeze(-1)
