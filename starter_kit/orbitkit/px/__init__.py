"""Pixel-map task: predict the water map of the next observation.

Every model notebook calls ``save_result`` with a function that returns the
probability map of a target scene. It scores the model on the shared
validation pool (and picks the decision threshold there, maximising F1), on
a few training scenes (for the fit diagnosis), and stores the probability maps
of the test scenes. The evaluation notebook compares whatever is stored.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import numpy as np

from ..metrics import average_precision, best_f1_threshold, f1_at
from .data import PXData, auto_patch, get, nan_uniform  # noqa: F401

TASK_DIR = "pixelmap"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def out_dir(S, *parts) -> Path:
    return S.cfg.out_dir(TASK_DIR, *parts)


def save_result(S, P: PXData, name: str, kind: str, prob_fn, info: dict | None = None,
                fixed_threshold: float | None = None, fit_scenes: int = 2, history=None) -> dict:
    p_val = P.val_probs(prob_fn)
    if fixed_threshold is None:
        thr, f1v = best_f1_threshold(P.y_val, p_val)
    else:
        thr, f1v = float(fixed_threshold), f1_at(P.y_val, p_val, fixed_threshold)
    p_tr, y_tr = P.pool(prob_fn, P.fit_scenes(fit_scenes))
    maps, secs = {}, []
    for k in P.test_k:
        t0 = time.perf_counter()
        maps[f"k{k}"] = prob_fn(k).astype(np.float16)
        secs.append(time.perf_counter() - t0)
    d = out_dir(S, "predictions")
    np.savez_compressed(d / f"{slug(name)}.npz", **maps)
    rec = {"name": name, "kind": kind, "threshold": thr, "val_PR_AUC": average_precision(P.y_val, p_val),
           "val_F1": f1v, "train_PR_AUC": average_precision(y_tr, p_tr), "train_F1": f1_at(y_tr, p_tr, thr),
           "infer_s_per_scene": float(np.mean(secs)), "test_scenes": [int(k) for k in P.test_k], **(info or {})}
    (d / f"{slug(name)}.json").write_text(json.dumps(rec, indent=2, default=_num), "utf-8")
    if history is not None:
        history.assign(model=name).to_csv(out_dir(S, "curves") / f"{slug(name)}.csv", index=False)
    print(f"Saved {name}: validation PR-AUC {rec['val_PR_AUC']:.4f}, F1 {f1v:.4f} at threshold {thr:.3f}; "
          f"training-scene PR-AUC {rec['train_PR_AUC']:.4f}")
    return rec


def _num(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def load_results(S, P: PXData | None = None) -> dict:
    """{name: {"info": dict, "maps": {k: probability map}}}; results made for
    other test scenes (an older run) are skipped with a note."""
    import pandas as pd
    d = out_dir(S, "predictions")
    res = {}
    for p in sorted(d.glob("*.json")):
        info = json.loads(p.read_text("utf-8"))
        z = p.with_suffix(".npz")
        if not z.exists():
            continue
        if P is not None and info.get("test_scenes") != [int(k) for k in P.test_k]:
            print(f"Skipping {info['name']}: it was run on other test scenes (re-run its notebook).")
            continue
        with np.load(z) as f:
            maps = {int(k[1:]): f[k].astype(np.float32) for k in f.files}
        cur = out_dir(S, "curves") / f"{p.stem}.csv"
        res[info["name"]] = {"info": info, "maps": maps, "curves": pd.read_csv(cur) if cur.exists() else None}
    order = {"baseline": 0, "conventional": 1, "deep learning": 2}
    return dict(sorted(res.items(), key=lambda kv: (order.get(kv[1]["info"].get("kind"), 3), kv[0])))


def save_model(S, name: str, model) -> Path:
    from ..export import save_model as _save
    return _save(model, out_dir(S, "models") / slug(name))


def export(S, P: PXData, R: dict, choose_on: str = "val") -> Path:
    """Copy the model with the highest validation PR-AUC (never chosen on test)
    with its threshold, a GeoTIFF of its probability for the last test scene and
    a meta.json describing the inputs."""
    import shutil
    from ..export import write_meta
    from .evaluate import metrics_tables, quality_warnings, test_pool
    if choose_on != "val":
        print("Note: choosing on anything but validation leaks the test scenes into the choice.")
    key = "val_PR_AUC" if choose_on == "val" else "train_PR_AUC"
    best = max(R, key=lambda n: np.nan_to_num(R[n]["info"].get(key, np.nan), nan=-1))
    info = R[best]["info"]
    dest = out_dir(S, "export")
    for old in dest.iterdir():
        if old.is_file():
            old.unlink()
        else:
            shutil.rmtree(old)
    files = sorted(out_dir(S, "models").glob(f"{slug(best)}*"))
    for f in files:
        shutil.copy2(f, dest / f.name)
    k = P.test_k[-1]
    tif = _write_geotiff(dest / f"probability_{P.dates[k]:%Y%m%d}.tif", R[best]["maps"][k], P)
    main, sub = metrics_tables(P, R, test_pool(P, R))
    extra = {
        "question": "probability that each pixel is water at the next observation",
        "chosen_on": choose_on,
        "threshold": info["threshold"],
        "model_files": [f.name for f in files],
        "model_info": info,
        "features": P.features,
        "sequence_channels": P.channels,
        "seq_len": P.seq_len,
        "patch": P.patch,
        "normalisation": {f: list(v) for f, v in P.norm.items()},
        "permanent_water_km2": float(P.px_area[P.permanent].sum()),
        "split": {"train": len(P.train_k), "val": len(P.val_k), "test": len(P.test_k),
                  "val_start": str(P.dates[P.val_k[0]].date()), "test_start": str(P.dates[P.test_k[0]].date())},
        "example_map": tif.name if tif else None,
        "quality_warnings": quality_warnings(main, sub),
    }
    metrics = {"validation": {"PR_AUC": info.get("val_PR_AUC"), "F1": info.get("val_F1")},
               "test": main.loc[best].drop(["kind"], errors="ignore").to_dict(),
               "all_models_test": main.reset_index().to_dict(orient="records")}
    p = write_meta(dest, TASK_DIR, best, metrics, S=S, extra=extra)
    print(f"Best model on validation: {best} (threshold {info['threshold']:.3f}). Exported to {dest}")
    for w in extra["quality_warnings"]:
        print(w)
    for f in sorted(dest.iterdir()):
        print("  ", f.name)
    return p


def _write_geotiff(path: Path, prob: np.ndarray, P: PXData) -> Path | None:
    try:
        import rasterio
        from rasterio.crs import CRS
    except ImportError:
        print("rasterio is not installed: no GeoTIFF written.")
        return None
    arr = np.where(P.land, prob, np.nan).astype(np.float32)
    with rasterio.open(path, "w", driver="GTiff", height=P.H, width=P.W, count=1, dtype="float32",
                       crs=CRS.from_user_input(P.grid.crs), transform=P.grid.transform, nodata=np.nan,
                       compress="deflate") as dst:
        dst.write(arr, 1)
        dst.set_band_description(1, "water probability")
    return path
