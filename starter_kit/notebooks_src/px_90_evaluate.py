# Orbit-U Starter Kit: pixel map, notebook 90

# %% [markdown]
# # PX 90 · Evaluate and compare
#
# Compares every model with results in `results/pixelmap/predictions/` on the same test scenes.
#
# **Reading the numbers**
# - **PR-AUC** (average precision): how well the probabilities rank water above dry land, whatever the
#   threshold. With water a minority, it says more than accuracy. A random guess scores the water share.
# - **PR-AUC dynamic**: the same, leaving out permanent water. This is the **main score**.
# - **F1, recall, precision**: at the threshold chosen on validation.
# - **New flood**: pixels dry in the previous scene and water now. Recall here says whether a model sees
#   floods coming, which persistence cannot do.
# - **Confidence intervals**: from a spatial block bootstrap (neighbouring pixels are not independent),
#   with the same draws for every model so differences can be tested.
# - **Fit diagnosis**: PR-AUC on training, validation and test scenes; a large drop after training means
#   overfitting, low values everywhere mean underfitting.
#
# **Decision rule** (fixed before looking at the numbers): the model with the highest dynamic PR-AUC is
# the top; models whose bootstrap difference from it includes zero are equivalent, and among those the
# simplest (fewest parameters) is recommended.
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
from orbitkit.px import evaluate as E
from orbitkit.runtime import preset

S = nb.session("pixelmap")
P = px.get(S, verbose=False)
pr = preset(S.cfg, "px")
R = px.load_results(S, P)
if not R:
    raise nb.KitStop("No results yet.", ["No pixel-map notebook has saved predictions for these test scenes."],
                     ["Run px_10_persistence and at least one model notebook first."])
print("Models with results:", ", ".join(R))

# %% [markdown]
# ## 1. Metrics on the test scenes

# %%
pool = E.test_pool(P, R)
main, sub = E.metrics_tables(P, R, pool)
S.save_table(main, "px_metrics_test")
S.save_table(sub, "px_metrics_subsets")
main.round(4)

# %% [markdown]
# **Is any model useful?** A random guess has a PR-AUC equal to the water share (`prevalence` above) and a
# ROC-AUC of 0.5. The cell below warns when a model is at or below that.

# %%
warnings_test = E.quality_warnings(main, sub)
E.print_warnings(warnings_test)

# %%
sub.round(4)

# %%
E.per_scene(P, R).round(4)

# %% [markdown]
# ## 2. Confidence intervals and the decision

# %%
ci, boot = E.bootstrap(pool, R, B=int(pr["bootstrap"]), seed=int(S.cfg.get("run.seed")))
S.save_table(ci, "px_bootstrap")
ci.round(4)

# %%
rec, diffs, notes = E.decide(main, boot)
S.save_table(diffs, "px_differences")
diffs.round(4) if len(diffs) else print("Only one model: nothing to compare.")

# %%
E.plot_metrics(main, ci)

# %%
E.plot_pr_curves(pool, R)

# %% [markdown]
# ## 3. Fit diagnosis

# %%
fit = E.fit_table(R, main)
S.save_table(fit, "px_fit")
E.plot_fit(fit)
fit.round(4)

# %%
E.plot_curves(R)

# %% [markdown]
# ## 4. Maps

# %%
E.plot_maps(P, R)

# %%
E.plot_errors(P, R, rec)

# %% [markdown]
# ## 5. Flooded area
#
# The maps turned into flooded area (pixels above the threshold), per test scene and per grid cell
# (about 1 km). A model can rank pixels well and still be biased in total area, or the reverse.

# %%
area, per, cells = E.area_tables(P, R)
S.save_table(area, "px_area")
E.plot_area(cells, R)
area.round(3)

# %%
per.round(3)

# %% [markdown]
# ## 6. Conclusions

# %%
for line in E.conclusions(main, fit, area, rec, notes, n_test=len(P.test_k), sub=sub):
    print("-", line)
