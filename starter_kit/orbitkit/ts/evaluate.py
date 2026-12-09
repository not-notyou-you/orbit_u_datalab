"""Evaluation of the time-series models that were run.

All models are compared on the same thing: the total flooded area (km2) at
each validation or test date.

- MAE, RMSE, MAPE, sMAPE, R2, bias, and skill against persistence
  (1 - MAE_model / MAE_persistence; above 0 means better than "no change").
- 95% confidence intervals from a moving-block bootstrap over test dates
  (errors of a time series are correlated, so whole blocks are resampled).
- Diebold-Mariano tests (Harvey-Leybourne-Newbold small-sample correction):
  is the difference in squared error between two models larger than chance?
- Permutation importance by feature group: how much the test MAE grows when
  one group (a variable with all its lags) is shuffled.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import plotting as P
from ..metrics import regression
from ..stats import block_bootstrap, diebold_mariano, loss_diff_diagnostics, paired_bootstrap_diff
from .data import TSData, feature_group


def _display(obj):
    try:
        from IPython.display import display
        display(obj)
    except ImportError:
        print(obj)


def _plt():
    import matplotlib.pyplot as plt
    return plt


# =========================================================================== importance

def permutation_importance(T: TSData, ds: dict, predict, mask, n_repeats: int = 10, seed: int = 42) -> pd.DataFrame:
    """Increase of the total-area MAE when a feature group is shuffled across
    the rows of ``mask``. ``predict(xs, xe)`` returns water fractions."""
    xs, xe = ds["xs"][mask].copy(), ds["xe"][mask].copy()
    base = T.mae_total(predict(xs, xe), ds, mask)
    groups: dict[str, tuple[list, list]] = {}
    for j, n in enumerate(ds["step_names"]):
        groups.setdefault(feature_group(n), ([], []))[0].append(j)
    for j, n in enumerate(ds["xe_names"]):
        groups.setdefault(feature_group(n), ([], []))[1].append(j)
    rng = np.random.default_rng(seed)
    rows = []
    for g, (cs, ce) in groups.items():
        inc = []
        for _ in range(n_repeats):
            perm = rng.permutation(len(xs))
            a, b = xs.copy(), xe.copy()
            if cs:
                a[:, :, cs] = xs[perm][:, :, cs]
            if ce:
                b[:, ce] = xe[perm][:, ce]
            inc.append(T.mae_total(predict(a, b), ds, mask) - base)
        rows.append({"group": g, "mae_increase_km2": float(np.mean(inc)), "sd": float(np.std(inc)),
                     "features": len(cs) * ds["L"] + len(ce)})
    return pd.DataFrame(rows).sort_values("mae_increase_km2", ascending=False).reset_index(drop=True)


# =========================================================================== tables

def aligned(results: dict, split: str = "test") -> pd.DataFrame:
    """One row per target date of ``split``, one column per model, plus y_true."""
    frames = []
    for name, r in results.items():
        p = r["pred"]
        p = p[p["split"] == split].set_index("pos")
        frames.append(p["y_pred"].rename(name))
        base = p[["date", "track", "y_true"]]
    out = pd.concat([base] + frames, axis=1).sort_index()
    return out.dropna(subset=list(results))


def metrics_table(results: dict, split: str = "test") -> pd.DataFrame:
    a = aligned(results, split)
    if "Persistence" in a:
        yp = a["Persistence"].values
    else:
        yp = None
    rows = []
    for name, r in results.items():
        m = regression(a["y_true"], a[name], yp)
        info = r["info"]
        rows.append({"model": name, "kind": info.get("kind", ""), **m, "L": info.get("L"),
                     "train_s": info.get("train_s", 0.0), "parameters": info.get("parameters", 0)})
    t = pd.DataFrame(rows)
    return t


def seed_table(results: dict, T: TSData) -> pd.DataFrame | None:
    """Mean +- SD of the test MAE over seeds, for models trained with several seeds."""
    rows = []
    for name, r in results.items():
        s = r.get("seeds")
        if s is None or s["seed"].nunique() < 2:
            continue
        s = s[s["split"] == "test"]
        maes = s.groupby("seed").apply(lambda g: np.mean(np.abs(g["y_pred"].values - T.y_total[g["pos"].values])),
                                       include_groups=False)
        rows.append({"model": name, "seeds": len(maes), "test MAE mean": maes.mean(), "test MAE sd": maes.std(),
                     "best seed": maes.min(), "worst seed": maes.max()})
    return pd.DataFrame(rows) if rows else None


def bootstrap(results: dict, B: int = 2000, seed: int = 42) -> pd.DataFrame:
    a = aligned(results, "test")
    y = a["y_true"].values
    rows = []
    for name in results:
        e = a[name].values - y
        lo, hi = block_bootstrap(e, lambda x: np.mean(np.abs(x)), B=B, seed=seed)
        rlo, rhi = block_bootstrap(e, lambda x: np.sqrt(np.mean(x ** 2)), B=B, seed=seed)
        rows.append({"model": name, "MAE": np.mean(np.abs(e)), "MAE 95% low": lo, "MAE 95% high": hi,
                     "RMSE": np.sqrt(np.mean(e ** 2)), "RMSE 95% low": rlo, "RMSE 95% high": rhi})
    return pd.DataFrame(rows)


def dm_tests(results: dict, B: int = 2000, seed: int = 42) -> pd.DataFrame:
    """Every pair of models: DM with squared and absolute loss, and the block
    bootstrap interval of the MAE difference. Negative DM = first model better."""
    a = aligned(results, "test")
    y = a["y_true"].values
    names = list(results)
    lag = 0 if len(y) < 30 else 2
    rows = []
    for i, m1 in enumerate(names):
        for m2 in names[i + 1:]:
            e1, e2 = a[m1].values - y, a[m2].values - y
            s2, p2 = diebold_mariano(e1, e2, power=2, lag=0)
            s1, p1 = diebold_mariano(e1, e2, power=1, lag=0)
            sh, ph = diebold_mariano(e1, e2, power=2, lag=lag)
            lo, hi, pa = paired_bootstrap_diff(y, a[m1].values, a[m2].values, B=B, seed=seed)
            diag = loss_diff_diagnostics(e1, e2)
            rows.append({"model A": m1, "model B": m2, "DM (squared)": s2, "p (squared)": p2, "DM (absolute)": s1,
                         "p (absolute)": p1, f"p (squared, HAC lag {lag})": ph,
                         "MAE A - B": np.mean(np.abs(e1)) - np.mean(np.abs(e2)), "diff 95% low": lo,
                         "diff 95% high": hi, "P(A better)": pa, "Cohen dz": diag["cohen_dz"],
                         "verdict": ("A better" if (p2 < 0.05 and s2 < 0) else "B better" if (p2 < 0.05 and s2 > 0)
                                     else "no significant difference")})
    return pd.DataFrame(rows)


def status_table(T: TSData, results: dict, cfg) -> tuple[pd.DataFrame, dict]:
    """Areas turned into three statuses (normal / watch / warning) with
    thresholds from the training period, and how often each model gets the
    status of the test dates right."""
    train = T.y_total[T.idx_train]
    w = cfg.get("status.watch_km2")
    k = cfg.get("status.warning_km2")
    watch = float(np.quantile(train, float(cfg.get("status.watch_quantile")))) if w == "auto" else float(w)
    warn = float(np.quantile(train, float(cfg.get("status.warning_quantile")))) if k == "auto" else float(k)
    thr = {"watch_km2": watch, "warning_km2": warn}

    def cls(v):
        return np.select([v >= warn, v >= watch], [2, 1], 0)
    a = aligned(results, "test")
    truth = cls(a["y_true"].values)
    rows = []
    for name in results:
        pred = cls(a[name].values)
        hi = truth >= 1
        rows.append({"model": name, "status accuracy": float(np.mean(pred == truth)),
                     "recall watch+warning": float(np.mean(pred[hi] >= 1)) if hi.any() else np.nan,
                     "false alarms": int(np.sum((pred >= 1) & ~hi))})
    return pd.DataFrame(rows), thr


# =========================================================================== figures

def plot_split(T: TSData, label: str = "Flooded area (km2)"):
    plt = _plt()
    fig, ax = plt.subplots(figsize=(15, 4.2))
    ax.plot(T.obs["date"], T.y_total, color="#c9c7c0", lw=0.8, zorder=0)
    for sp, c in P.SPLIT_COLORS.items():
        s = T.obs[T.obs["split"] == sp]
        ax.plot(s["date"], s["y_total"], "o", ms=4, color=c, label=f"{sp} ({len(s)} dates)")
    for ix in (T.idx_val[0], T.idx_test[0]):
        ax.axvline(T.obs.at[int(ix), "date"], color=P.DARK, ls="--", lw=1)
    ax.set_title("Chronological split (targets) and history")
    ax.set_ylabel(label)
    ax.legend(ncol=4, loc="upper left")
    plt.tight_layout()
    P.save(fig, "ts_split")
    plt.show()


def plot_metrics(table: pd.DataFrame):
    plt = _plt()
    cols = [c for c in ("MAE", "RMSE", "R2", "Skill_MAE") if c in table]
    fig, axes = plt.subplots(1, len(cols), figsize=(4.6 * len(cols), 0.45 * len(table) + 2.2))
    colors = {"baseline": P.GREY, "conventional": "#1baf7a", "deep learning": P.PRIMARY}
    for ax, c in zip(np.atleast_1d(axes), cols):
        ax.barh(table["model"], table[c], color=[colors.get(k, P.PRIMARY) for k in table["kind"]])
        ax.set_title(c.replace("_", " "))
        ax.invert_yaxis()
        if c in ("R2", "Skill_MAE"):
            ax.axvline(0, color=P.DARK, lw=0.8)
    plt.tight_layout()
    P.save(fig, "ts_metrics")
    plt.show()


def plot_predictions(T: TSData, results: dict, split: str = "test", models: list[str] | None = None):
    plt = _plt()
    a = aligned(results, split)
    models = models or list(results)
    fig, axes = plt.subplots(1, 2, figsize=(17, 5), gridspec_kw={"width_ratios": [2.3, 1]})
    axes[0].plot(a["date"], a["y_true"], "o-", color=P.DARK, lw=2, ms=4, label="observed")
    cc = P.color_cycle(models)
    for m in models:
        axes[0].plot(a["date"], a[m], lw=1.3, color=cc[m], label=m, alpha=0.9)
        axes[1].scatter(a["y_true"], a[m], s=16, color=cc[m], label=m, alpha=0.8)
    lo, hi = float(a[["y_true"] + models].min().min()), float(a[["y_true"] + models].max().max())
    axes[1].plot([lo, hi], [lo, hi], "--", color=P.GREY)
    axes[0].set_title(f"Observed and predicted flooded area ({split})")
    axes[0].set_ylabel("km2")
    axes[0].legend(fontsize=8, ncol=2)
    axes[1].set_title("Predicted vs observed")
    axes[1].set_xlabel("observed km2")
    axes[1].set_ylabel("predicted km2")
    plt.tight_layout()
    P.save(fig, f"ts_predictions_{split}")
    plt.show()


def residuals(T: TSData, results: dict, wet_months=None):
    """Residual distribution, over time, per track, and wet vs dry months."""
    plt = _plt()
    a = aligned(results, "test")
    models = list(results)
    res = {m: a[m] - a["y_true"] for m in models}
    fig, axes = plt.subplots(1, 3, figsize=(18, 4.6))
    cc = P.color_cycle(models)
    for m in models:
        axes[0].hist(res[m], bins=15, alpha=0.45, color=cc[m], label=m)
        axes[1].plot(a["date"], res[m], "o-", ms=3, lw=0.8, color=cc[m], label=m)
    axes[0].set_title("Residuals (predicted - observed)")
    axes[1].axhline(0, color=P.DARK, lw=0.8)
    axes[1].set_title("Residuals over time")
    axes[0].legend(fontsize=7)
    tr = a["track"].astype(str)
    order = sorted(tr.unique())
    best = min(models, key=lambda m: np.mean(np.abs(res[m])))
    axes[2].boxplot([res[best][tr == t] for t in order])
    axes[2].set_xticks(range(1, len(order) + 1), order, rotation=15)
    axes[2].axhline(0, color=P.DARK, lw=0.8)
    axes[2].set_title(f"Residuals per track: {best}")
    plt.tight_layout()
    P.save(fig, "ts_residuals")
    plt.show()
    rows = []
    month = pd.to_datetime(a["date"]).dt.month
    for m in models:
        r = {"model": m, "bias": res[m].mean(), "MAE": res[m].abs().mean()}
        for t in order:
            r[f"bias {t}"] = res[m][tr == t].mean()
        if wet_months:
            wet = month.isin(wet_months)
            r["MAE wet months"] = res[m][wet].abs().mean() if wet.any() else np.nan
            r["MAE dry months"] = res[m][~wet].abs().mean() if (~wet).any() else np.nan
        rows.append(r)
    return pd.DataFrame(rows)


def plot_importance(results: dict):
    plt = _plt()
    imp = {n: r["importance"] for n, r in results.items() if r.get("importance") is not None}
    if not imp:
        print("[skipped] permutation importance: no model saved it.")
        return None
    fig, axes = plt.subplots(1, len(imp), figsize=(5 * len(imp), 3.8), squeeze=False)
    for ax, (n, t) in zip(axes[0], imp.items()):
        t = t.sort_values("mae_increase_km2")
        ax.barh(t["group"], t["mae_increase_km2"], xerr=t["sd"], color=P.PRIMARY)
        ax.axvline(0, color=P.DARK, lw=0.8)
        ax.set_title(n)
        ax.set_xlabel("MAE increase when shuffled (km2)")
    plt.tight_layout()
    P.save(fig, "ts_importance")
    plt.show()
    return pd.concat([t.assign(model=n) for n, t in imp.items()], ignore_index=True)


def plot_curves(results: dict):
    plt = _plt()
    cur = {n: r["curves"] for n, r in results.items() if r.get("curves") is not None}
    if not cur:
        return
    fig, axes = plt.subplots(1, len(cur), figsize=(6.5 * len(cur), 4), squeeze=False)
    for ax, (n, c) in zip(axes[0], cur.items()):
        for s, g in c.groupby("seed"):
            ax.plot(g["epoch"], g["train_mae_km2"], color=P.GREY, lw=0.8)
            ax.plot(g["epoch"], g["val_mae_km2"], color=P.PRIMARY, lw=1.2)
        ax.set_title(f"{n}: training (grey) and validation (blue) MAE")
        ax.set_xlabel("epoch")
        ax.set_ylabel("km2")
    plt.tight_layout()
    P.save(fig, "ts_learning_curves")
    plt.show()


# =========================================================================== conclusions

def quality_warnings(table: pd.DataFrame, results: dict | None = None, train_y=None,
                     split: str = "test") -> list[str]:
    """Warnings for test scores that mean a model is not useful.

    R2 < 0: the model's errors are larger than those of predicting the mean of
    the test dates. Skill <= 0: it is no better than persistence (repeating the
    last observation). Baselines are checked for R2 only (persistence has skill 0
    by definition). A trained model whose MAE is not below the monthly
    climatology has learnt nothing beyond the season.

    With ``results`` the predictions are checked too: a trained model whose
    predictions barely move (SD < 5% of the observed SD) is flagged as constant.
    With ``train_y`` (observed km2 on the training dates) a test period much
    wetter than the training period is reported, since that, not a broken model,
    is then the usual reason why every model predicts too little.
    """
    out = []
    if table is None or not len(table):
        return out
    trained = table[table["kind"] != "baseline"] if "kind" in table else table.iloc[0:0]
    r2 = table.set_index("model")["R2"].astype(float) if "R2" in table else pd.Series(dtype=float)
    neg = [f"{m} ({v:.2f})" for m, v in r2.items() if np.isfinite(v) and v < 0]
    if len(neg) and len(neg) == int(np.isfinite(r2).sum()):
        out.append("WARNING: every model has R2 < 0 on the test dates, so every model is worse than simply "
                   "predicting the mean flooded area of those dates: " + ", ".join(neg) + ".")
    elif neg:
        out.append("WARNING: R2 < 0 (worse than predicting the mean of the test dates): " + ", ".join(neg) + ".")
    if "Skill_MAE" in table:
        mod = table[table["kind"] != "baseline"]
        sk = mod.set_index("model")["Skill_MAE"].astype(float)
        bad = [f"{m} ({v:.2f})" for m, v in sk.items() if np.isfinite(v) and v <= 0]
        if len(bad) and len(bad) == int(np.isfinite(sk).sum()):
            out.append("WARNING: no trained model has skill above 0 against persistence (skill <= 0 means no better "
                       "than repeating the last observation): " + ", ".join(bad) + ".")
        elif bad:
            out.append("WARNING: skill vs persistence <= 0 (no better than repeating the last observation): "
                       + ", ".join(bad) + ".")
    clim = table.loc[table["model"] == "Monthly climatology", "MAE"] if "MAE" in table else pd.Series(dtype=float)
    if len(clim) and len(trained) and np.isfinite(float(clim.iloc[0])):
        c = float(clim.iloc[0])
        worse = [f"{m} ({v:.2f})" for m, v in zip(trained["model"], trained["MAE"].astype(float))
                 if np.isfinite(v) and v >= c]
        if len(worse) == len(trained):
            out.append(f"WARNING: no trained model beats the monthly climatology (MAE {c:.2f} km2): "
                       + ", ".join(worse) + ". The models add nothing to the seasonal average.")
    if results is not None and len(trained):
        try:
            a = aligned(results, split)
        except Exception:
            a = None
        if a is not None and len(a) > 2:
            sd_true = float(np.std(a["y_true"]))
            flat = [m for m in trained["model"] if m in a and sd_true > 0 and float(np.std(a[m])) < 0.05 * sd_true]
            if flat:
                out.append("WARNING: predictions are almost constant (they barely change from date to date): "
                           + ", ".join(flat) + ". The model has not learnt a link between the inputs and the "
                           "flooded area.")
            if train_y is not None and len(train_y):
                ty = np.asarray(train_y, float)
                ty = ty[np.isfinite(ty)]
                mu_tr, sd_tr, mu_te = float(np.mean(ty)), float(np.std(ty)), float(np.mean(a["y_true"]))
                if len(ty) and mu_te > mu_tr + 2 * sd_tr and mu_te > 2 * mu_tr:
                    out.append(f"WARNING: the {split} dates are much wetter than the training dates (mean flooded "
                               f"area {mu_te:.2f} km2 against {mu_tr:.2f} km2 in training). The models only saw the "
                               "dry level, so they predict too little; this is a data limit, not a broken model.")
    if out:
        out.append("Do not use these forecasts for decisions. A longer date range (more training dates, ideally a "
                   "full year with both seasons) is the usual remedy; on a short series this result is expected, "
                   "not a bug.")
    return out


def print_warnings(lines: list[str]) -> None:
    if not lines:
        print("No warnings: at least one model beats the mean (R2 > 0), persistence (skill > 0) and the monthly "
              "climatology on test.")
    for line in lines:
        print(line)


def conclusions(table: pd.DataFrame, dm: pd.DataFrame, val_table: pd.DataFrame, results: dict | None = None,
                train_y=None) -> list[str]:
    """Plain statements generated from the numbers, including when a baseline wins."""
    out = list(quality_warnings(table, results, train_y))
    best_val = val_table.sort_values("MAE").iloc[0]["model"]
    best_test = table.sort_values("MAE").iloc[0]
    out.append(f"Lowest validation MAE: {best_val} (this is the model to choose; the test set is only for reporting).")
    out.append(f"Lowest test MAE: {best_test['model']} ({best_test['MAE']:,.3f} km2, R2 {best_test['R2']:.3f}).")
    if "Skill_MAE" in table:
        beat = table[(table["kind"] != "baseline") & (table["Skill_MAE"] > 0)]["model"].tolist()
        lost = table[(table["kind"] != "baseline") & (table["Skill_MAE"] <= 0)]["model"].tolist()
        if beat and any(w.startswith("WARNING") for w in out):
            out.append("Skill above persistence on test for " + ", ".join(beat) + ", but read this with the "
                       "warnings above: beating persistence does not make a model useful when it is worse than "
                       "the mean of the test dates (R2 < 0) or than the monthly climatology.")
        elif beat:
            out.append("Better than persistence on test: " + ", ".join(beat) + ".")
        if lost:
            out.append("Not better than persistence on test: " + ", ".join(lost)
                       + ". On a short or very persistent series this is common, not a bug.")
    if dm is not None and len(dm) and "Persistence" in set(dm["model A"]) | set(dm["model B"]):
        vs = dm[(dm["model A"] == "Persistence") | (dm["model B"] == "Persistence")]
        sig = vs[vs["verdict"] != "no significant difference"]
        if len(sig) == 0:
            out.append("No model differs significantly from persistence (Diebold-Mariano, 5%). With few test dates "
                       "the tests have little power; read the bootstrap intervals too.")
        else:
            for _, r in sig.iterrows():
                other = r["model B"] if r["model A"] == "Persistence" else r["model A"]
                better = (r["verdict"] == "A better") == (r["model A"] == other)
                out.append(f"{other} is significantly {'better' if better else 'worse'} than persistence "
                           f"(DM p = {r['p (squared)']:.3g}).")
    return out
