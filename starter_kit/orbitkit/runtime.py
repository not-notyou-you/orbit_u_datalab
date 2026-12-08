"""Run modes, device, seeds, and rough time / memory estimates.

``quick`` is meant to finish on a laptop CPU in minutes: one seed, few
hyper-parameter candidates, few epochs, small pixel samples. ``full``
follows the research notebooks. Any single value can be overridden in
orbitkit.toml under [models.<task>], e.g. ``[models.ts] seeds = [42, 43]``.
"""

from __future__ import annotations

import os
import random
import time
from contextlib import contextmanager

import numpy as np

PRESETS = {
    "ts": {
        "quick": dict(seeds=[42], seeds_tuning=[42], n_iter_search=4, n_configs_dl=4, max_epochs=150,
                      patience=25, max_search_samples=2000, bootstrap=500, rf_trees=[100, 200]),
        "full": dict(seeds=[42, 43, 44, 45, 46], seeds_tuning=[42, 43, 44], n_iter_search=20, n_configs_dl=16,
                     max_epochs=300, patience=30, max_search_samples=4000, bootstrap=2000,
                     rf_trees=[200, 400, 600]),
    },
    "px": {
        "quick": dict(samples_per_scene=4000, val_samples=20000, rf_n_iter=3, rf_tune_n=12000, rf_cv_max=3,
                      epochs=4, steps_per_epoch=12, val_every=2, batch=8, bootstrap=60, fit_train_scenes=2,
                      norm_scenes=3, norm_samples=20000, cnn_ch=16, cnn_dilations=[1, 2, 4, 1], tt_dim=32,
                      tt_heads=2, tt_depth=1, tile=64, tile_overlap=8),
        "full": dict(samples_per_scene=40000, val_samples=150000, rf_n_iter=12, rf_tune_n=150000, rf_cv_max=5,
                     epochs=40, steps_per_epoch=80, val_every=2, batch=16, bootstrap=300, fit_train_scenes=6,
                     norm_scenes=8, norm_samples=200000, cnn_ch=48, cnn_dilations=[1, 2, 4, 8, 16, 1],
                     tt_dim=64, tt_heads=4, tt_depth=2, tile=128, tile_overlap=16),
    },
}


def preset(cfg, task: str) -> dict:
    mode = str(cfg.get("run.mode", "quick")).lower()
    mode = "full" if mode == "full" else "quick"
    p = dict(PRESETS[task][mode])
    p.update(cfg.get(f"models.{task}", {}) or {})
    p["mode"] = mode
    return p


def seed_everything(seed: int) -> None:
    random.seed(seed)
    os.environ["PYTHONHASHSEED"] = str(seed)
    np.random.seed(seed)
    try:
        import torch
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
    except ImportError:
        pass


def device(cfg=None) -> str:
    want = str(cfg.get("run.device", "auto")) if cfg is not None else "auto"
    try:
        import torch
    except ImportError:
        return "cpu"
    if want != "auto":
        return want
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


@contextmanager
def timer(out: dict, key: str):
    t0 = time.perf_counter()
    yield
    out[key] = time.perf_counter() - t0


# Seconds per unit, measured on a 4-core laptop CPU in quick mode. Deliberately
# rough: the point is "minutes or hours", not a promise.
_SECONDS = {
    "load": 0.6,           # per observation per megapixel read (full resolution)
    "eda": 20.0,           # fixed
    "timeseries": 30.0, "ts-rf": 40.0, "ts-svr": 20.0, "ts-lstm": 90.0, "ts-cnn1d": 90.0,
    "pixelmap": 30.0, "px-rf": 60.0, "px-contextcnn": 240.0, "px-transformer": 360.0,
}
_FULL_FACTOR = {"ts-lstm": 40, "ts-cnn1d": 40, "ts-rf": 10, "ts-svr": 10, "px-contextcnn": 30,
                "px-transformer": 30, "px-rf": 15}


def estimate(component: str, n_obs: int, ref_shape, step: int, mode: str = "quick", gpu: bool = False) -> dict:
    """{'minutes': float, 'ram_gb': float} rough estimate for one component."""
    H, W = ref_shape[0] // max(step, 1), ref_shape[1] // max(step, 1)
    mpx_full = ref_shape[0] * ref_shape[1] / 1e6
    secs = _SECONDS.get(component, 30.0)
    scale = max(0.3, (H * W) / 40_000) ** 0.7 * max(1.0, n_obs / 60) ** 0.5
    secs *= scale
    if mode == "full":
        secs *= _FULL_FACTOR.get(component, 3)
    if gpu and component in ("ts-lstm", "ts-cnn1d", "px-contextcnn", "px-transformer"):
        secs /= 8
    load = _SECONDS["load"] * n_obs * mpx_full
    ram = (n_obs * H * W * 2 * 8) / 1e9 + mpx_full * 4 * 3 / 1e3 + 0.6
    if component.startswith("px-") and component != "px-rf":
        ram += 0.8
    return {"minutes": round((secs + (load if component in ("core", "eda") else 0)) / 60, 1),
            "ram_gb": round(ram, 1)}
