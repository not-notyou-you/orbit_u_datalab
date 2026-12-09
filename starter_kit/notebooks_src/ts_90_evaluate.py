# Orbit-U Starter Kit: time series, notebook 90

# %% [markdown]
# # TS 90 · Evaluate and compare
#
# Compares every model that has results in `results/timeseries/predictions/`: the baselines and
# whichever model notebooks you ran. All models are scored on the same test dates and on the same
# quantity, the total flooded area (km2).
#
# **Reading the numbers**
# - **MAE / RMSE**: typical error in km2 (RMSE punishes large misses more).
# - **R2**: share of the test variance explained; can be negative.
# - **Skill (MAE)**: `1 - MAE / MAE of persistence`. Above 0 means better than "no change".
# - **Confidence intervals**: from a moving-block bootstrap over test dates.
# - **Diebold-Mariano**: whether two models' errors differ more than chance. With few test dates the
#   test has little power, so "no significant difference" is common.
#
# **Choose on validation, report on test.** Picking the model with the best test score would make the
# test score optimistic.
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
from orbitkit.ts import evaluate as E

S = nb.session("timeseries")
T = ts.get(S)
pr = preset(S.cfg, "ts")
R = ts.load_results(S)
if not R:
    raise nb.KitStop("No results yet.", ["No time-series notebook has saved predictions."],
                     ["Run ts_10_baselines and at least one model notebook first."])
print("Models with results:", ", ".join(R))

# %% [markdown]
# ## 1. Metrics on the test dates

# %%
table = E.metrics_table(R, "test")
val_table = E.metrics_table(R, "val")
S.save_table(table, "ts_metrics_test")
S.save_table(val_table, "ts_metrics_val")
table.round(3)

# %% [markdown]
# **Is any model useful?** R2 below 0 means worse than predicting the mean of the test dates; skill at or
# below 0 means no better than persistence. The cell below warns when that happens, when no trained model beats
# the monthly climatology, when predictions are almost constant, and when the test dates are much wetter than
# the training dates.

# %%
warnings_test = E.quality_warnings(table, R, T.y_total[T.idx_train])
E.print_warnings(warnings_test)

# %%
E.plot_metrics(table)

# %%
seeds = E.seed_table(R, T)
seeds.round(3) if seeds is not None else print("No model was trained with several seeds (quick mode uses one).")

# %% [markdown]
# ## 2. Observed vs predicted

# %%
E.plot_predictions(T, R, "test")

# %%
E.plot_predictions(T, R, "val")

# %% [markdown]
# ## 3. Residuals
#
# Per track (did the harmonisation work?) and, when the data has rain, in wet vs dry months.

# %%
wet = None
if "rf7d" in T.obs or "rf_daily" in T.obs:
    rc = "rf7d" if "rf7d" in T.obs else "rf_daily"
    m = T.obs.iloc[T.idx_train].groupby("month")[rc].mean()
    wet = sorted(m[m > m.median()].index)
res = E.residuals(T, R, wet)
S.save_table(res, "ts_residuals")
res.round(3)

# %% [markdown]
# ## 4. Confidence intervals and significance

# %%
ci = E.bootstrap(R, B=int(pr["bootstrap"]), seed=int(S.cfg.get("run.seed")))
S.save_table(ci, "ts_bootstrap")
ci.round(3)

# %%
dm = E.dm_tests(R, B=int(pr["bootstrap"]), seed=int(S.cfg.get("run.seed")))
S.save_table(dm, "ts_diebold_mariano")
dm.round(4)

# %% [markdown]
# ## 5. What the models rely on

# %%
imp = E.plot_importance(R)
if imp is not None:
    S.save_table(imp, "ts_importance")

# %%
E.plot_curves(R)

# %% [markdown]
# ## 6. Flood status
#
# The area turned into a status with thresholds from the training period (`[status]` in
# orbitkit.toml): *normal*, *watch* (above the 75th percentile) and *warning* (above the 90th).

# %%
status, thr = E.status_table(T, R, S.cfg)
print(f"watch from {thr['watch_km2']:,.2f} km2, warning from {thr['warning_km2']:,.2f} km2")
status.round(3)

# %% [markdown]
# ## 7. Conclusions

# %%
for line in E.conclusions(table, dm, val_table, R, T.y_total[T.idx_train]):
    print("-", line)
