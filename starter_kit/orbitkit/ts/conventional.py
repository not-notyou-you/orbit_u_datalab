"""Random Forest and SVR for the time-series task.

For every candidate lookback the hyper-parameters are searched with
``RandomizedSearchCV`` and chronological cross-validation folds made of whole
dates inside the training period (all blocks of one date stay in the same
fold). The lookback is then chosen on the validation MAE of the total area,
and the model is refitted on the full training period.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from ..split import time_series_cv
from .data import TSData

RF_SPACE = {"max_depth": [None, 4, 6, 8, 12], "min_samples_leaf": [1, 2, 4, 8], "max_features": ["sqrt", 0.3, 0.5, 1.0]}


def svr_space():
    from scipy.stats import loguniform, uniform
    return {"C": loguniform(1e-1, 1e2), "gamma": loguniform(1e-4, 1e-1), "epsilon": uniform(0.01, 0.29)}


def rf_estimator(seed: int):
    from sklearn.ensemble import RandomForestRegressor
    return RandomForestRegressor(random_state=seed, n_jobs=-1)


def svr_estimator():
    from sklearn.svm import SVR
    return SVR(kernel="rbf", cache_size=1000)


def n_parameters(model) -> int:
    if hasattr(model, "estimators_"):
        return int(sum(e.tree_.node_count for e in model.estimators_))
    if hasattr(model, "support_vectors_"):
        return int(model.support_vectors_.size + model.dual_coef_.size)
    return 0


def search(T: TSData, name: str, estimator, space: dict, n_iter: int, max_samples: int, seed: int,
           scale_y: bool = False, strategy: str | None = None, lookbacks=None, verbose: bool = True) -> dict:
    from sklearn.base import clone
    from sklearn.model_selection import RandomizedSearchCV
    results = []
    for L in (lookbacks or T.lookbacks):
        ds = T.dataset(strategy, L)
        idx = np.flatnonzero(ds["m_tr"])
        if len(idx) > max_samples:
            idx = np.sort(np.random.default_rng(seed).choice(idx, max_samples, replace=False))
        y = ds["y"][idx]
        mu, sd = (ds["y_mu"], ds["y_sd"]) if scale_y else (0.0, 1.0)
        cv = time_series_cv(ds["tidx"][idx], n_splits=4)
        n_combos = np.prod([len(v) for v in space.values() if isinstance(v, list)]) if all(
            isinstance(v, list) for v in space.values()) else n_iter
        cs = RandomizedSearchCV(estimator, space, n_iter=int(min(n_iter, n_combos)), scoring="neg_mean_absolute_error",
                                cv=cv, random_state=seed, n_jobs=-1, refit=False)
        cs.fit(ds["tab"][idx], (y - mu) / sd, sample_weight=ds["w"][idx])
        params = {k: (v.item() if hasattr(v, "item") else v) for k, v in cs.best_params_.items()}
        params = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in params.items()}
        model = clone(estimator).set_params(**params)
        t0 = time.time()
        m = ds["m_tr"]
        model.fit(ds["tab"][m], (ds["y"][m] - mu) / sd, sample_weight=ds["w"][m])
        fit_s = time.time() - t0

        def predict(X, model=model, mu=mu, sd=sd):
            return model.predict(X) * sd + mu
        val_mae = T.mae_total(predict(ds["tab"][ds["m_va"]]), ds, ds["m_va"])
        results.append({"L": L, "model": model, "predict": predict, "params": params,
                        "cv_mae_fraction": -cs.best_score_ * sd, "val_mae": val_mae, "fit_s": fit_s})
        if verbose:
            print(f"{name} L={L:2d}: CV MAE (water fraction) {-cs.best_score_ * sd:.4f} | validation MAE "
                  f"{val_mae:,.3f} km2 | {params}")
    best = min(results, key=lambda r: r["val_mae"])
    ds = T.dataset(strategy, best["L"])
    best["val"] = T.totals(best["predict"](ds["tab"][ds["m_va"]]), ds, ds["m_va"])
    best["test"] = T.totals(best["predict"](ds["tab"][ds["m_te"]]), ds, ds["m_te"])
    best["ds"] = ds
    best["table"] = pd.DataFrame([{k: v for k, v in r.items() if k in ("L", "params", "cv_mae_fraction", "val_mae",
                                                                         "fit_s")} for r in results])
    if verbose:
        print(f">> {name}: lookback {best['L']} chosen on validation.")
    return best


def tab_predictor(best: dict):
    """predict(xs, xe) for permutation importance."""
    def f(xs, xe):
        return best["predict"](np.concatenate([xs.reshape(len(xs), -1), xe], axis=1))
    return f
