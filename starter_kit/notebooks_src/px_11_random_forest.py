# Orbit-U Starter Kit: pixel map, notebook 11

# %% [markdown]
# # PX 11 · Random Forest
#
# One row per pixel: previous water and its neighbourhood, historical frequency, previous backscatter,
# rain and its change, MODIS indices, distance to the coast, days since the previous scene. A random
# sample of pixels from every training scene is used.
#
# Hyper-parameters are searched with cross-validation folds made of whole **scenes** (pixels of one
# scene are strongly alike, so splitting them across folds would flatter the score), scored by PR-AUC.
# Classes are balanced per tree because water is usually a minority.
# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

import matplotlib.pyplot as plt

from orbitkit import nb, plotting as pl, px
from orbitkit.px import tabular as RF
from orbitkit.runtime import preset

S = nb.session("px-rf")
P = px.get(S)
pr = preset(S.cfg, "px")
seed = int(S.cfg.get("run.seed"))

# %%
res = RF.train(P, pr, seed)
res["cv"].head(10)

# %% [markdown]
# ## Feature importance (impurity)
#
# How much each feature reduces impurity across the trees. Correlated features share credit, so read
# it as a ranking, not as exact shares.

# %%
fig, ax = plt.subplots(figsize=(7, 0.35 * len(res["importance"]) + 1))
imp = res["importance"].iloc[::-1]
ax.barh(imp["feature"], imp["importance"], color=pl.PRIMARY)
ax.set_title("Random Forest feature importance")
plt.tight_layout()
pl.save(fig, "px_rf_importance")
plt.show()

# %%
px.save_model(S, "Random Forest", res["model"])
px.save_result(S, P, "Random Forest", "conventional", RF.prob_fn(P, res["model"]),
               {"params": res["params"], "parameters": res["parameters"], "train_s": res["train_s"],
                "importance": res["importance"].to_dict(orient="records")},
               fit_scenes=int(pr["fit_train_scenes"]))
