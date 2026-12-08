# Orbit-U Starter Kit: pixel map, notebook 02 (source; built into notebooks/px_02_prepare.ipynb)

# %% [markdown]
# # PX 02 · Prepare the pixel maps
#
# **The question.** Which pixels will be water at the next observation? The answer is a probability
# map. Scene `k` is predicted from what was known before it (previous water maps and backscatter) and
# the data of scene `k` that does not come from its own Sentinel-1 image (rain, MODIS).
#
# This notebook shows what every pixel-map model will see:
#
# 1. **Split.** Target scenes in time order: train, validation, test. Nothing is shuffled.
# 2. **Permanent water.** Pixels water on at least `perm_thresh` of the training scenes. They are easy
#    to predict, so the main score (PR-AUC on *dynamic* pixels) leaves them out.
# 3. **Features** for the Random Forest (one row per pixel) and **channels** for the deep models
#    (`seq_len` frames of maps).
# 4. **Validation pool.** A fixed sample of validation pixels; every model picks its decision threshold
#    there, so no model ever looks at the test scenes before evaluation.
# %%
import sys
from pathlib import Path

for _p in [Path.cwd(), *Path.cwd().parents]:
    if (_p / "orbitkit").is_dir():
        sys.path.insert(0, str(_p))
        break
else:
    raise RuntimeError("Run this notebook from inside the starter kit folder (the one that contains orbitkit/).")

import numpy as np
import pandas as pd

from orbitkit import nb, plotting as pl, px

S = nb.session("pixelmap")
P = px.get(S)

# %% [markdown]
# ## 1. Split

# %%
split = pd.DataFrame({"scene": [P.dates[k].date() for k in range(1, P.N)],
                      "split": [P.split[k] for k in range(1, P.N)],
                      "days since previous": P.gap[1:].round(1)})
S.save_table(split, "px_split")
split.groupby("split", sort=False).agg(scenes=("scene", "size"), first=("scene", "min"), last=("scene", "max"))

# %% [markdown]
# ## 2. Permanent water and land

# %%
import matplotlib.pyplot as plt

fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
freq = P.hist[P.train_k[-1]].astype(np.float32)
pl.show_map(axes[0], np.where(P.land, freq, np.nan), P.grid, "Water frequency (training scenes)", "Blues", 0, 1,
            colorbar="share of scenes", fig=fig)
pl.show_map(axes[1], np.where(P.land, P.permanent.astype(float), np.nan), P.grid, "Permanent water", pl.water_cmap(), 0, 1)
plt.tight_layout()
pl.save(fig, "px_permanent")
plt.show()

# %% [markdown]
# ## 3. Inputs

# %%
X, y, _ = P.table(P.train_k[-1], 5000)
print(f"Random Forest: {len(P.features)} features per pixel")
pd.DataFrame(X, columns=P.features).describe().T.round(3)

# %%
x = P.seq(P.train_k[-1]).astype(np.float32)
print(f"Deep models: {P.seq_len} frames x {len(P.channels)} channels x {P.H} x {P.W} pixels; patches of {P.patch} px")
fig, axes = plt.subplots(1, len(P.channels), figsize=(2.2 * len(P.channels), 2.4))
for ax, c, a in zip(np.atleast_1d(axes), P.channels, x[-2]):
    ax.imshow(a, cmap="viridis")
    ax.set_title(c, fontsize=8)
    ax.set_xticks([])
    ax.set_yticks([])
plt.suptitle("Channels of the frame before a training target", fontsize=9)
plt.tight_layout()
plt.show()

# %% [markdown]
# ## 4. Class balance

# %%
rows = []
for name, ks in (("train", P.train_k), ("val", P.val_k), ("test", P.test_k)):
    w = [P.target(k)[0][P.target(k)[1]].mean() for k in ks]
    d = [P.target(k)[0][P.target(k)[1] & ~P.permanent].mean() for k in ks]
    rows.append({"split": name, "scenes": len(ks), "water share": np.mean(w), "water share, dynamic pixels": np.nanmean(d)})
pd.DataFrame(rows).round(4)

# %%
print("Prepared. Next: px_10_persistence, then the model notebooks you downloaded.")
