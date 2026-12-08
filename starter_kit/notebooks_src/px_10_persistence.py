# Orbit-U Starter Kit: pixel map, notebook 10

# %% [markdown]
# # PX 10 · Persistence baseline
#
# "Tomorrow looks like today": every pixel keeps its state from the previous scene (where the previous
# scene had no data, the historical water frequency is used). It has no parameters and its threshold
# is fixed at 0.5. Any model has to beat it on **dynamic** pixels to be useful: on permanent water it is
# nearly perfect by construction.
# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

from orbitkit import nb, px
from orbitkit.px import baselines as B
from orbitkit.runtime import preset

S = nb.session("pixelmap")
P = px.get(S)

# %%
rec = px.save_result(S, P, "Persistence", "baseline", B.persistence(P), {"parameters": 0, "train_s": 0.0},
                     fixed_threshold=0.5, fit_scenes=int(preset(S.cfg, "px")["fit_train_scenes"]))
