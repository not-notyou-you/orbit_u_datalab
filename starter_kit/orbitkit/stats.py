"""Uncertainty and significance for model comparison.

- ``block_bootstrap``: moving-block bootstrap CI of a statistic of a time
  series of errors (block length ~ n^(1/3)); errors on consecutive dates are
  correlated, so plain resampling would be too optimistic.
- ``paired_bootstrap_diff``: CI of MAE(A) - MAE(B) with the same blocks for
  both models.
- ``diebold_mariano``: DM test with the Harvey-Leybourne-Newbold small-sample
  correction (t with n-1 df); negative statistic = model A more accurate.
  ``lag`` > 0 uses a Bartlett HAC variance as a robustness check.
- ``loss_diff_diagnostics``: lag-1 autocorrelation, effective n, Ljung-Box p
  and Cohen's dz of the loss differential.
- ``spatial_block_bootstrap``: for pixel maps; pixels are resampled in square
  spatial blocks per scene, identically for every model (paired).
- ``fit_verdict``: good fit / overfit / underfit from train-val-test scores.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import stats as sps


def block_length(n: int) -> int:
    return max(2, int(round(n ** (1 / 3))))


def _block_indices(n: int, length: int, rng) -> np.ndarray:
    n_blocks = math.ceil(n / length)
    starts = rng.integers(0, max(1, n - length + 1), n_blocks)
    return np.concatenate([np.arange(s, s + length) for s in starts])[:n]


def block_bootstrap(err, fn, B: int = 2000, length: int | None = None, seed: int = 42, level: float = 0.95):
    err = np.asarray(err, float)
    n = len(err)
    if n < 3:
        return float("nan"), float("nan")
    length = min(length or block_length(n), n)
    rng = np.random.default_rng(seed)
    vals = np.array([fn(err[_block_indices(n, length, rng)]) for _ in range(B)])
    a = (1 - level) / 2 * 100
    return float(np.percentile(vals, a)), float(np.percentile(vals, 100 - a))


def paired_bootstrap_diff(y, pa, pb, B: int = 2000, seed: int = 42, level: float = 0.95):
    """(CI low, CI high, P(A better)) of MAE(A) - MAE(B)."""
    y, pa, pb = (np.asarray(v, float) for v in (y, pa, pb))
    n = len(y)
    if n < 3:
        return float("nan"), float("nan"), float("nan")
    length = min(block_length(n), n)
    rng = np.random.default_rng(seed)
    d = np.empty(B)
    for b in range(B):
        i = _block_indices(n, length, rng)
        d[b] = np.mean(np.abs(pa[i] - y[i])) - np.mean(np.abs(pb[i] - y[i]))
    a = (1 - level) / 2 * 100
    return float(np.percentile(d, a)), float(np.percentile(d, 100 - a)), float(np.mean(d < 0))


def _autocov(x, k):
    x = np.asarray(x, float)
    xm = x - x.mean()
    return float(np.sum(xm[k:] * xm[:len(x) - k]) / len(x))


def diebold_mariano(e1, e2, power: int = 2, lag: int = 0, h: int = 1):
    """(statistic, two-sided p). Bartlett HAC variance with ``lag`` lags."""
    d = np.abs(np.asarray(e1, float)) ** power - np.abs(np.asarray(e2, float)) ** power
    n = len(d)
    if n < 3:
        return float("nan"), float("nan")
    var = _autocov(d, 0) + 2 * sum((1 - k / (lag + 1)) * _autocov(d, k) for k in range(1, lag + 1))
    if var <= 0:
        var = _autocov(d, 0)
    if var <= 0:
        return float("nan"), float("nan")
    stat = d.mean() / math.sqrt(var / n) * math.sqrt((n + 1 - 2 * h + h * (h - 1) / n) / n)
    return float(stat), float(2 * sps.t.sf(abs(stat), df=n - 1))


def loss_diff_diagnostics(e1, e2, power: int = 2) -> dict:
    d = np.abs(np.asarray(e1, float)) ** power - np.abs(np.asarray(e2, float)) ** power
    n = len(d)
    c0 = _autocov(d, 0)
    r1 = _autocov(d, 1) / c0 if c0 > 0 and n > 2 else 0.0
    out = {"r1": r1, "n_effective": float(np.clip(n * (1 - r1) / (1 + r1), 1, n)) if r1 > -1 else float(n)}
    try:
        from statsmodels.stats.diagnostic import acorr_ljungbox
        lag = max(1, min(4, n // 2 - 1))
        out["ljung_box_p"] = float(acorr_ljungbox(d, lags=[lag], return_df=True)["lb_pvalue"].iloc[0])
    except Exception:
        out["ljung_box_p"] = float("nan")
    sd = d.std(ddof=1) if n > 1 else 0.0
    out["cohen_dz"] = float(d.mean() / sd) if sd > 0 else float("nan")
    return out


def spatial_blocks(shape: tuple[int, int], block: int) -> np.ndarray:
    H, W = shape
    rr, cc = np.meshgrid(np.arange(H), np.arange(W), indexing="ij")
    return (rr // block) * (W // block + 1) + (cc // block)


def spatial_block_bootstrap(y, preds: dict, block_ids, metric_fns: dict, B: int = 300, seed: int = 42,
                            n_blocks: int | None = None, subset=None):
    """Bootstrap metric distributions for several models with shared draws.

    y: (N,) labels; preds: {model: (N,) scores}; block_ids: (N,) int block id
    (make them unique per scene); metric_fns: {name: fn(y, p, model) -> float};
    subset: optional (N,) bool mask passed through as ``y`` filter per draw.
    Returns {model: {metric: np.ndarray(B)}}.
    """
    block_ids = np.asarray(block_ids)
    order = np.argsort(block_ids, kind="stable")
    uniq, starts = np.unique(block_ids[order], return_index=True)
    ends = np.append(starts[1:], len(order))
    rng = np.random.default_rng(seed)
    k = n_blocks or len(uniq)
    out = {m: {name: [] for name in metric_fns} for m in preds}
    for _ in range(B):
        sel = rng.integers(0, len(uniq), k)
        idx = np.concatenate([order[starts[i]:ends[i]] for i in sel])
        for m, p in preds.items():
            for name, fn in metric_fns.items():
                out[m][name].append(fn(y[idx], p[idx], idx))
    return {m: {n: np.asarray(v, float) for n, v in d.items()} for m, d in out.items()}


def percentile_ci(values, level: float = 0.95):
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    if not len(v):
        return float("nan"), float("nan")
    a = (1 - level) / 2 * 100
    return float(np.percentile(v, a)), float(np.percentile(v, 100 - a))


def fit_verdict(train: float, val: float, test: float, underfit: float = 0.3, gap: float = 0.1,
                is_baseline: bool = False) -> str:
    if is_baseline:
        return "baseline (no trained parameters)"
    if train is None or not np.isfinite(train):
        return "unknown (no water in the training scenes)"
    if train < underfit and (not np.isfinite(test) or test < underfit):
        return "underfit"
    if train - val > gap and train - test > gap:
        return "overfit"
    return "good fit"
