"""Random Forest on per-pixel features.

Pixels are sampled from every training scene. Hyper-parameters are searched
with ``RandomizedSearchCV`` scored by PR-AUC, with folds grouped by scene
(GroupKFold) so that pixels of one scene never sit on both sides of a split.
Missing values (MODIS cloud, Sentinel-1 gaps) are imputed with the training
median; classes are balanced per tree.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .data import PXData

SPACE = {
    "randomforestclassifier__n_estimators": [150, 250, 400],
    "randomforestclassifier__max_depth": [8, 12, 16, 20],
    "randomforestclassifier__min_samples_leaf": [20, 50, 100, 200],
    "randomforestclassifier__max_features": ["sqrt", 0.5],
    "randomforestclassifier__max_samples": [0.3, 0.5, 0.8],
}
QUICK_TREES = [60, 100]


def train(P: PXData, preset: dict, seed: int, verbose: bool = True) -> dict:
    from sklearn.base import clone
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.model_selection import GroupKFold, RandomizedSearchCV
    from sklearn.pipeline import make_pipeline
    t0 = time.time()
    X, y, g = P.stack_tables(P.train_k, int(preset["samples_per_scene"]))
    if verbose:
        print(f"Training table: {X.shape[0]:,} pixels x {X.shape[1]} features from {len(P.train_k)} scenes, "
              f"water {y.mean():.1%}")
    pipe = make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                         RandomForestClassifier(class_weight="balanced_subsample", n_jobs=-1, random_state=seed))
    space = dict(SPACE)
    if preset.get("mode") == "quick":
        space["randomforestclassifier__n_estimators"] = QUICK_TREES
    rng = np.random.default_rng(seed)
    tune = rng.choice(len(y), min(int(preset["rf_tune_n"]), len(y)), replace=False)
    n_groups = len(np.unique(g[tune]))
    if n_groups >= 2 and 0 < y[tune].sum() < len(tune):
        rs = RandomizedSearchCV(pipe, space, n_iter=int(preset["rf_n_iter"]), scoring="average_precision",
                                cv=GroupKFold(n_splits=min(int(preset["rf_cv_max"]), n_groups)), n_jobs=1,
                                random_state=seed, refit=False)
        rs.fit(X[tune], y[tune], groups=g[tune])
        params = rs.best_params_
        cv = pd.DataFrame(rs.cv_results_)[["params", "mean_test_score", "std_test_score", "rank_test_score"]]
        cv = cv.sort_values("rank_test_score").reset_index(drop=True)
        if verbose:
            print(f"Best parameters {_short(params)}; CV PR-AUC {rs.best_score_:.4f}")
    else:
        params = {k: v[0] for k, v in space.items()}
        cv = pd.DataFrame()
    model = clone(pipe).set_params(**params).fit(X, y)
    est = model.named_steps["randomforestclassifier"]
    imp = pd.DataFrame({"feature": P.features, "importance": est.feature_importances_}).sort_values(
        "importance", ascending=False).reset_index(drop=True)
    return {"model": model, "params": _short(params), "cv": cv, "importance": imp, "train_s": time.time() - t0,
            "parameters": int(sum(t.tree_.node_count for t in est.estimators_))}


def _short(params: dict) -> dict:
    return {k.split("__")[-1]: (v.item() if hasattr(v, "item") else v) for k, v in params.items()}


def prob_fn(P: PXData, model, batch: int = 400_000):
    def f(k):
        X, _, idx = P.table(k)
        p = np.concatenate([model.predict_proba(X[i:i + batch])[:, 1] for i in range(0, len(X), batch)]) \
            if len(X) else np.zeros(0)
        out = np.zeros(P.H * P.W, np.float32)
        out[idx] = p
        return out.reshape(P.H, P.W)
    return f
