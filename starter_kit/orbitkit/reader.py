"""Read DataLab files into one shape: a list of Observations.

An Observation is one date of one series (strategy + processing level). For a
fused HDF5 file it is the file itself; for GOLD downloads (one COG per band)
it is the set of COGs sharing a date. Both expose the same layer names
("sentinel1/VV", "modis/FLOOD", "gpm/rainfall_7d", ...) so nothing downstream
needs to know which format the data came in.

What the reader tolerates, because DataLab has written all of these:

- root attributes as numpy arrays, byte strings or plain strings;
- files without per-layer provenance (older files: no ``valid_fraction``,
  ``source_paths`` or ``acquisition_datetime_utc``);
- FULL_COVERAGE days without Sentinel-1, where the ``sentinel1/`` group
  exists but is entirely NaN (availability comes from valid pixels, never
  from whether a group exists);
- a missing ``transform`` attribute (rebuilt from ``aoi_bbox`` and shape).

Sentinel-1 layers hold linear sigma0, not dB (layer attribute ``units``).
MODIS uint8 layers use 255 as nodata; float layers use NaN.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

from .scan import S1_PRODUCT_RE, ScanResult

MODIS_NODATA_U8 = 255
SAT_RE = re.compile(r"(S1[ABCD])_")


def norm_attr(v):
    """HDF5 attribute -> plain Python (str, float, int, list)."""
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    if isinstance(v, np.ndarray):
        return [norm_attr(x) for x in v.tolist()] if v.ndim else norm_attr(v.item())
    if isinstance(v, (list, tuple)):
        return [norm_attr(x) for x in v]
    if isinstance(v, np.generic):
        return v.item()
    return v


def parse_utc(s) -> datetime | None:
    if not s or not isinstance(s, str):
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass
class LayerRef:
    kind: str          # "h5" | "tif"
    path: Path
    name: str          # dataset path inside the HDF5, or the layer name for a tif
    band: int = 1


@dataclass
class Observation:
    date: date
    strategy: str | None
    level: str
    fmt: str                               # "fusion" | "gold"
    layout: str
    layers: dict[str, LayerRef]
    shape: tuple[int, int] | None = None   # shared grid (fusion files)
    transform: tuple | None = None         # 6-tuple GDAL order
    crs: str | None = None
    attrs: dict = field(default_factory=dict)
    layer_attrs: dict[str, dict] = field(default_factory=dict)
    acq_utc: datetime | None = None
    s1_offset_days: int | None = None
    satellite: str | None = None
    abs_orbit: int | None = None
    aoi_bbox: list | None = None
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def series(self) -> str:
        return f"{self.strategy or 'SINGLE_SOURCE'}/{self.level}"

    @property
    def files(self) -> list[Path]:
        return sorted({r.path for r in self.layers.values()})

    def has(self, layer: str) -> bool:
        return layer in self.layers


# --------------------------------------------------------------------------- fusion

def _fusion_observation(ff) -> Observation:
    import h5py

    with h5py.File(ff.path, "r") as f:
        attrs = {k: norm_attr(v) for k, v in f.attrs.items()}
        names: list[str] = []
        f.visititems(lambda n, o: names.append(n) if isinstance(o, h5py.Dataset) else None)
        layer_attrs = {n: {k: norm_attr(v) for k, v in f[n].attrs.items()} for n in names}
        shape = tuple(int(x) for x in f[names[0]].shape[:2]) if names else None

    notes = []
    strategy = attrs.get("fusion_strategy") or ff.strategy_from_name
    if isinstance(strategy, str):
        strategy = strategy.strip().upper() or None
    level = str(attrs.get("processing_level") or ff.level).upper()

    transform = attrs.get("transform")
    if isinstance(transform, list) and len(transform) >= 6:
        transform = tuple(float(x) for x in transform[:6])
    else:
        transform = None
        bbox = attrs.get("aoi_bbox")
        if shape and isinstance(bbox, list) and len(bbox) == 4:
            w, s, e, n = (float(x) for x in bbox)
            transform = ((e - w) / shape[1], 0.0, w, 0.0, -(n - s) / shape[0], n)
            notes.append("no transform attribute; grid rebuilt from aoi_bbox")
    crs = attrs.get("crs") or None
    if not crs and attrs.get("crs_wkt"):
        crs = attrs["crs_wkt"]
    if not crs:
        crs = "EPSG:4326"
        notes.append("no CRS attribute; EPSG:4326 assumed")

    vv_attrs = layer_attrs.get("sentinel1/VV", {})
    acq = (parse_utc(attrs.get("acquisition_datetime_utc"))
           or parse_utc(vv_attrs.get("acquisition_datetime_utc"))
           or parse_utc(attrs.get("acquisition_datetime")))
    off = attrs.get("s1_offset_days", vv_attrs.get("s1_offset_days"))
    try:
        off = None if off is None or (isinstance(off, float) and np.isnan(off)) else int(off)
    except (TypeError, ValueError):
        off = None
    paths = vv_attrs.get("source_paths") or vv_attrs.get("source_path") or []
    if isinstance(paths, str):
        paths = [paths]
    sat = abs_orbit = None
    for p in paths:
        m = SAT_RE.search(str(p))
        if m:
            sat = m.group(1)
        pm = S1_PRODUCT_RE.search(str(p))
        if pm:
            abs_orbit = int(pm.group("abs"))
            break

    return Observation(
        date=ff.date, strategy=strategy, level=level, fmt="fusion", layout=ff.layout,
        layers={n: LayerRef("h5", ff.path, n) for n in names},
        shape=shape, transform=transform, crs=str(crs), attrs=attrs, layer_attrs=layer_attrs,
        acq_utc=acq, s1_offset_days=off, satellite=sat, abs_orbit=abs_orbit,
        aoi_bbox=attrs.get("aoi_bbox") if isinstance(attrs.get("aoi_bbox"), list) else None,
        sources=[str(s).upper() for s in (attrs.get("sources") or [])], notes=notes,
    )


# --------------------------------------------------------------------------- gold

_GOLD_BAND2 = {"modis/NDVI": "modis/NDVI_AGE_DAYS", "modis/NDWI": "modis/NDWI_AGE_DAYS",
               "modis/FLOOD": "modis/FLOOD_SOURCE"}


def _gold_observations(gold) -> list[Observation]:
    groups: dict[tuple, list] = {}
    for g in gold:
        groups.setdefault((g.date, g.level), []).append(g)
    out = []
    for (d, level), files in sorted(groups.items()):
        layers: dict[str, LayerRef] = {}
        sat = time_utc = orbit = None
        for g in files:
            if g.layer in layers:      # two S1 scenes on one day: keep the first, note it
                continue
            layers[g.layer] = LayerRef("tif", g.path, g.layer, 1)
            if g.layer in _GOLD_BAND2:
                layers[_GOLD_BAND2[g.layer]] = LayerRef("tif", g.path, _GOLD_BAND2[g.layer], 2)
            if g.source == "sentinel1":
                sat, time_utc, orbit = g.satellite, g.time_utc, g.abs_orbit
        acq = None
        if time_utc:
            acq = datetime.strptime(d.strftime("%Y%m%d") + time_utc, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        sources = sorted({g.source.upper().replace("SENTINEL1", "SENTINEL1") for g in files})
        out.append(Observation(
            date=d, strategy="GOLD", level=level, fmt="gold", layout="gold", layers=layers,
            acq_utc=acq, s1_offset_days=0 if "sentinel1/VV" in layers else None,
            satellite=sat, abs_orbit=orbit, sources=sources,
        ))
    return out


def _gold_band_count(path: Path) -> int:
    import rasterio
    with rasterio.open(path) as src:
        return src.count


def observations(scan: ScanResult) -> tuple[list[Observation], list[str]]:
    """All observations in a scan, plus a list of files that could not be read."""
    obs, errors = [], []
    for ff in scan.fusion:
        try:
            obs.append(_fusion_observation(ff))
        except Exception as exc:  # corrupt or truncated file: report, do not crash
            errors.append(f"{ff.path.name}: {type(exc).__name__}: {str(exc)[:120]}")
    if scan.gold:
        gold_obs = _gold_observations(scan.gold)
        for o in gold_obs:
            for name, ref in list(o.layers.items()):
                if ref.band == 2:
                    try:
                        if _gold_band_count(ref.path) < 2:
                            del o.layers[name]
                    except Exception as exc:
                        errors.append(f"{ref.path.name}: {type(exc).__name__}: {str(exc)[:120]}")
                        o.layers.pop(name, None)
        obs.extend(gold_obs)
    obs.sort(key=lambda o: (o.series, o.date))
    return obs, errors


# --------------------------------------------------------------------------- reading

def read_raw(obs: Observation, layer: str, stride: int = 1):
    """Raw array of one layer with its grid: (array, transform6, crs, nodata).

    Values are returned as stored: linear sigma0 for S1, uint8 classes for
    MODIS FLOOD. ``stride`` > 1 reads every n-th pixel, for quick statistics.
    """
    ref = obs.layers[layer]
    if ref.kind == "h5":
        import h5py
        with h5py.File(ref.path, "r") as f:
            ds = f[ref.name]
            arr = ds[::stride, ::stride] if stride > 1 else ds[...]
        t = obs.transform
        if stride > 1 and t is not None:
            t = (t[0] * stride, t[1], t[2], t[3], t[4] * stride, t[5])
        nodata = MODIS_NODATA_U8 if arr.dtype == np.uint8 else np.nan
        return arr, t, obs.crs, nodata
    import rasterio
    with rasterio.open(ref.path) as src:
        if stride > 1:
            out_shape = (max(1, src.height // stride), max(1, src.width // stride))
            arr = src.read(ref.band, out_shape=out_shape)
            t = src.transform * src.transform.scale(src.width / out_shape[1], src.height / out_shape[0])
        else:
            arr = src.read(ref.band)
            t = src.transform
        nodata = src.nodata
        crs = src.crs.to_string() if src.crs else "EPSG:4326"
    if nodata is None:
        nodata = MODIS_NODATA_U8 if arr.dtype == np.uint8 else np.nan
    return arr, tuple(t)[:6], crs, nodata


def valid_mask(arr: np.ndarray, nodata) -> np.ndarray:
    if arr.dtype.kind == "f":
        m = np.isfinite(arr)
        if nodata is not None and not (isinstance(nodata, float) and np.isnan(nodata)):
            m &= arr != nodata
        return m
    return arr != nodata if nodata is not None else np.ones(arr.shape, bool)


def valid_fraction(obs: Observation, layer: str, max_pixels: int = 400_000) -> float:
    """Share of pixels with a value. Uses the file's own ``valid_fraction``
    attribute when present (newer files), else reads a strided sample."""
    if layer not in obs.layers:
        return 0.0
    la = obs.layer_attrs.get(layer, {})
    if "valid_fraction" in la:
        try:
            return float(la["valid_fraction"])
        except (TypeError, ValueError):
            pass
    shape = obs.shape
    if shape is None:
        import rasterio
        with rasterio.open(obs.layers[layer].path) as src:
            shape = (src.height, src.width)
    stride = max(1, int(np.ceil(np.sqrt(shape[0] * shape[1] / max_pixels))))
    arr, _, _, nodata = read_raw(obs, layer, stride)
    m = valid_mask(arr, nodata)
    if layer.startswith("sentinel1/"):
        m &= arr > 0
    return float(m.mean()) if m.size else 0.0


def layer_grid(obs: Observation, layer: str):
    """(shape, transform6, crs) of one layer without reading its pixels."""
    if obs.layers[layer].kind == "h5":
        return obs.shape, obs.transform, obs.crs
    import rasterio
    with rasterio.open(obs.layers[layer].path) as src:
        return (src.height, src.width), tuple(src.transform)[:6], (src.crs.to_string() if src.crs else "EPSG:4326")
