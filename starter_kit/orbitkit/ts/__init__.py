"""Time-series task: forecast the flooded area (km2) at the next observation.

Every model notebook saves its validation and test predictions with
``save_result``; the evaluation notebook compares whatever is there with
``load_results``. Models that were not run are simply absent.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .data import TSData, build, choose_strategy, feature_group, get, summary  # noqa: F401

TASK_DIR = "timeseries"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def out_dir(S, *parts) -> Path:
    return S.cfg.out_dir(TASK_DIR, *parts)


def save_result(S, T: TSData, name: str, kind: str, val: pd.Series, test: pd.Series, info: dict | None = None,
                importance: pd.DataFrame | None = None, curves: pd.DataFrame | None = None,
                seeds: pd.DataFrame | None = None) -> Path:
    """``val`` / ``test``: predicted total km2 indexed by target position."""
    rows = [T.frame(s.index.values, s.values).assign(model=name) for s in (val, test)]
    pred = pd.concat(rows, ignore_index=True)
    d = out_dir(S, "predictions")
    p = d / f"{slug(name)}.csv"
    pred.to_csv(p, index=False)
    meta = {"name": name, "kind": kind, **(info or {})}
    (d / f"{slug(name)}.json").write_text(json.dumps(meta, indent=2, default=_num), "utf-8")
    if importance is not None:
        importance.assign(model=name).to_csv(out_dir(S, "importance") / f"{slug(name)}.csv", index=False)
    if curves is not None:
        curves.assign(model=name).to_csv(out_dir(S, "curves") / f"{slug(name)}.csv", index=False)
    if seeds is not None:
        seeds.assign(model=name).to_csv(out_dir(S, "seeds") / f"{slug(name)}.csv", index=False)
    v = np.mean(np.abs(val.values - T.y_total[val.index]))
    t = np.mean(np.abs(test.values - T.y_total[test.index]))
    print(f"Saved {name}: MAE validation {v:,.3f} km2, test {t:,.3f} km2 -> {p.name}")
    return p


def _num(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def load_results(S) -> dict:
    """{model name: {"pred": DataFrame, "info": dict, "importance": DataFrame|None, ...}}"""
    d = out_dir(S, "predictions")
    res = {}
    for p in sorted(d.glob("*.csv")):
        info_p = p.with_suffix(".json")
        info = json.loads(info_p.read_text("utf-8")) if info_p.exists() else {"name": p.stem, "kind": "?"}
        pred = pd.read_csv(p, parse_dates=["date"])
        r = {"pred": pred, "info": info}
        for sub in ("importance", "curves", "seeds"):
            q = out_dir(S, sub) / p.name
            r[sub] = pd.read_csv(q) if q.exists() else None
        res[info["name"]] = r
    order = {"baseline": 0, "conventional": 1, "deep learning": 2}
    return dict(sorted(res.items(), key=lambda kv: (order.get(kv[1]["info"].get("kind"), 3), kv[0])))


def save_model(S, name: str, model, seed: int | None = None) -> Path:
    from ..export import save_model as _save
    stem = slug(name) + (f"_seed{seed}" if seed is not None else "")
    return _save(model, out_dir(S, "models") / stem)


def export(S, T: TSData, results: dict, choose_on: str = "val") -> Path:
    """Copy the model with the lowest MAE on ``choose_on`` (validation by
    default; never choose on test) with its predictions and a meta.json."""
    import shutil
    from ..export import write_meta
    from .evaluate import metrics_table, quality_warnings, status_table
    vt = metrics_table(results, choose_on).sort_values("MAE").reset_index(drop=True)
    tt = metrics_table(results, "test").set_index("model")
    best = str(vt.loc[0, "model"])
    info = results[best]["info"]
    dest = out_dir(S, "export")
    for old in dest.iterdir():
        if old.is_file():
            old.unlink()
        else:
            shutil.rmtree(old)
    files = sorted(out_dir(S, "models").glob(f"{slug(best)}*"))
    for f in files:
        shutil.copy2(f, dest / f.name)
    results[best]["pred"].to_csv(dest / "predictions.csv", index=False)
    _, thr = status_table(T, results, S.cfg)
    extra = {
        "question": "flooded area (km2) inside the measurement region at the next observation",
        "chosen_on": choose_on,
        "model_files": [f.name for f in files],
        "model_info": info,
        "measurement_region_km2": T.region_area,
        "measurement_region": T.region_note,
        "strategy": T.strategy,
        "track_thresholds_db": T.thresholds,
        "status_thresholds": thr,
        "split": {"train": len(T.idx_train), "val": len(T.idx_val), "test": len(T.idx_test),
                  "val_start": str(T.obs.at[int(T.idx_val[0]), "date"].date()),
                  "test_start": str(T.obs.at[int(T.idx_test[0]), "date"].date())},
        "notes": T.notes,
        "quality_warnings": quality_warnings(tt.reset_index(), results, T.y_total[T.idx_train]),
    }
    L = info.get("L")
    if info.get("kind") != "baseline" and L:
        ds = T.dataset(T.strategy, int(L))
        extra["inputs"] = {"lookback": int(L), "step_features": ds["step_names"], "target_features": ds["xe_names"],
                           "normalisation": {k: np.asarray(v).tolist() for k, v in ds["norm"].items()},
                           "target_fraction_mean": ds["y_mu"], "target_fraction_std": ds["y_sd"]}
    metrics = {"validation": vt.set_index("model").loc[best].drop(["kind"], errors="ignore").to_dict(),
               "test": tt.loc[best].drop(["kind"], errors="ignore").to_dict(),
               "all_models_test": tt.reset_index().to_dict(orient="records")}
    p = write_meta(dest, "timeseries", best, metrics, S=S, extra=extra)
    print(f"Best model on {'validation' if choose_on == 'val' else choose_on}: {best}. Exported to {dest}")
    for w in extra["quality_warnings"]:
        print(w)
    for f in sorted(dest.iterdir()):
        print("  ", f.name)
    return p
