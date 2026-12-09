"""Land mask for the analysis grid, with or without DataLab's reference rasters.

Why it matters: calm sea is dark in radar exactly like flood water. A model
trained without knowing where the sea is learns "find the sea" and reports
excellent, meaningless scores.

Order of preference:

1. ``land_distance.tif`` (signed distance to the coastline in metres, > 0 on
   land, nodata -32768): land = distance > ``buffer_m``. The distance also
   becomes a model feature.
2. Without it, ``fallback``:
   - ``edge_dark``: pixels that are water in at least ``edge_dark_freq`` of
     the observations AND belong to a connected dark region touching the
     image border that covers at least ``edge_min_share`` of the grid are
     treated as sea. Inland lakes are not touched (they do not reach the
     border, or are small); a lake that reaches the border is also removed,
     which the notebook reports.
   - ``modis_permanent``: same rule using MODIS FLOOD class 1 frequency.
   - ``none``: the whole grid is land (inland areas).
``water_occurrence.tif`` (JRC 0-100 %, nodata 255) is never used as a land
mask; it is returned as an optional feature.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .grid import AnalysisGrid

LAND_NODATA = -32768


@dataclass
class LandMask:
    land: np.ndarray                 # bool (H, W)
    dist: np.ndarray | None          # metres, NaN off land; None without land_distance
    occurrence: np.ndarray | None    # JRC water occurrence 0-100, NaN = no data
    method: str
    note: str
    sea: np.ndarray | None = None          # bool: sea according to land_distance or the fallback
    unobserved: np.ndarray | None = None   # bool: no valid label value on any date (not sea)

    @property
    def share(self) -> float:
        return float(self.land.mean())


def _read_to_grid(path: str, grid: AnalysisGrid, nodata_value, method: str):
    import rasterio
    with rasterio.open(path) as src:
        arr = src.read(1).astype(np.float32)
        nod = src.nodata if src.nodata is not None else nodata_value
        t6, crs = tuple(src.transform)[:6], (src.crs.to_string() if src.crs else grid.crs)
    if nod is not None:
        arr[arr == nod] = np.nan
    return grid.to_grid(arr, t6, crs, method)


def edge_connected(mask: np.ndarray, min_share: float) -> np.ndarray:
    from scipy import ndimage
    lab, n = ndimage.label(mask)
    if n == 0:
        return np.zeros_like(mask, bool)
    border = np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))
    border = border[border > 0]
    sizes = ndimage.sum(np.ones_like(lab), lab, index=np.arange(1, n + 1))
    keep = [b for b in border if sizes[b - 1] >= min_share * mask.size]
    return np.isin(lab, keep)


def build(grid: AnalysisGrid, land_distance: str | None = None, water_occurrence: str | None = None,
          water_freq: np.ndarray | None = None, perm_freq: np.ndarray | None = None,
          valid_any: np.ndarray | None = None, buffer_m: float = 0.0, fallback: str = "edge_dark",
          edge_dark_freq: float = 0.8, edge_min_share: float = 0.01) -> LandMask:
    """``water_freq``: share of observations each pixel is water (label layer);
    ``perm_freq``: same for MODIS permanent water; ``valid_any``: pixel ever
    observed. Frequencies are only needed by the fallbacks."""
    occ = None
    if water_occurrence:
        try:
            occ = _read_to_grid(water_occurrence, grid, 255, "average")
        except Exception:
            occ = None

    if land_distance:
        try:
            d = _read_to_grid(land_distance, grid, LAND_NODATA, "average")
            land_all = np.isfinite(d) & (d > buffer_m)
            sea = ~land_all
            unobs = land_all & ~valid_any if valid_any is not None else np.zeros(grid.shape, bool)
            land = land_all & ~unobs
            dist = np.where(land, d, np.nan).astype(np.float32)
            note = f"land_distance.tif, land = distance > {buffer_m:g} m: {land_all.mean():.1%} of the grid is land"
            if unobs.any():
                note += (f"; {land.mean():.1%} analysed (land observed at least once), "
                         f"{unobs.mean():.1%} land never observed")
            return LandMask(land, dist, occ, "land_distance", note, sea, unobs)
        except Exception as exc:
            note_err = f"land_distance.tif unreadable ({type(exc).__name__}); "
    else:
        note_err = ""

    base = valid_any if valid_any is not None else np.ones(grid.shape, bool)
    unobs_all = ~base
    obs_note = (f"; {base.mean():.1%} of the grid observed at least once, {unobs_all.mean():.1%} never observed"
                if unobs_all.any() else "")
    no_sea = np.zeros(grid.shape, bool)
    if fallback == "none":
        return LandMask(base.copy(), None, occ, "none",
                        note_err + "no land mask: the whole grid is treated as land" + obs_note, no_sea, unobs_all)
    freq = perm_freq if fallback == "modis_permanent" else water_freq
    if freq is None:
        return LandMask(base.copy(), None, occ, "none",
                        note_err + f"fallback {fallback} needs label frequencies; whole grid used" + obs_note,
                        no_sea, unobs_all)
    from scipy import ndimage
    # Sea speckle, ships and wave texture make single pixels flicker, so the
    # frequency is smoothed over a 5 x 5 window before thresholding, and small
    # bright specks enclosed by sea (under 0.05% of the grid) count as sea.
    f = ndimage.uniform_filter(np.nan_to_num(freq, nan=0.0).astype(np.float32), 5, mode="nearest")
    dark = f >= edge_dark_freq
    sea = edge_connected(dark, edge_min_share)
    if sea.any():
        holes = ndimage.binary_fill_holes(sea) & ~sea
        lab, n = ndimage.label(holes)
        if n:
            sizes = ndimage.sum(holes, lab, range(1, n + 1))
            small = np.isin(lab, 1 + np.flatnonzero(sizes < 0.0005 * sea.size))
            sea |= small
        # the 5 x 5 window leaves a rim along the shore: let the sea grow into
        # neighbouring pixels that are water in most observations
        raw = np.nan_to_num(freq, nan=0.0) >= 0.5
        for _ in range(3):
            sea |= ndimage.binary_dilation(sea) & raw
    land = base & ~sea
    unobs = ~base & ~sea
    return LandMask(land, None, occ, fallback,
                    note_err + f"fallback '{fallback}': {sea.mean():.1%} of the grid is persistently dark and "
                    f"connected to the image edge and is treated as sea"
                    + (f"; {unobs.mean():.1%} never observed (not sea)" if unobs.any() else ""), sea, unobs)
