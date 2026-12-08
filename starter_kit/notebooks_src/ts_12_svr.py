# Orbit-U Starter Kit: time series, notebook 12

# %% [markdown]
# # TS 12 · Support Vector Regression
#
# SVR with an RBF kernel fits a smooth function and ignores errors smaller than `epsilon`. It needs
# standardised inputs (done in preparation) and a standardised target (done here, with training
# statistics). With many block samples the hyper-parameter search uses a random subsample of the
# training rows; the final model is fitted on all of them.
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

S = nb.session("ts-svr")
T = ts.get(S)
pr = preset(S.cfg, "ts")
seed = int(S.cfg.get("run.seed"))

# %%
best = C.search(T, "SVR", C.svr_estimator(), C.svr_space(), pr["n_iter_search"], pr["max_search_samples"], seed,
                scale_y=True)
best["table"]

# %%
ds = best["ds"]
imp = E.permutation_importance(T, ds, C.tab_predictor(best), ds["m_te"], n_repeats=10, seed=seed)
imp.round(4)

# %%
ts.save_model(S, "SVR", best["model"])
ts.save_result(S, T, "SVR", "conventional", best["val"], best["test"],
               {"L": best["L"], "params": best["params"], "parameters": C.n_parameters(best["model"]),
                "train_s": best["fit_s"]}, importance=imp)
