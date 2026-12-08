# Orbit-U Starter Kit: time series, notebook 21

# %% [markdown]
# # TS 21 · 1D-CNN
#
# A one-dimensional convolutional network slides filters along the history. The convolutions are
# causal (they only look back) and dilated (1, 2, 4 steps), and the result is pooled over time
# (mean and max) before the dense head.
#
# **Tuning.** A few random configurations (`n_configs_dl`; lookback included) are each trained with
# several seeds and scored on the mean validation MAE, because on a short series the random seed alone
# can move the result a lot. The best configuration is then trained with every seed, and the seeds'
# predictions are averaged. Training stops when the validation MAE has not improved for `patience`
# epochs, and the best epoch's weights are kept.
#
# Quick mode uses one seed and few configurations; full mode follows the research notebook (5 seeds,
# 16 configurations).
# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

from orbitkit import dl, nb, ts
from orbitkit.runtime import preset
from orbitkit.ts import deep as D, evaluate as E

S = nb.session("ts-cnn1d")
T = ts.get(S)
pr = preset(S.cfg, "ts")
seed = int(S.cfg.get("run.seed"))
device = dl.setup(S.cfg)

# %%
cfg, tuning = D.tune(T, "1D-CNN", pr, device, seed)
tuning.round(4).head(10)

# %%
result = D.train_seeds(T, "1D-CNN", cfg, pr, device)
E.plot_curves({"1D-CNN": {"curves": result["curves"]}})

# %%
ds = result["ds"]
imp = E.permutation_importance(T, ds, D.ensemble_predictor(result, device), ds["m_te"], n_repeats=10, seed=seed)
imp.round(4)

# %%
for r in result["runs"]:
    ts.save_model(S, "1D-CNN", r["model"], seed=r["seed"])
ts.save_result(S, T, "1D-CNN", "deep learning", result["val"], result["test"],
               {"L": cfg["L"], "config": cfg, "parameters": result["parameters"], "train_s": result["seconds"],
                "seeds": list(pr["seeds"])},
               importance=imp, curves=result["curves"], seeds=result["seeds"])
