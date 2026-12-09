"""Load one series onto the analysis grid as a cached (time, row, col) stack.

Each layer is stored as a float16 ``.npy`` file under the cache folder and
opened memory-mapped, so a few hundred dates of a large grid do not need to
fit in RAM. The cache key covers the files (size + mtime), the grid and the
kit version: changing the step or adding files rebuilds it; re-running a
notebook does not.

Canonical layer names in the stack (only those present in the data exist):

    vv_db, vh_db            Sentinel-1 backscatter in dB (linear mean, then dB)
    flood_water             MODIS FLOOD water fraction for the configured classes
    flood_perm              MODIS FLOOD permanent-water fraction (class 1)
    ndvi, ndwi              MODIS indices
    ndvi_age, ndwi_age      age of the MODIS composite pixel, days
    rf24, rf72, rf7d        GPM accumulations, mm
    rf_daily                GPM daily rain (RAW level), mm
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__
from .grid import AnalysisGrid
from .reader import MODIS_NODATA_U8, Observation, read_raw

# stack name -> (file layer, aggregation, converter)
LAYER_SPECS: dict[str, tuple[str, str, str]] = {
    "vv_db": ("sentinel1/VV", "average", "db"),
    "vh_db": ("sentinel1/VH", "average", "db"),
    "flood_water": ("modis/FLOOD", "average", "flood_water"),
    "flood_perm": ("modis/FLOOD", "average", "flood_perm"),
    "ndvi": ("modis/NDVI", "average", "float"),
    "ndwi": ("modis/NDWI", "average", "float"),
    "ndvi_age": ("modis/NDVI_AGE_DAYS", "nearest", "age"),
    "ndwi_age": ("modis/NDWI_AGE_DAYS", "nearest", "age"),
    "rf24": ("gpm/rainfall_24h", "nearest", "float"),
    "rf72": ("gpm/rainfall_72h", "nearest", "float"),
    "rf7d": ("gpm/rainfall_7d", "nearest", "float"),
    "rf_daily": ("gpm/rainfall_daily", "nearest", "float"),
}


def _convert(arr: np.ndarray, nodata, how: str, flood_classes) -> np.ndarray:
    if how == "flood_water" or how == "flood_perm":
        a = arr.astype(np.int16)
        valid = a != MODIS_NODATA_U8
        classes = flood_classes if how == "flood_water" else [1]
        w = np.isin(a, list(classes)).astype(np.float32)
        w[~valid] = np.nan
        return w
    a = arr.astype(np.float32)
    if arr.dtype == np.uint8:
        a[arr == MODIS_NODATA_U8] = np.nan
    elif nodata is not None and not (isinstance(nodata, float) and np.isnan(nodata)):
        a[arr == nodata] = np.nan
    if how == "db":
        a[~(a > 0)] = np.nan          # linear sigma0; <= 0 is no data
    return a


def _to_db(lin: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 10.0 * np.log10(lin)
    out[~np.isfinite(out)] = np.nan
    return out


@dataclass
class Stack:
    grid: AnalysisGrid
    table: pd.DataFrame                    # one row per time step, sorted by date
    path: Path
    layers: dict[str, np.ndarray] = field(default_factory=dict)

    @property
    def T(self) -> int:
        return len(self.table)

    @property
    def dates(self) -> list[pd.Timestamp]:
        return list(self.table["date"])

    def has(self, name: str) -> bool:
        return name in self.layers

    def get(self, name: str, t: int | slice | np.ndarray | None = None) -> np.ndarray:
        a = self.layers[name]
        return np.asarray(a if t is None else a[t], dtype=np.float32)


def _cache_key(obs: list[Observation], grid: AnalysisGrid, names: list[str], flood_classes) -> str:
    h = hashlib.sha1()
    h.update(__version__.encode())
    h.update(json.dumps(grid.to_dict(), sort_keys=True, default=str).encode())
    h.update(json.dumps([names, sorted(flood_classes)]).encode())
    for o in obs:
        for p in o.files:
            st = p.stat()
            h.update(f"{p.name}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()[:16]


def build_stack(obs: list[Observation], table: pd.DataFrame, grid: AnalysisGrid, cache_dir: Path,
                flood_classes=(1, 2, 3), progress: bool = True) -> Stack:
    """Load ``obs`` (one series, any order) onto ``grid``; reuse the cache when valid."""
    order = np.argsort([pd.Timestamp(o.date).value for o in obs], kind="stable")
    obs = [obs[i] for i in order]
    table = table.iloc[order].reset_index(drop=True)
    present = {k for o in obs for k in o.layers}
    names = [n for n, (lay, _, _) in LAYER_SPECS.items() if lay in present]
    key = _cache_key(obs, grid, names, flood_classes)
    root = Path(cache_dir) / f"stack_{key}"
    meta_p = root / "meta.json"
    if meta_p.exists():
        meta = json.loads(meta_p.read_text("utf-8"))
        layers = {n: np.load(root / f"{n}.npy", mmap_mode="r") for n in meta["layers"]}
        t = pd.read_csv(root / "table.csv", parse_dates=["date"])
        if "acq_utc" in t:
            t["acq_utc"] = pd.to_datetime(t["acq_utc"], utc=True, errors="coerce")
        return Stack(grid, t, root, layers)

    root.mkdir(parents=True, exist_ok=True)
    T, (H, W) = len(obs), grid.shape
    mm = {n: np.lib.format.open_memmap(root / f"{n}.npy.tmp", mode="w+", dtype=np.float16, shape=(T, H, W))
          for n in names}
    it = range(T)
    if progress:
        try:
            from tqdm.std import tqdm  # plain text bar: no ipywidgets needed, no IProgress warning
            it = tqdm(it, desc="Loading scenes onto the analysis grid")
        except ImportError:
            pass
    valid_grid = {n: np.zeros(T, np.float32) for n in names}
    for ti in it:
        o = obs[ti]
        cache_raw: dict[str, tuple] = {}
        for n in names:
            lay, method, how = LAYER_SPECS[n]
            if lay not in o.layers:
                mm[n][ti] = np.nan
                continue
            if lay not in cache_raw:
                cache_raw = {lay: read_raw(o, lay)}  # keep at most one raw layer in memory
            arr, t6, crs, nodata = cache_raw[lay]
            a = _convert(arr, nodata, how, flood_classes)
            g = grid.to_grid(a, t6, crs, method)
            if how == "db":
                g = _to_db(g)
            mm[n][ti] = g.astype(np.float16)
            valid_grid[n][ti] = float(np.isfinite(g).mean())
        del cache_raw
    for n in names:
        mm[n].flush()
        del mm[n]
        (root / f"{n}.npy.tmp").replace(root / f"{n}.npy")
    for n in names:
        table[f"grid_valid_{n}"] = valid_grid[n]
    table.to_csv(root / "table.csv", index=False)
    meta_p.write_text(json.dumps({"layers": names, "grid": grid.to_dict(), "kit_version": __version__}), "utf-8")
    layers = {n: np.load(root / f"{n}.npy", mmap_mode="r") for n in names}
    return Stack(grid, table, root, layers)
