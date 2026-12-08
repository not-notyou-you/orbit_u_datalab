"""Export: the chosen model, its predictions and a meta.json that records how
they were made (kit version, data series, grid, label, split, settings,
metrics), so a result can be traced and reproduced."""

from __future__ import annotations

import json
import platform
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__


def _jsonable(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, float):
        return None if not np.isfinite(o) else o
    if isinstance(o, np.ndarray):
        return [_jsonable(x) for x in o.tolist()]
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if isinstance(o, Path):
        return o.as_posix()
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_jsonable(x) for x in o]
    if isinstance(o, pd.DataFrame):
        return _jsonable(o.to_dict(orient="records"))
    return o


def environment() -> dict:
    env = {"python": platform.python_version(), "platform": platform.platform(), "orbitkit": __version__}
    for mod in ("numpy", "pandas", "sklearn", "torch", "rasterio", "h5py"):
        try:
            env[mod] = __import__(mod).__version__
        except Exception:
            pass
    return env


def _public_path(v) -> str:
    """Keep relative paths; reduce absolute ones to their last part."""
    p = Path(str(v))
    return p.as_posix() if not p.is_absolute() else p.name


def _public_settings(cfg) -> dict:
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in cfg.items()}
    out.get("data", {}).pop("folder", None)
    for sec, key in (("data", "land_distance"), ("data", "water_occurrence"), ("run", "output"), ("run", "cache")):
        v = out.get(sec, {}).get(key)
        if isinstance(v, str) and v not in ("auto", "none", ""):
            out[sec][key] = _public_path(v)
    return out


def session_summary(S) -> dict:
    """What the data and the automatic choices were, without private paths:
    the data folder is recorded by name only."""
    s = S.series
    used = S.table[S.table["use"]]
    return {
        "data": {
            "folder_name": Path(S.cfg.data_folder()).name,
            "series": s.id,
            "strategy": s.strategy,
            "level": s.level,
            "layers": s.layers,
            "first_date": str(used["date"].min().date()) if len(used) else None,
            "last_date": str(used["date"].max().date()) if len(used) else None,
            "n_observations_used": int(len(used)),
            "tracks_used": sorted(set(used["track"]) - {"unknown"}) if "track" in used else [],
        },
        "grid": S.grid.to_dict(),
        "label": {"source": S.label.source, "definition": S.label.describe(),
                  "by_track": getattr(S.label, "by_track", None)},
        "land_mask": {"method": S.land.method, "note": S.land.note},
        "settings": _public_settings(S.cfg),
        "auto_decisions": list(S.cfg.notes) + list(S.notes),
    }


def write_meta(out_dir: str | Path, task: str, best_model: str, metrics: pd.DataFrame | dict | None = None,
               S=None, extra: dict | None = None, name: str = "meta.json") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    meta = {
        "kit": "Orbit-U Starter Kit",
        "kit_version": __version__,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "task": task,
        "best_model": best_model,
        "metrics": metrics if metrics is not None else {},
        "environment": environment(),
    }
    if S is not None:
        meta.update(session_summary(S))
    if extra:
        meta.update(extra)
    p = out / name
    p.write_text(json.dumps(_jsonable(meta), indent=2, ensure_ascii=False), "utf-8")
    return p


def save_model(model, path: str | Path) -> Path:
    """sklearn-like models with joblib (.joblib); PyTorch modules as a
    state_dict (.pt) plus, when tracing works, a TorchScript file (.ts)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import torch
        if isinstance(model, torch.nn.Module):
            p = path.with_suffix(".pt")
            torch.save(model.state_dict(), p)
            try:  # TorchScript lets a model run without the kit's class definitions
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    torch.jit.script(model.eval()).save(str(path.with_suffix(".ts")))
            except Exception:
                pass
            return p
    except ImportError:
        pass
    import joblib
    p = path.with_suffix(".joblib")
    joblib.dump(model, p)
    return p
