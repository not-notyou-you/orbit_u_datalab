"""Evaluation of the pixel-map models that were run.

Thresholds come from validation, never from test. Metrics on the test scenes,
on three subsets of pixels:

- all valid land pixels;
- dynamic pixels: everything except permanent water (water on >= perm_thresh
  of the training scenes). Permanent water is easy to "predict", so the
  primary metric is the PR-AUC on dynamic pixels;
- new flood: pixels that were dry in the previous scene and are water now.
  Recall on these says whether a model can see a flood coming.

PR-AUC (average precision) is used instead of accuracy because water is a
small minority of pixels. Confidence intervals come from a spatial block
bootstrap (neighbouring pixels are correlated), with the same blocks for all
models so that differences can be tested (paired). Flooded area is checked
per scene and per grid cell.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import plotting as P_
from ..metrics import average_precision, classification, regression
from ..stats import fit_verdict, percentile_ci, spatial_block_bootstrap, spatial_blocks
from .data import PXData

CLS = ["PR_AUC", "F1", "Recall", "Precision", "Specificity", "Accuracy"]
PRIMARY = "PR_AUC_dynamic"


def _plt():
    import matplotlib.pyplot as plt
    return plt


def _display(o):
    try:
        from IPython.display import display
        display(o)
    except ImportError:
        print(o)


# =========================================================================== pools

def test_pool(P: PXData, R: dict, block: int | None = None) -> dict:
    """All valid pixels of the test scenes, with each model's probability."""
    block = block or max(4, min(P.H, P.W) // 8)
    bid = spatial_blocks((P.H, P.W), block)
    ys, dyn, new, dry, blocks, scene = [], [], [], [], [], []
    probs = {n: [] for n in R}
    for k in P.test_k:
        y, v = P.target(k)
        prev = P.water[k - 1].astype(np.float32)
        ys.append(y[v])
        dyn.append(~P.permanent[v])
        new.append((y[v] == 1) & (prev[v] == 0))
        dry.append(prev[v] == 0)
        blocks.append(bid[v] + k * (bid.max() + 1))
        scene.append(np.full(int(v.sum()), k))
        for n, r in R.items():
            probs[n].append(r["maps"][k][v])
    out = {"y": np.concatenate(ys), "dyn": np.concatenate(dyn), "new": np.concatenate(new),
           "dry_before": np.concatenate(dry),
           "block": np.concatenate(blocks), "scene": np.concatenate(scene), "block_px": block}
    out["p"] = {n: np.concatenate(v).astype(np.float32) for n, v in probs.items()}
    return out


# =========================================================================== tables

def metrics_tables(P: PXData, R: dict, pool: dict):
    thr = {n: r["info"]["threshold"] for n, r in R.items()}
    main = pd.DataFrame({n: classification(pool["y"], pool["p"][n], thr[n]) for n in R}).T
    rows = []
    subsets = {"all pixels": np.ones(len(pool["y"]), bool), "dynamic (not permanent water)": pool["dyn"],
               "new flood (dry before)": None}
    for sname, m in subsets.items():
        for n in R:
            if m is None:
                # new flood: among pixels that were dry in the previous scene, which turn to water?
                prev_dry = pool["dyn"] & pool["dry_before"]
                ap = average_precision(pool["new"][prev_dry].astype(int), pool["p"][n][prev_dry])
                rec = float(np.mean(pool["p"][n][pool["new"]] >= thr[n])) if pool["new"].any() else np.nan
                rows.append({"subset": sname, "model": n, "pixels": int(pool["new"].sum()),
                             "prevalence": float(pool["new"][prev_dry].mean()) if prev_dry.any() else np.nan,
                             "PR_AUC": ap, "Recall": rec})
                continue
            c = classification(pool["y"][m], pool["p"][n][m], thr[n], full=False)
            rows.append({"subset": sname, "model": n, "pixels": int(m.sum()), "prevalence": float(pool["y"][m].mean()),
                         **c})
    sub = pd.DataFrame(rows)
    main["PR_AUC_dynamic"] = sub[sub["subset"].str.startswith("dynamic")].set_index("model")["PR_AUC"]
    main["F1_dynamic"] = sub[sub["subset"].str.startswith("dynamic")].set_index("model")["F1"]
    main["PR_AUC_new"] = sub[sub["subset"].str.startswith("new")].set_index("model")["PR_AUC"]
    main["Recall_new"] = sub[sub["subset"].str.startswith("new")].set_index("model")["Recall"]
    main.insert(0, "kind", [R[n]["info"]["kind"] for n in main.index])
    main["threshold"] = pd.Series(thr)
    main["val_PR_AUC"] = [R[n]["info"].get("val_PR_AUC", np.nan) for n in main.index]
    main["parameters"] = [R[n]["info"].get("parameters", 0) for n in main.index]
    main["train_s"] = [R[n]["info"].get("train_s", 0.0) for n in main.index]
    main["infer_s_per_scene"] = [R[n]["info"].get("infer_s_per_scene", np.nan) for n in main.index]
    main.index.name = "model"
    return main, sub


def per_scene(P: PXData, R: dict) -> pd.DataFrame:
    rows = []
    for k in P.test_k:
        y, v = P.target(k)
        for n, r in R.items():
            rows.append({"scene": P.dates[k].date(), "model": n,
                         **classification(y[v], r["maps"][k][v], r["info"]["threshold"], full=False)})
    return pd.DataFrame(rows)


def fit_table(R: dict, main: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for n, r in R.items():
        i = r["info"]
        row = {"model": n, "train PR-AUC": i.get("train_PR_AUC"), "val PR-AUC": i.get("val_PR_AUC"),
               "test PR-AUC": main.loc[n, "PR_AUC"], "train F1": i.get("train_F1"), "val F1": i.get("val_F1"),
               "test F1": main.loc[n, "F1"]}
        row["diagnosis"] = fit_verdict(row["train PR-AUC"], row["val PR-AUC"], row["test PR-AUC"],
                                       is_baseline=i["kind"] == "baseline")
        rows.append(row)
    return pd.DataFrame(rows)


def area_tables(P: PXData, R: dict, cell: int | None = None):
    """Flooded area predicted (pixels above threshold) vs observed: per scene and per grid cell."""
    cell = cell or max(4, int(round(1.0 / max(P.grid.pixel_km(), 1e-6))))
    nh, nw = P.H // cell, P.W // cell
    if nh < 2 or nw < 2:
        cell = max(2, min(P.H, P.W) // 4)
        nh, nw = P.H // cell, P.W // cell

    def bsum(a):
        return a[:nh * cell, :nw * cell].reshape(nh, cell, nw, cell).sum(axis=(1, 3))
    A = P.px_area
    scene = {"observed": []}
    cells = {"observed": []}
    for n in R:
        scene[n], cells[n] = [], []
    for k in P.test_k:
        y, v = P.target(k)
        truth = ((y == 1) & v) * A
        keep = bsum(v.astype(np.float32)).ravel() > 0
        scene["observed"].append(truth.sum())
        cells["observed"].append(bsum(truth).ravel()[keep])
        for n, r in R.items():
            pred = ((r["maps"][k] >= r["info"]["threshold"]) & v) * A
            scene[n].append(pred.sum())
            cells[n].append(bsum(pred).ravel()[keep])
    scene = {n: np.asarray(v) for n, v in scene.items()}
    cells = {n: np.concatenate(v) for n, v in cells.items()}
    rows = []
    for scale, d in (("scene", scene), (f"cell ({cell} px)", cells)):
        for n in R:
            m = regression(d["observed"], d[n])
            rows.append({"scale": scale, "model": n, "MAE_km2": m["MAE"], "RMSE_km2": m["RMSE"], "R2": m["R2"],
                         "Bias_km2": m["Bias"], "n": len(d[n])})
    per = pd.DataFrame({"scene": [P.dates[k].date() for k in P.test_k],
                        **{f"{n} km2": v for n, v in scene.items()}})
    return pd.DataFrame(rows), per, cells


def bootstrap(pool: dict, R: dict, B: int = 300, seed: int = 42, level: float = 0.95, max_px: int = 200_000):
    """Spatial block bootstrap with the same draws for every model. Large
    pools are thinned at random first (the blocks stay the same) so that a
    full-size region still takes seconds, not hours."""
    thr = {n: r["info"]["threshold"] for n, r in R.items()}
    if len(pool["y"]) > max_px:
        keep = np.sort(np.random.default_rng(seed).choice(len(pool["y"]), max_px, replace=False))
        pool = {**{k: (v[keep] if isinstance(v, np.ndarray) else v) for k, v in pool.items()},
                "p": {n: v[keep] for n, v in pool["p"].items()}}
    dyn = pool["dyn"]

    def ap(y, p, idx):
        return average_precision(y, p)

    def ap_dyn(y, p, idx):
        d = dyn[idx]
        return average_precision(y[d], p[d])
    fns = {"PR_AUC": ap, PRIMARY: ap_dyn}
    boot = spatial_block_bootstrap(pool["y"], pool["p"], pool["block"], fns, B=B, seed=seed)
    f1 = {}
    for n in R:
        f1[n] = spatial_block_bootstrap(pool["y"], {n: pool["p"][n]}, pool["block"],
                                        {"F1": lambda y, p, idx, t=thr[n]: classification(y, p, t, full=False)["F1"]},
                                        B=B, seed=seed)[n]["F1"]
    rows = []
    for n in R:
        for mname, vals in (("PR_AUC", boot[n]["PR_AUC"]), (PRIMARY, boot[n][PRIMARY]), ("F1", f1[n])):
            lo, hi = percentile_ci(vals, level)
            rows.append({"model": n, "metric": mname, "low": lo, "high": hi})
    return pd.DataFrame(rows), boot


def decide(main: pd.DataFrame, boot: dict, level: float = 0.95) -> tuple[str, pd.DataFrame, list[str]]:
    """Decision rule fixed before looking at the test numbers:
    1. the candidate (not a baseline) with the highest dynamic PR-AUC is the top;
    2. candidates whose paired bootstrap difference to the top includes 0 are
       equivalent; among equivalent ones the one with the fewest parameters is
       recommended (simpler, cheaper);
    3. the recommendation is compared with persistence the same way."""
    cands = [n for n in main.index if main.loc[n, "kind"] != "baseline"]
    notes = []
    if not cands:
        return "Persistence", pd.DataFrame(), ["Only baselines were run."]
    metric = PRIMARY
    if not main[PRIMARY].notna().any():
        metric = "PR_AUC"
        notes.append("The test scenes have no water outside permanent water, so dynamic PR-AUC is undefined; "
                     "the decision uses PR-AUC on all pixels instead.")
    top = max(cands, key=lambda n: np.nan_to_num(main.loc[n, metric], nan=-1))
    rows = []
    equiv = [top]
    for n in main.index:
        if n == top:
            continue
        d = boot[top][metric] - boot[n][metric]
        lo, hi = percentile_ci(d, level)
        same = lo <= 0 <= hi
        rows.append({"top": top, "other": n, "difference": float(np.nanmean(d)), "low": lo, "high": hi,
                     "verdict": "equivalent" if same else ("top better" if lo > 0 else "other better")})
        if same and n in cands:
            equiv.append(n)
    rec = min(equiv, key=lambda n: (main.loc[n, "parameters"], -np.nan_to_num(main.loc[n, metric], nan=-1)))
    notes.append(f"Highest {metric.replace('_', ' ')}: {top} ({main.loc[top, metric]:.4f}).")
    if rec != top:
        notes.append(f"{rec} is statistically equivalent and simpler, so it is recommended.")
    if "Persistence" in main.index:
        d = boot[rec][metric] - boot["Persistence"][metric]
        lo, hi = percentile_ci(d, level)
        notes.append(f"{rec} vs persistence: {metric.replace('_', ' ')} difference {np.nanmean(d):+.4f} "
                     f"[{lo:+.4f}, {hi:+.4f}]" + (" (better)." if lo > 0 else " (not significantly better)."))
    return rec, pd.DataFrame(rows), notes


# =========================================================================== figures

def plot_metrics(main: pd.DataFrame, ci: pd.DataFrame | None = None):
    plt = _plt()
    cols = ["PR_AUC", PRIMARY, "F1", "Recall_new"]
    fig, axes = plt.subplots(1, len(cols), figsize=(4.6 * len(cols), 0.5 * len(main) + 2.2))
    colors = {"baseline": P_.GREY, "conventional": "#1baf7a", "deep learning": P_.PRIMARY}
    for ax, c in zip(axes, cols):
        x = main[c].astype(float)
        err = None
        if ci is not None and c in set(ci["metric"]):
            s = ci[ci["metric"] == c].set_index("model").reindex(main.index)
            err = np.vstack([(x - s["low"]).clip(lower=0), (s["high"] - x).clip(lower=0)])
        ax.barh(main.index, x, xerr=err, color=[colors.get(k, P_.PRIMARY) for k in main["kind"]])
        ax.set_xlim(0, 1)
        ax.set_title(c.replace("_", " "))
        ax.invert_yaxis()
    plt.tight_layout()
    P_.save(fig, "px_metrics")
    plt.show()


def plot_pr_curves(pool: dict, R: dict):
    plt = _plt()
    from sklearn.metrics import precision_recall_curve
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))
    cc = P_.color_cycle(list(R))
    for ax, (title, m) in zip(axes, (("all pixels", np.ones(len(pool["y"]), bool)),
                                     ("dynamic pixels", pool["dyn"]))):
        y = pool["y"][m]
        if not 0 < y.sum() < len(y):
            ax.set_title(f"{title}: one class only")
            continue
        for n in R:
            pr, rc, _ = precision_recall_curve(y, pool["p"][n][m])
            ax.plot(rc, pr, color=cc[n], label=f"{n} (AP {average_precision(y, pool['p'][n][m]):.3f})")
        ax.axhline(y.mean(), color=P_.GREY, ls=":", label=f"water share {y.mean():.3f}")
        ax.set_xlabel("recall")
        ax.set_ylabel("precision")
        ax.set_title(f"Precision-recall, {title}")
        ax.legend(fontsize=8)
    plt.tight_layout()
    P_.save(fig, "px_pr_curves")
    plt.show()


def plot_fit(fit: pd.DataFrame):
    plt = _plt()
    fig, ax = plt.subplots(figsize=(max(7, 1.8 * len(fit)), 4.2))
    x = np.arange(len(fit))
    for j, (col, c) in enumerate(zip(["train PR-AUC", "val PR-AUC", "test PR-AUC"], P_.PALETTE)):
        ax.bar(x + (j - 1) * 0.27, fit[col].astype(float), 0.27, color=c, label=col.split()[0])
    ax.set_xticks(x, [f"{m}\n{d}" for m, d in zip(fit["model"], fit["diagnosis"])], fontsize=8)
    ax.set_ylim(0, 1.05)
    ax.set_title("Fit diagnosis: PR-AUC on training, validation and test scenes")
    ax.legend()
    plt.tight_layout()
    P_.save(fig, "px_fit")
    plt.show()


def plot_maps(P: PXData, R: dict, ks=None, max_scenes: int = 3):
    plt = _plt()
    ks = list(ks or P.test_k)[:max_scenes]
    cols = 2 + len(R)
    fig, axes = plt.subplots(len(ks), cols, figsize=(3.3 * cols, 3.2 * len(ks)), squeeze=False)
    for row, k in zip(axes, ks):
        y, v = P.target(k)
        prev = P.water[k - 1].astype(np.float32)
        prev[~P.land] = np.nan
        truth = np.where(v, y, np.nan)
        row[0].imshow(prev, cmap=P_.water_cmap(), vmin=0, vmax=1)
        row[0].set_title(f"previous {P.dates[k - 1]:%d %b %Y}", fontsize=8)
        row[1].imshow(truth, cmap=P_.water_cmap(), vmin=0, vmax=1)
        row[1].set_title(f"observed {P.dates[k]:%d %b %Y}", fontsize=8)
        for ax, (n, r) in zip(row[2:], R.items()):
            ax.imshow(np.where(P.land, r["maps"][k], np.nan), cmap="Blues", vmin=0, vmax=1)
            ax.set_title(f"{n} (probability)", fontsize=8)
        for ax in row:
            ax.set_xticks([])
            ax.set_yticks([])
    plt.tight_layout()
    P_.save(fig, "px_maps")
    plt.show()


def plot_errors(P: PXData, R: dict, name: str, max_scenes: int = 3):
    """TP / FP / FN / TN map of one model on the test scenes."""
    plt = _plt()
    import matplotlib.colors as mcolors
    import matplotlib.patches as mpatches
    thr = R[name]["info"]["threshold"]
    ks = P.test_k[:max_scenes]
    fig, axes = plt.subplots(1, len(ks), figsize=(5 * len(ks), 4.6), squeeze=False)
    colors = ["#e7e5df", "#2a78d6", "#eb6834", "#e34948"]   # TN, TP, FP, FN
    for ax, k in zip(axes[0], ks):
        y, v = P.target(k)
        p = R[name]["maps"][k] >= thr
        cat = np.full(y.shape, np.nan)
        cat[v & ~p & (y == 0)] = 0
        cat[v & p & (y == 1)] = 1
        cat[v & p & (y == 0)] = 2
        cat[v & ~p & (y == 1)] = 3
        ax.imshow(cat, cmap=mcolors.ListedColormap(colors), vmin=-0.5, vmax=3.5, extent=P.grid.extent())
        P_.map_axes(ax, f"{name}: {P.dates[k]:%d %b %Y}", P.grid.geographic)
    axes[0][0].legend(handles=[mpatches.Patch(facecolor=c, edgecolor=P_.GREY, label=l) for c, l in
                               zip(colors, ["correct dry", "correct water", "false alarm", "missed water"])],
                      loc="lower left", fontsize=8)
    plt.tight_layout()
    P_.save(fig, "px_errors")
    plt.show()


def plot_area(cells: dict, R: dict):
    plt = _plt()
    fig, axes = plt.subplots(1, len(R), figsize=(4 * len(R), 3.8), squeeze=False)
    obs = cells["observed"]
    for ax, n in zip(axes[0], R):
        ax.scatter(obs, cells[n], s=6, alpha=0.5, color=P_.PRIMARY)
        hi = float(max(obs.max(initial=0), cells[n].max(initial=0)))
        ax.plot([0, hi], [0, hi], "--", color=P_.GREY)
        ax.set_title(n, fontsize=9)
        ax.set_xlabel("observed km2 per cell")
    axes[0][0].set_ylabel("predicted km2 per cell")
    plt.tight_layout()
    P_.save(fig, "px_area_cells")
    plt.show()


def plot_curves(R: dict):
    plt = _plt()
    cur = {n: r["curves"] for n, r in R.items() if r.get("curves") is not None}
    if not cur:
        return
    fig, axes = plt.subplots(1, 3, figsize=(17, 4))
    cc = P_.color_cycle(list(cur))
    for n, h in cur.items():
        hv = h.dropna(subset=["val_PR_AUC"])
        axes[0].plot(h["epoch"], h["train_loss"], "o-", ms=3, color=cc[n], label=n)
        axes[1].plot(hv["epoch"], hv["val_PR_AUC"], "o-", color=cc[n], label=n)
        axes[2].plot(h["epoch"], h["lr"], color=cc[n], label=n)
    for ax, t in zip(axes, ("training loss (weighted BCE + Dice)", "validation PR-AUC", "learning rate")):
        ax.set_title(t)
        ax.set_xlabel("epoch")
        ax.legend(fontsize=8)
    plt.tight_layout()
    P_.save(fig, "px_learning_curves")
    plt.show()


# =========================================================================== text

def quality_warnings(main: pd.DataFrame, sub: pd.DataFrame | None = None) -> list[str]:
    """Warnings for test scores that mean a model is not useful.

    A random guess has a PR-AUC equal to the water share (prevalence) and a
    ROC-AUC of 0.5, so a model at or below these ranks pixels no better than
    chance; below them it ranks dry land above water.
    """
    out = []
    if main is None or not len(main) or sub is None or not len(sub):
        return out
    seen = set()
    for sname, col, label in (("all pixels", "PR_AUC", "PR-AUC"),
                              ("dynamic (not permanent water)", PRIMARY, "dynamic PR-AUC")):
        rows = sub[sub["subset"] == sname]
        if not len(rows) or col not in main:
            continue
        prev = float(rows["prevalence"].iloc[0])
        if not np.isfinite(prev):
            continue
        bad = [f"{n} ({float(main.loc[n, col]):.3f})" for n in main.index
               if np.isfinite(float(main.loc[n, col])) and float(main.loc[n, col]) <= prev]
        if bad and (round(prev, 3), tuple(bad)) not in seen:   # no permanent water: dynamic = all pixels
            seen.add((round(prev, 3), tuple(bad)))
            out.append(f"WARNING: {label} <= the water share of {prev:.3f} ({sname}), i.e. no better than a random "
                       "guess: " + ", ".join(bad) + ".")
    if "ROC_AUC" in main:
        bad = [f"{n} ({float(main.loc[n, 'ROC_AUC']):.3f})" for n in main.index
               if np.isfinite(float(main.loc[n, "ROC_AUC"])) and float(main.loc[n, "ROC_AUC"]) <= 0.5]
        if bad:
            out.append("WARNING: ROC-AUC <= 0.5, i.e. the probabilities rank water no better than chance (below 0.5: "
                       "worse, dry land is ranked above water): " + ", ".join(bad) + ".")
    if out:
        out.append("Do not use these maps for decisions. More training scenes (a longer date range) or another "
                   "label source usually help; with few scenes this result is expected, not a bug.")
    return out


def print_warnings(lines: list[str]) -> None:
    if not lines:
        print("No warnings: every model ranks water better than a random guess (PR-AUC above the water share).")
    for line in lines:
        print(line)


def conclusions(main: pd.DataFrame, fit: pd.DataFrame, area: pd.DataFrame, rec: str, notes: list[str],
                n_test: int | None = None, sub: pd.DataFrame | None = None) -> list[str]:
    """Plain statements generated from the numbers, including when a baseline wins."""
    out = list(quality_warnings(main, sub)) + list(notes)
    if n_test is not None and n_test < 3:
        out.insert(0, f"Only {n_test} test scene(s): every number below describes {'that scene' if n_test == 1 else 'those scenes'}, "
                      "not the models in general. Download a longer date range for a firmer comparison.")
    best_val = max(main.index, key=lambda n: np.nan_to_num(_val_ap(main, n), nan=-1))
    out.append(f"Highest validation PR-AUC: {best_val} (the export notebook picks this one; test is for reporting).")
    metric = PRIMARY if main[PRIMARY].notna().any() else "PR_AUC"
    label = "dynamic PR-AUC" if metric == PRIMARY else "PR-AUC"
    if "Persistence" in main.index:
        ref = main.loc["Persistence", metric]
        beat = [n for n in main.index if main.loc[n, "kind"] != "baseline" and main.loc[n, metric] > ref]
        lost = [n for n in main.index if main.loc[n, "kind"] != "baseline" and not main.loc[n, metric] > ref]
        if beat:
            out.append(f"Higher {label} than persistence on test: " + ", ".join(beat) + ".")
        if lost:
            out.append("Not higher than persistence on test: " + ", ".join(lost) + ". When water barely changes "
                       "between scenes, persistence is hard to beat; this is a finding, not a bug.")
    if "Recall_new" in main and main["Recall_new"].notna().any():
        b = main["Recall_new"].astype(float).idxmax()
        out.append(f"Best recall on new flood (pixels that were dry before): {b} ({main.loc[b, 'Recall_new']:.3f}).")
    else:
        out.append("No new-flood pixels in the test scenes, so new-flood recall cannot be measured.")
    for _, r in fit.iterrows():
        if r["diagnosis"] in ("overfit", "underfit"):
            out.append(f"{r['model']} looks {r['diagnosis']} (train {r['train PR-AUC']:.3f}, validation "
                       f"{r['val PR-AUC']:.3f}, test {r['test PR-AUC']:.3f}).")
    sc = area[area["scale"] == "scene"].set_index("model")
    if rec in sc.index:
        out.append(f"Flooded-area error of {rec} per test scene: MAE {sc.loc[rec, 'MAE_km2']:,.3f} km2, "
                   f"bias {sc.loc[rec, 'Bias_km2']:+,.3f} km2.")
    return out


def _val_ap(main, n):
    return main.loc[n, "val_PR_AUC"] if "val_PR_AUC" in main else np.nan
