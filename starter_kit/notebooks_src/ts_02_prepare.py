# Orbit-U Starter Kit: time series, notebook 02 (source; built into notebooks/ts_02_prepare.ipynb)

# %% [markdown]
# # TS 02 · Prepare the time series
#
# **The question.** Given everything observed up to one Sentinel-1 date, how large will the flooded
# area be at the next one? This is a one-step-ahead forecast of a single number (km2) per date.
#
# This notebook turns the loaded data into that series and into model-ready datasets. Every later
# time-series notebook reuses what it builds (cached in `cache/`), so run it first. It decides, and
# prints with reasons:
#
# 1. **Quality control.** With Sentinel-1, the permanent water (pixels water on at least 90% of the
#    training dates) should always be detected. A date where it suddenly disappears is a detection
#    failure, not a drought, and is removed.
# 2. **Measurement region.** Area is measured in the same pixels on every date.
# 3. **Targets and split.** The first `Lmax` observations are history only; the rest are targets,
#    split in time order into train (70%), validation (15%) and test (15%). Nothing is shuffled: the
#    models are always tested on dates after the ones they learnt from.
# 4. **Track harmonisation.** With several Sentinel-1 tracks, each gets the water threshold that makes
#    its area agree with a reference track on pairs of dates at most 2 days apart (training pairs only).
# 5. **AOI or blocks.** The series can be modelled as one total, or as one series per square block
#    (more samples for the models, the same total). The kit compares both on validation.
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
from orbitkit.ts import evaluate as E

S = nb.session("timeseries")
T = ts.get(S, rebuild=True)

# %% [markdown]
# ## 1. The target series and the split

# %%
E.plot_split(T)

# %% [markdown]
# ## 2. Quality control and track thresholds

# %%
T.qc.round({"core_detected": 3, "core_before": 3}) if "core_detected" in T.qc else print("No quality-control reference (MODIS labels, or no permanent water).")

# %%
T.calibration if len(T.calibration) else print("One track (or MODIS labels): no harmonisation needed.")

# %% [markdown]
# ## 3. Features
#
# **History steps** (one row per past observation, `L` rows): water fraction, backscatter mean and 10th
# percentile in the area (Sentinel-1), rain, MODIS NDWI, days since the previous observation and the
# orbit direction.
#
# **Target date** (known without the Sentinel-1 image of that date): days since the last observation,
# orbit direction, season (day of year as sine and cosine), and, with `[ts] target_date_exog = true`,
# the rain and MODIS values of that date. Plus the mean of the history, the last change, and the last
# value on the same track.

# %%
print("History-step features:", ", ".join(T.step_names))
print("Target-date features :", ", ".join(T.target_names))
ds = T.dataset()
print(f"Dataset ({T.strategy}, lookback {ds['L']}): {ds['m_tr'].sum()} training, {ds['m_va'].sum()} validation, "
      f"{ds['m_te'].sum()} test samples; {ds['tab'].shape[1]} columns for the tabular models.")

# %% [markdown]
# ## 4. Whole area or blocks

# %%
T.strategy_table

# %%
S.save_table(T.obs, "ts_observations")
S.save_table(T.strategy_table, "ts_strategy")
print("Prepared. Next: ts_10_baselines, then the model notebooks you downloaded.")
