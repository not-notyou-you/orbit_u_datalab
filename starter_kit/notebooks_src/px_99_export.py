# Orbit-U Starter Kit: pixel map, notebook 99

# %% [markdown]
# # PX 99 · Export
#
# Copies the model with the highest **validation** PR-AUC to `results/pixelmap/export/` with its
# decision threshold, a GeoTIFF of its water probability for the last test scene (open it in QGIS) and
# a `meta.json` that records how it was made: data series and dates, features and channels with their
# normalisation, split, metrics and software versions. Absolute paths on your computer are not written.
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

S = nb.session("pixelmap")
P = px.get(S, verbose=False)
R = px.load_results(S, P)
if not R:
    raise nb.KitStop("No results yet.", ["No pixel-map notebook has saved predictions for these test scenes."],
                     ["Run px_10_persistence and at least one model notebook first."])

# %%
meta = px.export(S, P, R)
print(meta.read_text("utf-8")[:1500])
