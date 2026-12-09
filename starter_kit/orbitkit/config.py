"""orbitkit.toml: one configuration file for the whole kit.

Every region-specific choice the research notebooks hard-coded is a setting
here, and most default to "auto": the value is derived from the data profile
when the notebook runs, and the reason is recorded in ``cfg.notes`` so the
notebooks can print it. ``python -m orbitkit init <folder>`` writes a file
with the auto values resolved and explained.

Lookup order for the file: $ORBITKIT_CONFIG, then orbitkit.toml in the
current folder or any parent (notebooks run from notebooks/).
"""

from __future__ import annotations

import copy
import os
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib

FILE_NAME = "orbitkit.toml"

DEFAULTS: dict = {
    "data": {
        "folder": "",
        "series": "auto",
        "land_distance": "auto",
        "water_occurrence": "auto",
    },
    "run": {
        "mode": "quick",
        "seed": 42,
        "device": "auto",
        "output": "results",
        "cache": "cache",
        "dpi": 150,
    },
    "grid": {"step": "auto", "target_pixels_full": 200_000, "target_pixels_quick": 40_000},
    "label": {
        "source": "auto",
        "method": "fixed",
        "threshold_db": -15.0,
        "calibrate_tracks": True,
        "modis_flood_classes": [1, 2, 3],
        "modis_min_fraction": 0.5,
        "max_s1_offset_days": 0,
    },
    "filter": {
        "min_coverage": "auto",
        "coverage_full": 0.99,
        "coverage_partial": 0.85,
        "drop_tracks": "auto",
        "dedup_same_day": True,
        "qc_core_water": True,
        "max_intersection_loss": 0.02,
        "suspicious_scenes": "warn",
        "suspicious_water_share": 0.8,
    },
    "landmask": {"buffer_m": 0.0, "fallback": "edge_dark", "edge_dark_freq": 0.8, "edge_min_share": 0.01},
    "case": {"name": "AOI centre", "lon": "auto", "lat": "auto", "radius_km": 5.0, "min_land": 0.3},
    "status": {"watch_km2": "auto", "warning_km2": "auto", "watch_quantile": 0.75, "warning_quantile": 0.90},
    "ts": {
        "train_frac": 0.70, "val_frac": 0.15, "lookbacks": "auto", "strategy": "auto",
        "block_px": "auto", "target_date_exog": True, "reference_track": "auto",
    },
    "px": {
        "train_frac": 0.80, "val_frac": 0.10, "patch": "auto", "seq_len": 4, "nbr_size": 11,
        "perm_thresh": 0.75, "samples_per_scene": "auto", "val_samples": "auto",
    },
}

COMMENTS: dict = {
    "data.folder": "Folder with your DataLab downloads (ZIPs or extracted). Relative paths are relative to this file.",
    "data.series": 'Which series to use, e.g. "HYBRID/PROCESSED". "auto" = the one with most label-ready observations.',
    "data.land_distance": 'Path to land_distance.tif, "auto" (search the data folder) or "none".',
    "data.water_occurrence": 'Path to water_occurrence.tif, "auto" or "none".',
    "run.mode": '"quick" (CPU, small samples, few epochs; minutes) or "full" (as in the research notebooks; hours).',
    "run.device": '"auto", "cpu", "cuda" or "mps".',
    "run.output": "Folder for tables, figures, predictions and models.",
    "grid.step": 'Aggregation factor of the analysis grid. "auto" picks it from the grid size and mode.',
    "label.source": '"s1_vv", "s1_vh", "modis_flood" or "auto" (Sentinel-1 VV when it has at least 2 or the most label-ready observations, else the source with the most).',
    "label.method": '"fixed" (threshold_db), "otsu" (fitted on the training period only).',
    "label.threshold_db": "Water if backscatter is below this. -15 dB is a common starting value, not a standard.",
    "label.calibrate_tracks": "Time series: fit one threshold per Sentinel-1 track on near-simultaneous pairs.",
    "label.modis_flood_classes": "MODIS FLOOD classes counted as water (1 permanent, 2 recurrent, 3 flood).",
    "label.max_s1_offset_days": "FULL_COVERAGE: accept Sentinel-1 borrowed from up to this many days away as a label.",
    "filter.min_coverage": 'Minimum share of land with valid data for a date to be used. "auto" = 30% of the best.',
    "filter.drop_tracks": 'List of track ids to drop, or "auto" (tracks that never cover the area well).',
    "filter.suspicious_scenes": ('Scenes whose observed pixels are almost all water (often cloud or shadow '
                                 'read as flood): "warn" (flag and keep), "drop" (leave out) or "off".'),
    "filter.suspicious_water_share": "Water share of a scene's valid pixels from which it counts as suspicious.",
    "landmask.buffer_m": "Land = land_distance > buffer_m (negative widens land into estuaries).",
    "landmask.fallback": 'Without land_distance.tif: "edge_dark", "modis_permanent" or "none" (inland areas).',
    "case.lon": 'Case-study point. "auto" = AOI centre; if mostly sea, the most dynamic window is used.',
    "status.watch_km2": 'Flooded area for the "watch" status. "auto" = quantile of the training period.',
    "ts.lookbacks": 'Observation windows to try, e.g. [4, 6, 10]. "auto" scales them to the series length.',
    "ts.strategy": '"aoi" (one series), "block" (one series per block) or "auto" (compared on validation).',
    "px.patch": 'Patch side for CNN/Transformer training. "auto" = 64, or less on small grids.',
}


class Config(dict):
    """Nested dict with dotted access: cfg.get("label.threshold_db")."""

    path: Path | None = None
    notes: list[str]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.notes = []
        self.path = None

    def get(self, key, default=None):  # type: ignore[override]
        cur = self
        for part in key.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, key: str, value) -> None:
        parts = key.split(".")
        cur = self
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = value

    def is_auto(self, key: str) -> bool:
        return self.get(key) == "auto"

    def resolve_auto(self, key: str, value, why: str) -> None:
        if self.is_auto(key):
            self.set(key, value)
            self.notes.append(f"{key} = {value!r}: {why}")

    @property
    def base_dir(self) -> Path:
        return self.path.parent if self.path else Path.cwd()

    def data_folder(self) -> Path:
        f = Path(str(self.get("data.folder") or "."))
        return f if f.is_absolute() else (self.base_dir / f).resolve()

    def out_dir(self, *parts: str) -> Path:
        d = Path(str(self.get("run.output")))
        d = d if d.is_absolute() else self.base_dir / d
        d = d.joinpath(*parts)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def cache_dir(self) -> Path:
        d = Path(str(self.get("run.cache")))
        d = d if d.is_absolute() else self.base_dir / d
        d.mkdir(parents=True, exist_ok=True)
        return d


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def find_config(start: Path | None = None) -> Path | None:
    env = os.environ.get("ORBITKIT_CONFIG")
    if env:
        return Path(env)
    cur = (start or Path.cwd()).resolve()
    for d in [cur, *cur.parents]:
        if (d / FILE_NAME).exists():
            return d / FILE_NAME
    return None


def load(path: str | Path | None = None, **overrides) -> Config:
    """Load orbitkit.toml (or defaults when none exists) plus dotted overrides."""
    p = Path(path) if path else find_config()
    data = {}
    if p is not None and p.exists():
        with open(p, "rb") as f:
            data = tomllib.load(f)
    cfg = Config(_merge(DEFAULTS, data))
    cfg.path = p.resolve() if p is not None and p.exists() else None
    for k, v in overrides.items():
        cfg.set(k.replace("__", "."), v)
    return cfg


# --------------------------------------------------------------------------- writing

def _toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    s = str(v).replace("\\", "/").replace('"', '\\"')
    return f'"{s}"'


def dumps(cfg: dict, explain: dict[str, str] | None = None) -> str:
    """TOML text with a comment above each documented key."""
    explain = explain or {}
    lines = ["# Orbit-U Starter Kit configuration. Written by `python -m orbitkit init`.",
             "# Values marked 'detected' were derived from your data; change any of them freely.",
             ""]
    for section, values in cfg.items():
        if not isinstance(values, dict):
            continue
        lines.append(f"[{section}]")
        for k, v in values.items():
            key = f"{section}.{k}"
            if key in COMMENTS:
                lines.append(f"# {COMMENTS[key]}")
            if key in explain:
                lines.append(f"# detected: {explain[key]}")
            lines.append(f"{k} = {_toml_value(v)}")
        lines.append("")
    return "\n".join(lines)
