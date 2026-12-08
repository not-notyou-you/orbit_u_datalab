"""Baselines every model has to beat.

- Persistence: the next area equals the last observed area.
- Same-track persistence: the last area observed on the same Sentinel-1 track
  (removes any remaining difference between tracks).
- Monthly climatology: the mean area of the target's calendar month over the
  training period (the overall training mean for months without training data).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .data import TSData


def _series(T: TSData, values, pos) -> pd.Series:
    return pd.Series(np.asarray(values, float), index=np.asarray(pos))


def persistence(T: TSData, pos) -> pd.Series:
    return _series(T, [T.y_total[t - 1] for t in pos], pos)


def same_track(T: TSData, pos) -> pd.Series:
    same = T.obs["same_track_pos"].values
    return _series(T, [T.y_total[same[t]] for t in pos], pos)


def climatology(T: TSData, pos) -> pd.Series:
    train = T.obs.iloc[T.idx_train]
    clim = train.groupby("month")["y_total"].mean()
    mean = float(train["y_total"].mean())
    months = T.obs["month"].values
    return _series(T, [clim.get(months[t], mean) for t in pos], pos)


def all_baselines(T: TSData) -> dict[str, tuple[pd.Series, pd.Series, dict]]:
    """{name: (val, test, info)}. Same-track persistence only with several tracks."""
    out = {}
    va, te = T.idx_val, T.idx_test
    out["Persistence"] = (persistence(T, va), persistence(T, te), {"parameters": 0, "L": 1})
    if T.obs["track"].nunique() > 1 and (T.obs["track"] != "unknown").any():
        out["Same-track persistence"] = (same_track(T, va), same_track(T, te), {"parameters": 0, "L": 1})
    n_months = T.obs.iloc[T.idx_train]["month"].nunique()
    out["Monthly climatology"] = (climatology(T, va), climatology(T, te), {"parameters": n_months, "L": 0})
    return out
