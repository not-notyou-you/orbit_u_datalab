# Orbit-U Starter Kit: time series, notebook 99

# %% [markdown]
# # TS 99 · Export
#
# Copies the model with the lowest **validation** MAE to `results/timeseries/export/`, with its
# predictions and a `meta.json` that records how it was made: data series and dates, measurement
# region, track thresholds, features and their normalisation, lookback, split, status thresholds,
# metrics and software versions. Absolute paths on your computer are not written to it.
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

S = nb.session("timeseries")
T = ts.get(S)
R = ts.load_results(S)
if not R:
    raise nb.KitStop("No results yet.", ["No time-series notebook has saved predictions."],
                     ["Run ts_10_baselines and at least one model notebook first."])

# %%
meta = ts.export(S, T, R)
print(meta.read_text("utf-8")[:1500])
