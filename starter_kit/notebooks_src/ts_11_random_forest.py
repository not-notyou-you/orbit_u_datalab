# Orbit-U Starter Kit: time series, notebook 11

# %% [markdown]
# # TS 11 · Random Forest
#
# An ensemble of decision trees on the flattened inputs (every history step side by side, plus the
# target-date features). Trees need no scaling, handle non-linear effects of rain and season, and give
# a strong reference for the deep models.
#
# For each candidate lookback, the hyper-parameters (number of trees, depth, leaf size, features per
# split) are searched with chronological cross-validation folds made of whole dates inside the training
# period. The lookback is then chosen on the validation MAE of the total area.
# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

from orbitkit import nb, ts
from orbitkit.runtime import preset
from orbitkit.ts import conventional as C, evaluate as E

S = nb.session("ts-rf")
T = ts.get(S)
pr = preset(S.cfg, "ts")
seed = int(S.cfg.get("run.seed"))

# %%
space = dict(C.RF_SPACE, n_estimators=list(pr["rf_trees"]))
best = C.search(T, "Random Forest", C.rf_estimator(seed), space, pr["n_iter_search"], pr["max_search_samples"], seed)
best["table"]

# %% [markdown]
# ## Permutation importance
#
# How much the test MAE grows when one group of inputs is shuffled (a variable with all its lags).
# Large values mean the model relies on that information.

# %%
ds = best["ds"]
imp = E.permutation_importance(T, ds, C.tab_predictor(best), ds["m_te"], n_repeats=10, seed=seed)
imp.round(4)

# %%
ts.save_model(S, "Random Forest", best["model"])
ts.save_result(S, T, "Random Forest", "conventional", best["val"], best["test"],
               {"L": best["L"], "params": best["params"], "parameters": C.n_parameters(best["model"]),
                "train_s": best["fit_s"]}, importance=imp)
