"""Synthetic DataLab downloads for testing the kit.

Writes small HDF5 files the way DataLab's fusion writer does
(etl/module9_fusion.py, ``_FusionH5Layers``): one group per configured
source, float layers with NaN nodata, MODIS uint8 layers with 255 nodata,
Sentinel-1 in linear sigma0, root and per-layer attributes, and the three
folder layouts DataLab has used.

The synthetic world: sea along the western edge, a lake whose extent follows
a seasonal cycle plus recent rain, land elsewhere. Two Sentinel-1 tracks with
a 1 dB calibration offset alternate every 6 days; an optional third track
covers only part of the area (like Wajo's orbit 61). MODIS has random cloud
gaps.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import h5py
import numpy as np

import orbitkit  # noqa: F401  (fixes PROJ paths before rasterio is imported)

LON0, LAT0, RES = 120.0, -4.0, 0.001
TRACKS = {  # name: (UTC time, satellite, relative orbit, dB bias)
    "A": ("101800", "S1A", 112, 0.0),
    "B": ("215000", "S1A", 134, 1.0),
    "C": ("221500", "S1A", 61, 0.5),
}
SUFFIX = {"HYBRID": "hybrid", "CO_OCCURRENCE": "cooccurrence", "FULL_COVERAGE": "fullcoverage"}
SUBFOLDER = {"HYBRID": "hybrid", "CO_OCCURRENCE": "co-occurrence", "FULL_COVERAGE": "full-coverage"}


def _abs_orbit(rel: int) -> int:
    return rel - 1 + 73 + 175 * 300


def _transform(shift_px: float = 0.0):
    return (RES, 0.0, LON0 + shift_px * RES, 0.0, -RES, LAT0)


class World:
    def __init__(self, shape, seed=0, start=date(2023, 1, 1), days=400):
        self.H, self.W = shape
        self.rng = np.random.default_rng(seed)
        self.start = start
        doy = np.array([(start + timedelta(d)).timetuple().tm_yday for d in range(days + 10)])
        season = 0.5 + 0.5 * np.sin(2 * np.pi * (doy - 30) / 365.25)
        self.rain = self.rng.gamma(0.6 + 1.5 * season, 6.0)          # daily mm
        rr, cc = np.mgrid[0:self.H, 0:self.W]
        self.rr, self.cc = rr, cc
        self.sea = cc < max(3, int(self.W * 0.15))
        self.season = season

    def day(self, d: date) -> int:
        return (d - self.start).days

    def rain_acc(self, d: date, n: int) -> float:
        i = self.day(d) + 7
        return float(self.rain[max(0, i - n + 1):i + 1].sum())

    def water(self, d: date) -> np.ndarray:
        i = self.day(d) + 7
        r7 = self.rain[max(0, i - 6):i + 1].sum()
        rad = 0.12 + 0.07 * self.season[i] + 0.12 * np.tanh(r7 / 60.0)
        cy, cx = self.H * 0.5, self.W * 0.6
        dist = np.sqrt(((self.rr - cy) / self.H) ** 2 + ((self.cc - cx) / self.W) ** 2)
        lake = dist < rad
        core = dist < 0.12
        return self.sea | lake, core

    def vv(self, d: date, track: str, swath_frac: float = 1.0) -> np.ndarray:
        wet, _ = self.water(d)
        bias = TRACKS[track][3]
        db = np.where(wet, -21.0, -8.0) + bias + self.rng.normal(0, 1.5, wet.shape)
        lin = (10 ** (db / 10)).astype(np.float32)
        if swath_frac < 1.0:
            lin[:, int(self.W * swath_frac):] = np.nan
        return lin

    def flood(self, d: date, cloud: float = 0.3):
        wet, core = self.water(d)
        f = np.zeros(wet.shape, np.uint8)
        f[wet] = 3
        f[core | self.sea] = 1
        src = np.ones(wet.shape, np.uint8)
        clouds = self._clouds(cloud)
        f[clouds] = 255
        src[clouds] = 255
        return f, src, clouds

    def _clouds(self, frac: float) -> np.ndarray:
        from scipy.ndimage import uniform_filter
        noise = uniform_filter(self.rng.random((self.H, self.W)), 9)
        return noise > np.quantile(noise, 1 - frac)

    def ndvi_ndwi(self, d: date, clouds):
        wet, _ = self.water(d)
        ndvi = np.where(wet, -0.1, 0.6).astype(np.float32) + self.rng.normal(0, 0.05, wet.shape).astype(np.float32)
        ndwi = np.where(wet, 0.4, -0.3).astype(np.float32) + self.rng.normal(0, 0.05, wet.shape).astype(np.float32)
        ndvi[clouds] = np.nan
        ndwi[clouds] = np.nan
        age = np.where(clouds, np.nan, self.rng.integers(0, 8, wet.shape)).astype(np.float32)
        return ndvi, ndwi, age


def _s1_dates(start: date, n: int, third_track: bool):
    out = []
    d = start + timedelta(days=3)
    k = 0
    # Like the Wajo pattern: track B one day after track A, then 11 days to
    # the next A (near-simultaneous A/B pairs make track calibration possible).
    while len(out) < n:
        tr = "A" if k % 2 == 0 else "B"
        out.append((d, tr))
        if third_track and k % 4 == 1 and len(out) < n:
            out.append((d + timedelta(days=4), "C"))
        d += timedelta(days=1 if tr == "A" else 11)
        k += 1
    return out[:n]


def _product(d: date, track: str) -> str:
    t, sat, rel, _ = TRACKS[track]
    ds = d.strftime("%Y%m%d")
    return f"{sat}_IW_GRDH_1SDV_{ds}T{t}_{ds}T{t[:4]}{int(t[4:]) + 25:02d}_{_abs_orbit(rel):06d}_0710A1_FA44"


def _write_h5(path: Path, layers: dict, root_attrs: dict, layer_attrs: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with h5py.File(path, "w") as f:
        for name, arr in layers.items():
            ds = f.create_dataset(name, data=arr, compression="gzip", shuffle=True)
            ds.attrs["nodata"] = 255 if arr.dtype == np.uint8 else "NaN"
            for k, v in (layer_attrs.get(name) or {}).items():
                if v is not None:
                    ds.attrs[k] = v
        for k, v in root_attrs.items():
            if v is not None:
                f.attrs[k] = v


def make_dataset(root: str | Path, *, strategy: str | None = "HYBRID", levels=("PROCESSED",),
                 sources=("SENTINEL1", "MODIS", "GPM"), layout: str = "strategy", shape=(48, 64),
                 n_dates: int = 30, land_distance: bool = True, water_occurrence: bool = False,
                 third_track: bool = False, grid_variants: bool = False, seed: int = 0,
                 start: date = date(2023, 1, 1), zip_as: str | None = None) -> Path:
    """Write one synthetic dataset download under ``root``; returns the dataset folder
    (or the ZIP path when ``zip_as`` is given)."""
    root = Path(root)
    ds_root = root / "dataset"
    if ds_root.exists():
        shutil.rmtree(ds_root)
    sources = tuple(s.upper() for s in sources)
    has_s1 = "SENTINEL1" in sources
    s1_list = _s1_dates(start, n_dates, third_track)
    span = (s1_list[-1][0] - start).days + 4
    w = World(shape, seed, start, span + 10)
    legacy = layout == "legacy"

    if strategy == "FULL_COVERAGE" or not has_s1:
        days = [start + timedelta(d) for d in range(span)] if strategy == "FULL_COVERAGE" or not has_s1 else []
        if not has_s1 and strategy != "FULL_COVERAGE":
            raise ValueError("Without Sentinel-1 DataLab only builds FULL_COVERAGE stacks")
        s1_by_day = {d: tr for d, tr in s1_list}
        plan = []
        for d in days:
            best = None
            for off in (0, 1, -1, 2, -2):
                dd = d + timedelta(off)
                if dd in s1_by_day:
                    best = (dd, s1_by_day[dd], abs(off))
                    break
            plan.append((d, best))
    else:
        plan = [(d, (d, tr, 0)) for d, tr in s1_list]

    for di, (d, s1) in enumerate(plan):
        shift = 0.5 if (grid_variants and di % 3 == 0) else 0.0
        extra_row = 1 if (grid_variants and di % 5 == 0) else 0
        H, W = shape[0] + extra_row, shape[1]
        for level in levels:
            layers, lattrs = {}, {}
            if has_s1:
                if s1:
                    s1_date, tr, off = s1
                    swath = 0.6 if tr == "C" else 1.0
                    vv = w.vv(s1_date, tr, swath)
                    vh = (vv * 0.2).astype(np.float32)
                    prod = _product(s1_date, tr)
                    t = TRACKS[tr][0]
                    acq = datetime.strptime(s1_date.strftime("%Y%m%d") + t, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                else:
                    vv = np.full(shape, np.nan, np.float32)
                    vh = vv.copy()
                    prod, acq, off = None, None, None
                if extra_row:
                    vv = np.vstack([vv, vv[-1:]])
                    vh = np.vstack([vh, vh[-1:]])
                for band, arr in (("VV", vv), ("VH", vh)):
                    layers[f"sentinel1/{band}"] = arr
                    if not legacy:
                        lattrs[f"sentinel1/{band}"] = {
                            "units": "linear sigma0 (not dB)",
                            "source_date": (s1[0].isoformat() if s1 else None),
                            "acquisition_datetime_utc": acq.isoformat() if acq else None,
                            "s1_offset_days": off,
                            "source_paths": [f"data/datasets/9_x/sentinel-1/PROCESSED/{prod}.SAFE/{prod}_VV_lee.tif"] if prod else None,
                            "valid_fraction": round(float(np.isfinite(arr).mean()), 6),
                        }
            if "MODIS" in sources:
                f, fsrc, clouds = w.flood(d)
                if extra_row:
                    f, fsrc, clouds = (np.vstack([a, a[-1:]]) for a in (f, fsrc, clouds))
                layers["modis/FLOOD"] = f
                if not legacy:
                    layers["modis/FLOOD_SOURCE"] = fsrc
                if level == "PROCESSED":
                    ndvi, ndwi, age = w.ndvi_ndwi(d, clouds[:shape[0]])
                    if extra_row:
                        ndvi, ndwi, age = (np.vstack([a, a[-1:]]) for a in (ndvi, ndwi, age))
                    layers["modis/NDVI"] = ndvi
                    layers["modis/NDWI"] = ndwi
                    if not legacy:
                        layers["modis/NDVI_AGE_DAYS"] = age
                        layers["modis/NDWI_AGE_DAYS"] = age.copy()
            if "GPM" in sources:
                grad = (1 + 0.2 * (w.cc / W))[:shape[0]]
                if extra_row:
                    grad = np.vstack([grad, grad[-1:]])
                if level == "PROCESSED":
                    for k, n in (("rainfall_24h", 1), ("rainfall_72h", 3), ("rainfall_7d", 7)):
                        layers[f"gpm/{k}"] = (w.rain_acc(d, n) * grad).astype(np.float32)
                else:
                    layers["gpm/rainfall_daily"] = (w.rain_acc(d, 1) * grad).astype(np.float32)
            if not legacy:
                for name, arr in layers.items():
                    la = lattrs.setdefault(name, {})
                    la.setdefault("units", "mm" if name.startswith("gpm") else None)
                    if arr.dtype == np.uint8:
                        la.setdefault("valid_fraction", round(float((arr != 255).mean()), 6))
                    else:
                        la.setdefault("valid_fraction", round(float(np.isfinite(arr).mean()), 6))

            tr6 = _transform(shift)
            bbox = [LON0, LAT0 - RES * shape[0], LON0 + RES * shape[1], LAT0]
            ds_sources = [s for s in ("SENTINEL1", "MODIS", "GPM") if s in sources]
            center = (acq if (has_s1 and s1) else datetime(d.year, d.month, d.day, 12, tzinfo=timezone.utc))
            attrs = {
                "acquisition_datetime": center.astimezone(timezone(timedelta(hours=8))).isoformat(),
                "processing_datetime": "2026-01-01T00:00:00+00:00",
                "aoi_bbox": bbox, "layers": list(layers), "height": H, "width": W,
                "processing_level": level, "sources": ds_sources, "source_levels": [level] * len(ds_sources),
                "fusion_strategy": strategy if len(ds_sources) > 1 else None,
                "crs": "EPSG:4326", "transform": list(tr6),
            }
            if not legacy:
                attrs.update({
                    "grid_bbox": [tr6[2], tr6[5] - RES * H, tr6[2] + RES * W, tr6[5]],
                    "grid_offset_row_col": [0, 0], "feature_date": d.isoformat(),
                    "acquisition_datetime_utc": acq.isoformat() if (has_s1 and s1) else None,
                    "s1_offset_days": (s1[2] if s1 else None) if has_s1 else None,
                    "temporal_offset_modis": 0 if "MODIS" in sources else None,
                    "temporal_offset_gpm": 0 if "GPM" in sources else None,
                    "aux_day_rule": "the feature date, or the day before; never after",
                })
            dk = d.strftime("%Y%m%d")
            strat = attrs["fusion_strategy"]
            if legacy:
                p = ds_root / dk / "fusion" / f"fusion_{dk}_{level.lower()}.h5"
            elif strat:
                p = ds_root / "fusion" / SUBFOLDER[strat] / f"fusion_{dk}_{SUFFIX[strat]}_{level.lower()}.h5"
            else:
                p = ds_root / "fusion" / f"fusion_{dk}_{level.lower()}.h5"
            _write_h5(p, layers, attrs, lattrs)

    if land_distance or water_occurrence:
        import rasterio
        from affine import Affine
        masks = ds_root / "masks"
        masks.mkdir(parents=True, exist_ok=True)
        prof = dict(driver="GTiff", height=shape[0], width=shape[1], count=1, crs="EPSG:4326",
                    transform=Affine(*_transform()))
        if land_distance:
            sea_edge = int(w.sea[0].sum())
            dist = ((w.cc - sea_edge + 0.5) * 111.0).astype(np.int16)
            with rasterio.open(masks / "land_distance.tif", "w", dtype="int16", nodata=-32768, **prof) as dst:
                dst.write(dist, 1)
        if water_occurrence:
            _, core = w.water(start)
            occ = np.where(w.sea | core, 100, 0).astype(np.uint8)
            with rasterio.open(masks / "water_occurrence.tif", "w", dtype="uint8", nodata=255, **prof) as dst:
                dst.write(occ, 1)

    (ds_root / "metadata.json").write_text(json.dumps({"synthetic": True}), "utf-8")
    if zip_as:
        zp = root / zip_as
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in ds_root.rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(ds_root))
        shutil.rmtree(ds_root)
        return zp
    return ds_root


def make_gold(root: str | Path, *, shape=(48, 64), n_dates: int = 10, seed: int = 0,
              start: date = date(2023, 1, 1)) -> Path:
    """GOLD COG download (legacy per-date layout): one GeoTIFF per band."""
    import rasterio
    from affine import Affine
    root = Path(root) / "gold_download"
    w = World(shape, seed, start, n_dates * 6 + 20)
    for d, tr in _s1_dates(start, n_dates, False):
        dk = d.strftime("%Y%m%d")
        base = root / dk / "gold"
        prod = _product(d, tr)
        vv = w.vv(d, tr)
        # each Sentinel-1 scene on its own slightly larger footprint grid
        tr_s1 = Affine(RES, 0, LON0 - 2 * RES, 0, -RES, LAT0 + 2 * RES)
        pad = np.full((shape[0] + 4, shape[1] + 4), np.nan, np.float32)
        pad[2:-2, 2:-2] = vv
        s1dir = base / "sentinel1" / f"{prod}.SAFE"
        s1dir.mkdir(parents=True, exist_ok=True)
        for band, arr in (("VV", pad), ("VH", pad * 0.2)):
            with rasterio.open(s1dir / f"{prod[:32]}_20_calibrated_{band}_lee.tif", "w", driver="GTiff",
                               height=arr.shape[0], width=arr.shape[1], count=1, dtype="float32",
                               crs="EPSG:4326", transform=tr_s1, nodata=np.nan) as dst:
                dst.write(arr, 1)
        f, fsrc, clouds = w.flood(d)
        ndvi, ndwi, age = w.ndvi_ndwi(d, clouds)
        mdir = base / "modis"
        mdir.mkdir(parents=True, exist_ok=True)
        prof = dict(driver="GTiff", height=shape[0], width=shape[1], crs="EPSG:4326", transform=Affine(*_transform()))
        with rasterio.open(mdir / f"modis_{dk}_flood.tif", "w", count=2, dtype="uint8", nodata=255, **prof) as dst:
            dst.write(f, 1)
            dst.write(fsrc, 2)
        for band, arr in (("ndvi", ndvi), ("ndwi", ndwi)):
            with rasterio.open(mdir / f"modis_{dk}_{band}.tif", "w", count=2, dtype="float32", nodata=np.nan, **prof) as dst:
                dst.write(arr, 1)
                dst.write(age, 2)
        gdir = base / "gpm"
        gdir.mkdir(parents=True, exist_ok=True)
        for win, n in (("24h", 1), ("72h", 3), ("7d", 7)):
            with rasterio.open(gdir / f"gpm_rain_{win}_{dk}.tif", "w", count=1, dtype="float32", nodata=np.nan, **prof) as dst:
                dst.write(np.full(shape, w.rain_acc(d, n), np.float32), 1)
    return root
