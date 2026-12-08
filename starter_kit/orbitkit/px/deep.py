"""ContextCNN and Temporal Transformer for the pixel-map task.

Both read ``seq_len`` frames of maps for each target scene (see data.py).

- ContextCNN: the frames are stacked on the channel axis, so the first
  convolution compares the dates directly; residual blocks with growing
  dilation (no downsampling) give every output pixel a wide neighbourhood.
- Temporal Transformer: each frame is embedded with a small convolution, then
  every pixel's sequence of frame embeddings (plus a learnt [CLS] token and a
  sinusoidal position code) goes through a Transformer encoder; the [CLS]
  output is classified.

Training on random patches: patches containing water are drawn more often
(``pos_patch_prob``) and flipped at random; the loss is class-weighted binary
cross-entropy plus Dice, on valid land pixels only; AdamW with a one-cycle
learning-rate schedule. Every ``val_every`` epochs the validation pool is
scored and the weights with the best validation PR-AUC are kept. Full maps
are predicted tile by tile with overlap.
"""

from __future__ import annotations

import math
import time

import numpy as np
import pandas as pd

from .. import dl
from ..metrics import average_precision, f1_at
from ..runtime import seed_everything
from .data import PXData

POS_PATCH_PROB = 0.6
FLIP_PROB = 0.5
LR_MAX = 2e-3
WEIGHT_DECAY = 1e-4
GRAD_CLIP = 1.0
SCENES_PER_EPOCH = 6


def build(name: str, P: PXData, preset: dict):
    t = dl.torch()
    nn, F = t.nn, t.nn.functional
    C, T = len(P.channels), P.seq_len

    class DilatedResBlock(nn.Module):
        def __init__(self, ch, dil, p_drop=0.1):
            super().__init__()
            self.c1 = nn.Conv2d(ch, ch, 3, padding=dil, dilation=dil)
            self.b1 = nn.BatchNorm2d(ch)
            self.c2 = nn.Conv2d(ch, ch, 3, padding=1)
            self.b2 = nn.BatchNorm2d(ch)
            self.drop = nn.Dropout2d(p_drop)

        def forward(self, x):
            h = F.gelu(self.b1(self.c1(x)))
            h = self.b2(self.c2(self.drop(h)))
            return F.gelu(x + h)

    class ContextCNN(nn.Module):
        def __init__(self, ch: int, dilations):
            super().__init__()
            self.stem = nn.Sequential(nn.Conv2d(T * C, ch, 3, padding=1), nn.BatchNorm2d(ch), nn.GELU())
            self.blocks = nn.Sequential(*[DilatedResBlock(ch, d) for d in dilations])
            self.head = nn.Conv2d(ch, 1, 1)

        def forward(self, x):
            return self.head(self.blocks(self.stem(x.flatten(1, 2))))[:, 0]

    def sinusoidal(n_pos, dim):
        pos = t.arange(n_pos, dtype=t.float32)[:, None]
        div = t.exp(t.arange(0, dim, 2, dtype=t.float32) * (-math.log(10000.0) / dim))
        pe = t.zeros(n_pos, dim)
        pe[:, 0::2] = t.sin(pos * div)
        pe[:, 1::2] = t.cos(pos * div)
        return pe

    class TemporalTransformer(nn.Module):
        def __init__(self, dim: int, heads: int, depth: int, mlp: int = 2, dropout: float = 0.1, chunk: int = 32768):
            super().__init__()
            self.chunk = chunk
            self.embed = nn.Sequential(nn.Conv2d(C, dim, 3, padding=1), nn.GELU(), nn.Conv2d(dim, dim, 1))
            self.register_buffer("pos_enc", sinusoidal(T + 1, dim)[None])
            self.cls = nn.Parameter(t.zeros(1, 1, dim))
            nn.init.trunc_normal_(self.cls, std=0.02)
            layer = nn.TransformerEncoderLayer(dim, heads, dim * mlp, dropout, activation="gelu", batch_first=True,
                                               norm_first=True)
            self.encoder = nn.TransformerEncoder(layer, depth, enable_nested_tensor=False)
            self.head = nn.Sequential(nn.LayerNorm(dim), nn.Linear(dim, dim // 2), nn.GELU(), nn.Linear(dim // 2, 1))

        def forward(self, x):
            B, Tn, Cn, Hh, Ww = x.shape
            e = self.embed(x.flatten(0, 1))
            e = e.view(B, Tn, -1, Hh, Ww).permute(0, 3, 4, 1, 2).reshape(B * Hh * Ww, Tn, -1)
            tokens = t.cat([self.cls.expand(e.shape[0], -1, -1), e], 1) + self.pos_enc[:, :Tn + 1]
            out = t.cat([self.encoder(z)[:, 0] for z in tokens.split(self.chunk, dim=0)], 0)
            return self.head(out).view(B, Hh, Ww)

    if name == "ContextCNN":
        return ContextCNN(int(preset["cnn_ch"]), list(preset["cnn_dilations"]))
    if name == "Transformer":
        return TemporalTransformer(int(preset["tt_dim"]), int(preset["tt_heads"]), int(preset["tt_depth"]))
    raise ValueError(name)


def receptive_field(preset: dict) -> int:
    d = list(preset["cnn_dilations"])
    return 1 + 2 * (1 + sum(d) + len(d))


def _patch_index(P: PXData, k: int):
    y, m = P.target(k)
    return np.flatnonzero((y * m).ravel() > 0), np.flatnonzero(m.ravel())


def sample_patches(P: PXData, ks, n: int, rng):
    t = dl.torch()
    S = P.patch
    xb, yb, mb = [], [], []
    for _ in range(n):
        k = int(ks[rng.integers(len(ks))])
        x_full = P.seq(k)
        y, m = P.target(k)
        pos, land = _patch_index(P, k)
        src = pos if (len(pos) and rng.random() < POS_PATCH_PROB) else land
        r, c = divmod(int(src[rng.integers(len(src))]), P.W)
        r0 = int(np.clip(r - S // 2, 0, max(P.H - S, 0)))
        c0 = int(np.clip(c - S // 2, 0, max(P.W - S, 0)))
        x = x_full[..., r0:r0 + S, c0:c0 + S].astype(np.float32)
        yy = y[r0:r0 + S, c0:c0 + S].astype(np.float32)
        mm = m[r0:r0 + S, c0:c0 + S].astype(np.float32)
        if rng.random() < FLIP_PROB:
            x, yy, mm = x[..., ::-1], yy[:, ::-1], mm[:, ::-1]
        if rng.random() < FLIP_PROB:
            x, yy, mm = x[..., ::-1, :], yy[::-1, :], mm[::-1, :]
        xb.append(np.ascontiguousarray(x))
        yb.append(np.ascontiguousarray(yy))
        mb.append(np.ascontiguousarray(mm))
    return t.from_numpy(np.stack(xb)), t.from_numpy(np.stack(yb)), t.from_numpy(np.stack(mb))


def masked_loss(logit, y, m, pos_weight: float):
    t = dl.torch()
    F = t.nn.functional
    pw = t.tensor(pos_weight, device=logit.device)
    bce = F.binary_cross_entropy_with_logits(logit, y, reduction="none", pos_weight=pw)
    bce = (bce * m).sum() / m.sum().clamp(min=1)
    p = t.sigmoid(logit) * m
    dice = 1 - (2 * (p * y).sum() + 1) / (p.sum() + (y * m).sum() + 1)
    return bce + dice


def predict_map(model, x_full: np.ndarray, device: str, tile: int, overlap: int) -> np.ndarray:
    t = dl.torch()
    model.eval()
    H, W = x_full.shape[-2:]
    tile = min(tile, max(H, W))
    out = np.zeros((H, W), np.float32)
    cnt = np.zeros((H, W), np.float32)
    stride = max(1, tile - 2 * overlap)
    lead = [(0, 0)] * (x_full.ndim - 2)
    with t.no_grad():
        for r in range(0, H, stride):
            for c in range(0, W, stride):
                r0, c0 = max(r - overlap, 0), max(c - overlap, 0)
                r1, c1 = min(r0 + tile, H), min(c0 + tile, W)
                x = x_full[..., r0:r1, c0:c1].astype(np.float32)
                x = np.pad(x, lead + [(0, tile - (r1 - r0)), (0, tile - (c1 - c0))])
                p = t.sigmoid(model(t.from_numpy(x)[None].to(device)))[0].float().cpu().numpy()
                out[r0:r1, c0:c1] += p[:r1 - r0, :c1 - c0]
                cnt[r0:r1, c0:c1] += 1
    return out / np.maximum(cnt, 1)


def prob_fn(P: PXData, model, device: str, preset: dict):
    def f(k):
        return predict_map(model, P.seq(k), device, int(preset["tile"]), int(preset["tile_overlap"]))
    return f


def train(name: str, P: PXData, preset: dict, device: str, seed: int, verbose: bool = True):
    """Returns (model with the best validation weights, history DataFrame, seconds)."""
    t = dl.torch()
    seed_everything(seed)
    rng = np.random.default_rng(seed)
    model = build(name, P, preset).to(device)
    epochs, steps, batch = int(preset["epochs"]), int(preset["steps_per_epoch"]), int(preset["batch"])
    opt = t.optim.AdamW(model.parameters(), lr=LR_MAX, weight_decay=WEIGHT_DECAY)
    sched = t.optim.lr_scheduler.OneCycleLR(opt, max_lr=LR_MAX, total_steps=epochs * steps)
    stopper = dl.EarlyStopping(patience=10 ** 9)
    hist = []
    t0 = time.time()
    for ep in range(1, epochs + 1):
        model.train()
        ks = rng.choice(P.train_k, min(SCENES_PER_EPOCH, len(P.train_k)), replace=False)
        losses = []
        for _ in range(steps):
            x, y, m = (a.to(device) for a in sample_patches(P, ks, batch, rng))
            opt.zero_grad()
            loss = masked_loss(model(x), y, m, P.pos_weight)
            loss.backward()
            t.nn.utils.clip_grad_norm_(model.parameters(), GRAD_CLIP)
            opt.step()
            sched.step()
            losses.append(loss.item())
        row = {"epoch": ep, "train_loss": float(np.mean(losses)), "lr": sched.get_last_lr()[0]}
        if ep % int(preset["val_every"]) == 0 or ep == epochs:
            pv = P.val_probs(prob_fn(P, model, device, preset))
            ap = average_precision(P.y_val, pv)
            row.update(val_PR_AUC=ap, val_F1_at_0_5=f1_at(P.y_val, pv, 0.5))
            stopper.step(-ap if np.isfinite(ap) else np.inf, model, ep)
            if verbose:
                print(f"{name} epoch {ep:3d}/{epochs}: loss {row['train_loss']:.4f} | validation PR-AUC {ap:.4f}")
        hist.append(row)
    stopper.restore(model)
    h = pd.DataFrame(hist)
    h["best_epoch"] = stopper.best_epoch
    if verbose:
        print(f"{name}: best validation PR-AUC {-stopper.best:.4f} at epoch {stopper.best_epoch}; "
              f"{dl.n_parameters(model):,} parameters; {time.time() - t0:.0f} s")
    return model, h, time.time() - t0
