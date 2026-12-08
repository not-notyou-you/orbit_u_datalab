# Orbit-U Starter Kit: time series, notebook 10

# %% [markdown]
# # TS 10 · Baselines
#
# A model is only useful if it beats simple rules that need no training:
#
# - **Persistence**: the next area is the last observed area. Floods change slowly compared with the
#   revisit time, so this is often hard to beat.
# - **Same-track persistence**: the last area seen on the same Sentinel-1 track (only with several
#   tracks). If it beats plain persistence, the tracks still read the area differently.
# - **Monthly climatology**: the average area of that calendar month in the training period.
#
# The *skill* of every model in the evaluation notebook is measured against persistence.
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
from orbitkit.ts import baselines

S = nb.session("timeseries")
T = ts.get(S)

# %%
for name, (val, test, info) in baselines.all_baselines(T).items():
    ts.save_result(S, T, name, "baseline", val, test, {**info, "train_s": 0.0})
