"""Chronological splits. Nothing from the future ever reaches training.

Fractions apply to TARGET time steps (observations that are predicted), not to
all observations: the first ``history`` observations only ever serve as input.
"""

from __future__ import annotations

import numpy as np


def chrono_split(targets, train_frac: float, val_frac: float, min_train: int = 2, min_each: int = 1):
    """Split an ordered sequence of target indices into train / val / test.

    Raises ValueError with a readable message when there are too few targets.
    """
    targets = np.asarray(list(targets))
    n = len(targets)
    n_test = max(min_each, int(round(n * (1 - train_frac - val_frac))))
    n_val = max(min_each, int(round(n * val_frac)))
    n_tr = n - n_val - n_test
    if n_tr < min_train:
        raise ValueError(
            f"Only {n} target observations: cannot make a chronological split with at least "
            f"{min_train} training, {min_each} validation and {min_each} test observations. "
            "Download a longer date range.")
    return targets[:n_tr], targets[n_tr:n_tr + n_val], targets[n_tr + n_val:]


def rolling_origin(targets, n_folds: int, test_size: int, val_size: int, min_train: int = 2):
    """Expanding-window folds; the last fold ends at the last target."""
    targets = np.asarray(list(targets))
    folds = []
    for k in range(n_folds):
        end = len(targets) - (n_folds - 1 - k) * test_size
        start = end - test_size
        trval = targets[:start]
        if len(trval) - val_size < min_train or start < 0:
            continue
        folds.append({"fold": k + 1, "train": trval[:-val_size], "val": trval[-val_size:],
                      "test": targets[start:end]})
    return folds


def time_series_cv(groups: np.ndarray, n_splits: int = 4):
    """Chronological CV folds over unique, ordered group ids (dates), mapped to rows."""
    from sklearn.model_selection import TimeSeriesSplit
    uniq = np.unique(groups)
    n_splits = max(2, min(n_splits, len(uniq) - 1))
    return [(np.flatnonzero(np.isin(groups, uniq[a])), np.flatnonzero(np.isin(groups, uniq[b])))
            for a, b in TimeSeriesSplit(n_splits=n_splits).split(uniq)]
