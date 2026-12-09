"""The analysis grid every layer is brought onto.

Reference grid: land_distance.tif when present (DataLab writes it on the
dataset's pinned grid), else the grid most files of the series share. The
analysis grid is the reference grid aggregated by ``step`` (``step = 10`` on
a 10 m grid gives ~100 m pixels).

Aggregation follows the physics of each layer, as in the Wajo study:
Sentinel-1 is averaged in linear power before conversion to dB (multilook,
less speckle); classes are converted to a water fraction first and then
averaged; rain is taken by nearest neighbour (IMERG cells are 10 km blocks).
When a file is already on the reference grid the aggregation is a fast
block reduction; otherwise rasterio reprojects it.

Pixel area is computed per row with a latitude correction for geographic
grids, so areas in km2 do not depend on the grid's latitude.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

METHODS = ("average", "nearest", "bilinear", "max")


def auto_step(shape: tuple[int, int], mode: str = "quick", target_full: int = 200_000,
              target_quick: int = 40_000) -> int:
    h, w = shape
    target = target_quick if mode == "quick" else target_full
    return max(1, int(round(math.sqrt(h * w / target))))


def _mul(a, b):
    """Affine product; ``@`` on affine >= 2.4, ``*`` on older versions."""
    try:
        return a @ b
    except TypeError:
        return a * b


def _affine(t):
    from affine import Affine
    return t if isinstance(t, Affine) else Affine(*t[:6])


@dataclass
class AnalysisGrid:
    ref_shape: tuple[int, int]
    ref_transform: tuple
    crs: str
    step: int

    @property
    def shape(self) -> tuple[int, int]:
        return (self.ref_shape[0] // self.step, self.ref_shape[1] // self.step)

    @property
    def H(self) -> int:
        return self.shape[0]

    @property
    def W(self) -> int:
        return self.shape[1]

    @property
    def transform(self):
        from affine import Affine
        return _mul(_affine(self.ref_transform), Affine.scale(self.step))

    @property
    def geographic(self) -> bool:
        c = str(self.crs).upper()
        return _is4326(c) or c.startswith("GEOGCS")

    def px_area_km2(self) -> np.ndarray:
        t = self.transform
        H, W = self.shape
        if self.geographic:
            lat = t.f + (np.arange(H) + 0.5) * t.e
            row = abs(t.a) * 111.32 * np.cos(np.radians(lat)) * abs(t.e) * 110.57
            return np.repeat(row[:, None], W, axis=1).astype(np.float64)
        return np.full((H, W), abs(t.a * t.e) / 1e6, np.float64)

    def pixel_km(self) -> float:
        return float(np.sqrt(np.median(self.px_area_km2())))

    def extent(self) -> tuple[float, float, float, float]:
        t = self.transform
        return (t.c, t.c + self.W * t.a, t.f + self.H * t.e, t.f)

    def center_lonlat(self) -> tuple[float, float]:
        x0, x1, y0, y1 = self.extent()
        return ((x0 + x1) / 2, (y0 + y1) / 2)

    def rowcol(self, x: float, y: float) -> tuple[int, int]:
        col, row = _mul(~self.transform, (x, y))
        return int(math.floor(row)), int(math.floor(col))

    def xy(self, row: float, col: float) -> tuple[float, float]:
        return _mul(self.transform, (col + 0.5, row + 0.5))

    def to_dict(self) -> dict:
        return {"ref_shape": list(self.ref_shape), "ref_transform": list(self.ref_transform)[:6],
                "crs": self.crs, "step": self.step, "shape": list(self.shape)}

    # ------------------------------------------------------------------ resampling

    def same_as_reference(self, shape, transform, crs, tol: float = 1e-6) -> bool:
        if tuple(shape) != tuple(self.ref_shape) or transform is None:
            return False
        if str(crs) != str(self.crs) and not (_is4326(crs) and _is4326(self.crs)):
            return False
        a = np.asarray(transform[:6], float)
        b = np.asarray(self.ref_transform[:6], float)
        scale = max(abs(b[0]), abs(b[4]))
        return bool(np.all(np.abs(a - b) <= np.array([tol * scale, tol, scale * 0.01, tol, tol * scale, scale * 0.01])))

    def to_grid(self, arr: np.ndarray, src_transform, src_crs, method: str = "average") -> np.ndarray:
        """Bring a float array (NaN = no data) onto the analysis grid."""
        arr = np.asarray(arr, dtype=np.float32)
        if self.same_as_reference(arr.shape, src_transform, src_crs):
            return block_reduce(arr, self.step, method)
        from rasterio.crs import CRS
        from rasterio.enums import Resampling
        from rasterio.warp import reproject
        rs = {"average": Resampling.average, "nearest": Resampling.nearest,
              "bilinear": Resampling.bilinear, "max": Resampling.max}[method]
        dst = np.full(self.shape, np.nan, np.float32)
        reproject(source=np.ascontiguousarray(arr), destination=dst,
                  src_transform=_affine(src_transform), src_crs=CRS.from_user_input(src_crs),
                  src_nodata=np.nan, dst_transform=self.transform, dst_crs=CRS.from_user_input(self.crs),
                  dst_nodata=np.nan, resampling=rs)
        return dst


def _is4326(crs) -> bool:
    c = str(crs).upper()
    return "4326" in c or ("WGS 84" in c and "PROJCS" not in c and "UTM" not in c)


def block_reduce(arr: np.ndarray, step: int, method: str = "average") -> np.ndarray:
    if step == 1:
        return arr.astype(np.float32, copy=True)
    H, W = arr.shape[0] // step, arr.shape[1] // step
    a = arr[:H * step, :W * step]
    if method in ("nearest", "bilinear"):
        return np.ascontiguousarray(a[step // 2::step, step // 2::step][:H, :W]).astype(np.float32)
    b = a.reshape(H, step, W, step)
    with np.errstate(invalid="ignore", all="ignore"):
        if method == "max":
            out = np.nanmax(np.where(np.isfinite(b), b, -np.inf), axis=(1, 3))
            out[~np.isfinite(out)] = np.nan
            return out.astype(np.float32)
        cnt = np.isfinite(b).sum(axis=(1, 3))
        s = np.nansum(b, axis=(1, 3))
        out = np.where(cnt > 0, s / np.maximum(cnt, 1), np.nan)
    return out.astype(np.float32)


def reference_grid(series_grid: dict, land_distance: str | None = None):
    """(shape, transform6, crs, origin) of the reference grid."""
    if land_distance:
        try:
            import rasterio
            with rasterio.open(land_distance) as src:
                lshape, lt = (src.height, src.width), tuple(src.transform)[:6]
                lcrs = src.crs.to_string() if src.crs else "EPSG:4326"
            if series_grid.get("transform") and _overlap(series_grid, lshape, lt) > 0.5:
                return lshape, lt, lcrs, "land_distance.tif"
        except Exception:
            pass
    return tuple(series_grid["shape"]), tuple(series_grid["transform"]), series_grid["crs"], "data"


def analysis_grid(series_grid: dict, land_distance: str | None = None, mode: str = "quick",
                  target_full: int = 200_000, target_quick: int = 40_000, step: int | None = None):
    """(AnalysisGrid, origin, auto step) for a series: the one rule ``check`` and the notebooks share."""
    if not series_grid or not series_grid.get("shape"):
        return None, None, None
    ref_shape, ref_t, ref_crs, origin = reference_grid(series_grid, land_distance)
    auto = auto_step(tuple(ref_shape), mode, target_full, target_quick)
    grid = AnalysisGrid(tuple(ref_shape), tuple(ref_t), str(ref_crs), int(step or auto))
    return grid, origin, auto


def _overlap(g: dict, lshape, lt) -> float:
    t, (h, w) = g["transform"], g["shape"]
    ax0, ax1 = sorted([t[2], t[2] + t[0] * w])
    ay0, ay1 = sorted([t[5], t[5] + t[4] * h])
    bx0, bx1 = sorted([lt[2], lt[2] + lt[0] * lshape[1]])
    by0, by1 = sorted([lt[5], lt[5] + lt[4] * lshape[0]])
    ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0.0, min(ay1, by1) - max(ay0, by0))
    area = (ax1 - ax0) * (ay1 - ay0)
    return ix * iy / area if area > 0 else 0.0
