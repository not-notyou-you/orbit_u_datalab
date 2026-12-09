"""Data profile: what a download folder contains, in one JSON-able object.

The profile is the single input to every "can this run?" decision. It lists:

- series     one per (fusion strategy, processing level) found, with dates,
             layers, grid(s), Sentinel-1 tracks and label-ready observations;
- reference  land_distance.tif / water_occurrence.tif if present;
- issues     problems worth telling the user, each with a hint;
- components which kit components can run on the chosen series and why not.

Per-file facts (coverage, acquisition time) are cached in the kit's
``cache/profile/`` folder, keyed by file path, size and modification time,
so re-checking a large folder is fast. Nothing is written into the data folder
except the extraction of download ZIPs (``.orbitkit_unzipped/``).
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__
from .reader import Observation, layer_grid, observations, valid_fraction
from .scan import ScanResult, scan
from .tracks import assign_tracks


# Share of the best coverage in a series below which an observation is not
# counted as label-ready. Relative, because the AOI can be wider than one
# Sentinel-1 swath; the user can set an absolute value in orbitkit.toml.
REL_MIN_COVERAGE = 0.30

LABEL_LAYERS = {"s1_vv": "sentinel1/VV", "s1_vh": "sentinel1/VH", "modis_flood": "modis/FLOOD"}
COVERAGE_LAYERS = {
    "s1_cov": "sentinel1/VV", "vh_cov": "sentinel1/VH", "flood_cov": "modis/FLOOD",
    "ndwi_cov": "modis/NDWI", "ndvi_cov": "modis/NDVI",
}


@dataclass
class Issue:
    level: str        # info | warning | error
    code: str
    message: str
    hint: str = ""


@dataclass
class SeriesProfile:
    id: str
    strategy: str
    level: str
    fmt: str
    layouts: list[str]
    n_files: int
    first_date: str
    last_date: str
    span_days: int
    layers: list[str]
    layers_everywhere: list[str]
    label_sources: list[str]
    n_obs: dict[str, int]                 # label source -> label-ready observations
    n_obs_same_day: int
    median_gap_days: float | None
    grid: dict
    tracks: list[dict]
    s1_offsets: dict[str, int]
    sources: list[str]
    label_gap_days: dict = field(default_factory=dict)   # label source -> median gap (days) between label-ready dates


@dataclass
class DataProfile:
    kit_version: str
    root: str
    scanned_at: str
    n_files: int
    series: list[SeriesProfile]
    chosen_series: str | None
    reference: dict
    aoi: dict | None
    issues: list[Issue] = field(default_factory=list)
    components: dict = field(default_factory=dict)
    unreadable: list[str] = field(default_factory=list)

    def series_by_id(self, sid: str | None = None) -> SeriesProfile | None:
        sid = sid or self.chosen_series
        return next((s for s in self.series if s.id == sid), None)

    def to_dict(self) -> dict:
        return asdict(self)

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=2, default=str), "utf-8")
        return p


# --------------------------------------------------------------------------- per-file facts

def _sig(path: Path) -> str:
    st = path.stat()
    return f"{st.st_size}:{int(st.st_mtime)}"


def _cache_file(root: Path) -> Path:
    """Per-folder cache in the kit's own cache/ folder (never inside the data folder)."""
    import hashlib
    from .rules import KIT_ROOT
    key = hashlib.sha1(str(Path(root).resolve()).lower().encode()).hexdigest()[:16]
    base = Path(os.environ["ORBITKIT_CACHE"]) if os.environ.get("ORBITKIT_CACHE") else KIT_ROOT / "cache"
    return base / "profile" / f"{key}.json"


def _load_cache(root: Path) -> dict:
    try:
        data = json.loads(_cache_file(root).read_text("utf-8"))
        return data if data.get("kit_version") == __version__ else {}
    except (OSError, ValueError):
        return {}


def _save_cache(root: Path, cache: dict) -> None:
    cache["kit_version"] = __version__
    try:
        p = _cache_file(root)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cache), "utf-8")
    except OSError:
        pass  # read-only kit folder: profile still works, just slower next time


def observation_table(obs: list[Observation], root: Path) -> pd.DataFrame:
    """One row per observation with coverage fractions and acquisition facts."""
    cache = _load_cache(root)
    files_cache = cache.setdefault("files", {})
    rows = []
    for i, o in enumerate(obs):
        key = "|".join(f"{p}:{_sig(p)}" for p in o.files) + f"|{o.series}"
        hit = files_cache.get(key)
        if hit is None:
            hit = {name: (valid_fraction(o, layer) if o.has(layer) else None)
                   for name, layer in COVERAGE_LAYERS.items()}
            files_cache[key] = hit
        rows.append({
            "i": i, "date": pd.Timestamp(o.date), "series": o.series, "strategy": o.strategy,
            "level": o.level, "fmt": o.fmt, "layout": o.layout,
            "acq_utc": pd.Timestamp(o.acq_utc) if o.acq_utc else pd.NaT,
            "s1_offset_days": o.s1_offset_days, "satellite": o.satellite, "abs_orbit": o.abs_orbit,
            "has_rain": any(k.startswith("gpm/") for k in o.layers),
            **hit,
        })
    _save_cache(root, cache)
    df = pd.DataFrame(rows)
    if len(df):
        df["acq_utc"] = pd.to_datetime(df["acq_utc"], utc=True)
        df["s1_offset_days"] = pd.to_numeric(df["s1_offset_days"], errors="coerce")
        df["abs_orbit"] = pd.to_numeric(df["abs_orbit"], errors="coerce")
        # acquisition time only describes Sentinel-1 when S1 is actually there
        no_s1 = ~(df["s1_cov"].fillna(0) > 0)
        df.loc[no_s1, "acq_utc"] = pd.NaT
    return df


def label_ready(df: pd.DataFrame, source: str, min_cov: float | None = None,
                max_offset: int | None = 0) -> pd.Series:
    """Observations usable as a target for this label source."""
    col = {"s1_vv": "s1_cov", "s1_vh": "vh_cov", "modis_flood": "flood_cov"}[source]
    cov = df[col].fillna(0.0)
    ok = cov > 0
    if not ok.any():
        return ok
    thr = min_cov if min_cov is not None else REL_MIN_COVERAGE * float(np.nanpercentile(cov[ok], 95))
    ok &= cov >= thr
    if source.startswith("s1") and max_offset is not None:
        off = df["s1_offset_days"]
        ok &= off.isna() | (off.abs() <= max_offset)
    return ok


# --------------------------------------------------------------------------- grid

def _grid_key(shape, t, crs) -> tuple:
    return (tuple(shape) if shape else None, tuple(round(float(x), 9) for x in t) if t else None, crs)


def grid_summary(obs: list[Observation]) -> dict:
    counts: dict[tuple, int] = {}
    for o in obs:
        if o.fmt == "fusion":
            k = _grid_key(o.shape, o.transform, o.crs)
        else:
            # GOLD: MODIS/GPM COGs sit on the dataset's AOI grid; Sentinel-1 COGs
            # sit on each scene's own footprint, so they are the last resort.
            lay = next((n for n in o.layers if not n.startswith("sentinel1/")), None) or next(iter(o.layers))
            k = _grid_key(*layer_grid(o, lay))
        counts[k] = counts.get(k, 0) + 1
    if not counts:
        return {}
    (shape, t, crs), n = max(counts.items(), key=lambda kv: kv[1])
    res_x = abs(t[0]) if t else None
    res_m = None
    if t:
        if crs and "4326" in str(crs):
            lat = t[5] + t[4] * (shape[0] / 2)
            res_m = abs(t[0]) * 111_320 * np.cos(np.radians(lat))
        else:
            res_m = res_x
    return {
        "shape": list(shape) if shape else None, "transform": list(t) if t else None, "crs": crs,
        "pixel_size_m": round(float(res_m), 2) if res_m else None,
        "n_variants": len(counts), "files_on_main_grid": n, "consistent": len(counts) == 1,
    }


def _aoi(obs: list[Observation], grid: dict) -> dict | None:
    bbox = next((o.aoi_bbox for o in obs if o.aoi_bbox), None)
    if bbox is None and grid.get("transform"):
        t, (h, w) = grid["transform"], grid["shape"]
        bbox = [t[2], t[5] + t[4] * h, t[2] + t[0] * w, t[5]]
    if bbox is None:
        return None
    w, s, e, n = (float(x) for x in bbox)
    return {"bbox": [w, s, e, n], "center_lon": (w + e) / 2, "center_lat": (s + n) / 2}


# --------------------------------------------------------------------------- build

def build_series(sid: str, obs: list[Observation], df: pd.DataFrame, lon: float) -> SeriesProfile:
    sdf = df[df["series"] == sid].sort_values("date")
    sobs = [obs[i] for i in sdf["i"]]
    all_layers = sorted({k for o in sobs for k in o.layers})
    everywhere = sorted(set.intersection(*[set(o.layers) for o in sobs])) if sobs else []
    label_sources = [k for k, lay in LABEL_LAYERS.items()
                     if lay in all_layers and sdf[{"s1_vv": "s1_cov", "s1_vh": "vh_cov",
                                                   "modis_flood": "flood_cov"}[k]].fillna(0).gt(0).any()]
    n_obs = {k: int(label_ready(sdf, k).groupby(sdf["date"].dt.normalize()).any().sum()) for k in label_sources}
    label_gap_days = {}
    for k in label_sources:
        ready_dates = sdf.loc[label_ready(sdf, k), "date"].dt.normalize().drop_duplicates().sort_values()
        g = ready_dates.diff().dt.days.dropna()
        label_gap_days[k] = float(g.median()) if len(g) else None
    same_day = int(label_ready(sdf, "s1_vv").sum()) if "s1_vv" in label_sources else 0

    s1 = sdf[sdf["s1_cov"].fillna(0) > 0]
    tracks = []
    if len(s1):
        tdf = assign_tracks(s1, lon)
        for tr, g in tdf.groupby("track"):
            tracks.append({
                "track": tr, "direction": g["direction"].iloc[0],
                "rel_orbit": None if pd.isna(g["rel_orbit"].iloc[0]) else int(g["rel_orbit"].iloc[0]),
                "n": int(len(g)), "median_coverage": round(float(g["s1_cov"].median()), 4),
                "min_coverage": round(float(g["s1_cov"].min()), 4),
            })
    gaps = sdf["date"].drop_duplicates().diff().dt.days.dropna()
    offs = sdf["s1_offset_days"]
    s1_offsets = {"none": int(offs.isna().sum())}
    for v, c in offs.dropna().astype(int).value_counts().sort_index().items():
        s1_offsets[str(v)] = int(c)
    first, last = sdf["date"].min(), sdf["date"].max()
    return SeriesProfile(
        id=sid, strategy=sid.split("/")[0], level=sid.split("/")[1], fmt=sobs[0].fmt,
        layouts=sorted({o.layout for o in sobs}), n_files=len(sobs),
        first_date=first.date().isoformat(), last_date=last.date().isoformat(),
        span_days=int((last - first).days), layers=all_layers, layers_everywhere=everywhere,
        label_sources=label_sources, n_obs=n_obs, n_obs_same_day=same_day,
        median_gap_days=float(gaps.median()) if len(gaps) else None,
        grid=grid_summary(sobs), tracks=tracks, s1_offsets=s1_offsets,
        sources=sorted({s for o in sobs for s in o.sources} or
                       {k.split("/")[0].upper() for k in all_layers}),
        label_gap_days=label_gap_days,
    )


def choose_series(series: list[SeriesProfile], wanted: str | None = None) -> str | None:
    if not series:
        return None
    if wanted and wanted != "auto":
        for s in series:
            if s.id.lower() == wanted.lower():
                return s.id
        return None

    def score(s: SeriesProfile):
        best = max(s.n_obs.values()) if s.n_obs else 0
        return (best, s.fmt == "fusion", s.level == "PROCESSED", len(s.layers))
    return max(series, key=score).id


def _reference(scan_res: ScanResult) -> dict:
    out = {}
    for kind in ("land_distance", "water_occurrence"):
        paths = scan_res.reference.get(kind) or []
        out[kind] = str(paths[0]) if paths else None
    return out


def build_profile(root: str | Path, series: str | None = None, manifest=None,
                  scan_res: ScanResult | None = None) -> tuple[DataProfile, list[Observation], pd.DataFrame]:
    """Scan ``root`` and return (profile, observations, observation table)."""
    scan_res = scan_res or scan(root)
    root = scan_res.root
    obs, unreadable = observations(scan_res)
    issues: list[Issue] = []
    for e in scan_res.zip_errors:
        issues.append(Issue("warning", "zip_unreadable", f"Could not extract {e}",
                            "Download the ZIP again; it may be incomplete."))
    if scan_res.skipped_partial:
        issues.append(Issue("info", "partial_files",
                            f"{len(scan_res.skipped_partial)} unfinished *.partial file(s) ignored."))
    for u in unreadable:
        issues.append(Issue("warning", "file_unreadable", f"Skipped unreadable file {u}",
                            "The file is probably truncated; download it again."))

    if not obs:
        msg = ("No DataLab files found. The kit reads fused HDF5 files (fusion_YYYYMMDD_*.h5) "
               "and GOLD COG files (modis_*.tif, gpm_rain_*.tif, S1*_VV*.tif).")
        issues.append(Issue("error", "no_data", msg,
                            "In DataLab, open the dataset and download it (full ZIP or ?tier=fusion). "
                            "Extracted or still zipped both work."))
        prof = DataProfile(__version__, str(root), datetime.now(timezone.utc).isoformat(), 0, [], None,
                           _reference(scan_res), None, issues, {}, unreadable)
        if manifest is not None:
            from .rules import evaluate_all
            prof.components = evaluate_all(manifest, prof)
        return prof, obs, pd.DataFrame()

    df = observation_table(obs, root)
    g0 = grid_summary(obs[:1])
    aoi = _aoi(obs, g0)
    lon = aoi["center_lon"] if aoi else 0.0
    series_list = [build_series(sid, obs, df, lon) for sid in sorted(df["series"].unique())]
    chosen = choose_series(series_list, series)
    if series and series != "auto" and chosen is None:
        issues.append(Issue("error", "series_missing", f"Series '{series}' is not in this folder.",
                            "Available: " + ", ".join(s.id for s in series_list)))
    ref = _reference(scan_res)
    prof = DataProfile(__version__, str(root), datetime.now(timezone.utc).isoformat(), len(obs),
                       series_list, chosen, ref, aoi, issues, {}, unreadable)
    _series_issues(prof)
    if manifest is not None:
        from .rules import evaluate_all
        prof.components = evaluate_all(manifest, prof)
    return prof, obs, df


def _series_issues(prof: DataProfile) -> None:
    s = prof.series_by_id()
    if s is None:
        return
    add = prof.issues.append
    if len(prof.series) > 1:
        add(Issue("info", "several_series",
                  f"{len(prof.series)} series found ({', '.join(x.id for x in prof.series)}); using {s.id}.",
                  "Pick another with [data] series in orbitkit.toml."))
    if not s.label_sources:
        add(Issue("error", "no_label_source",
                  f"Series {s.id} has neither Sentinel-1 nor MODIS FLOOD, so there is nothing to learn flooding from.",
                  "Create a DataLab dataset that includes Sentinel-1 or MODIS."))
    elif "s1_vv" not in s.label_sources:
        add(Issue("info", "modis_labels",
                  "No Sentinel-1: flood labels will come from MODIS FLOOD (250 m, cloud gaps).",
                  "Add Sentinel-1 to the DataLab dataset for 10 m radar labels."))
    if not s.grid.get("consistent", True):
        add(Issue("warning", "grid_variants",
                  f"Files use {s.grid['n_variants']} different grids; all are resampled to one analysis grid.",
                  "Normal for older or merged datasets; nothing to do."))
    if prof.reference.get("land_distance") is None:
        add(Issue("warning", "no_land_distance",
                  "land_distance.tif not found: sea and land cannot be told apart for sure. A fallback "
                  "mask (dark pixels connected to the image edge) is used.",
                  "Download the full dataset ZIP from DataLab (it includes masks/land_distance.tif) "
                  "and put it in the same folder. Inland areas can set [landmask] fallback = \"none\"."))
    if s.strategy == "FULL_COVERAGE" and "s1_vv" in s.label_sources:
        n_none = s.s1_offsets.get("none", 0)
        add(Issue("info", "full_coverage",
                  f"FULL_COVERAGE: one file per day; {n_none} day(s) have no Sentinel-1 within tolerance. "
                  "Labels use days with Sentinel-1 only; the other days feed rain and MODIS features.",
                  "Allow borrowed Sentinel-1 (offset 1-2 days) with [label] max_s1_offset_days."))
    if s.strategy == "SINGLE_SOURCE":
        add(Issue("info", "single_source", "Single-source dataset (no fusion strategy): one file per date."))
