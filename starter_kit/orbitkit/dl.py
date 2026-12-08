"""Deep-learning base shared by both tasks (needs PyTorch: requirements/dl.txt)."""

from __future__ import annotations

import copy

import numpy as np

from .nb import KitStop


def torch():
    try:
        import torch as _t
        return _t
    except ImportError:
        raise KitStop("PyTorch is not installed.", ["The deep models (LSTM, 1D-CNN, ContextCNN, Transformer) need it."],
                      ["pip install -r requirements/dl.txt  (for an NVIDIA GPU, install the CUDA build first: "
                       "https://pytorch.org/get-started/locally/)"]) from None


def setup(cfg=None, threads: int | None = None) -> str:
    """Pick the device ([run] device) and make runs repeatable."""
    from .runtime import device
    t = torch()
    dev = device(cfg)
    if threads:
        t.set_num_threads(threads)
    t.backends.cudnn.benchmark = False
    print(f"PyTorch {t.__version__}, device {dev}")
    return dev


def n_parameters(model) -> int:
    return int(sum(p.numel() for p in model.parameters() if p.requires_grad))


def sample_configs(space: dict, n: int, seed: int) -> list[dict]:
    """``n`` distinct random configurations from a dict of value lists."""
    rng = np.random.default_rng(seed)
    out, seen = [], set()
    total = int(np.prod([len(v) for v in space.values()]))
    while len(out) < min(n, total) and len(seen) < 10000:
        c = {k: v[rng.integers(len(v))] for k, v in space.items()}
        c = {k: (v.item() if hasattr(v, "item") else v) for k, v in c.items()}
        key = tuple(sorted(c.items()))
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


class EarlyStopping:
    """Keeps the best weights by a validation score (lower is better)."""

    def __init__(self, patience: int):
        self.patience, self.best, self.best_epoch, self.state, self.bad = patience, np.inf, -1, None, 0

    def step(self, score: float, model, epoch: int) -> bool:
        """Returns True when training should stop."""
        if np.isfinite(score) and score < self.best - 1e-9:
            self.best, self.best_epoch, self.bad = score, epoch, 0
            self.state = copy.deepcopy(model.state_dict())
        else:
            self.bad += 1
        return self.bad > self.patience

    def restore(self, model):
        if self.state is not None:
            model.load_state_dict(self.state)
        return model
