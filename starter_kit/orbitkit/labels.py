"""Flood (water) labels from whatever the data has.

Sources
    s1_vv / s1_vh   water where backscatter (dB) < threshold
    modis_flood     water where the MODIS FLOOD water fraction of the pixel
                    (configured classes) >= ``modis_min_fraction``

Threshold methods for Sentinel-1
    fixed           ``threshold_db`` (default -15 dB, a common starting value;
                    there is no single standard threshold)
    otsu            Otsu's threshold of the pooled backscatter histogram of the
                    TRAINING dates only, so nothing is learnt from the test period
    per track       ``calibrate_tracks``: the Wajo study's harmonisation. One
                    track is the reference; every other track gets the threshold
                    that makes its flooded area match the reference on pairs of
                    observations at most ``max_gap`` days apart (training pairs only).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

LAYER_OF = {"s1_vv": "vv_db", "s1_vh": "vh_db", "modis_flood": "flood_water"}


@dataclass
class LabelSpec:
    source: str
    method: str = "fixed"
    threshold: float = -15.0
    by_track: dict = field(default_factory=dict)
    modis_min_fraction: float = 0.5

    @property
    def layer(self) -> str:
        return LAYER_OF[self.source]

    @property
    def is_sar(self) -> bool:
        return self.source.startswith("s1")

    def threshold_for(self, track: str | None) -> float:
        return float(self.by_track.get(track, self.threshold)) if track is not None else float(self.threshold)

    def describe(self) -> str:
        if not self.is_sar:
            return f"MODIS FLOOD water fraction >= {self.modis_min_fraction:g}"
        s = f"{'VV' if self.source == 's1_vv' else 'VH'} < {self.threshold:.2f} dB ({self.method})"
        others = {k: v for k, v in self.by_track.items() if abs(v - self.threshold) > 1e-9}
        if others:
            s += "; per track: " + ", ".join(f"{k} {v:.2f}" for k, v in others.items())
        return s


def water(values: np.ndarray, spec: LabelSpec, track: str | None = None) -> np.ndarray:
    """1 water, 0 dry, NaN no data."""
    v = np.asarray(values, np.float32)
    ok = np.isfinite(v)
    if spec.is_sar:
        w = (v < spec.threshold_for(track)).astype(np.float32)
    else:
        w = (v >= spec.modis_min_fraction).astype(np.float32)
    w[~ok] = np.nan
    return w


def otsu(x: np.ndarray, bins: int = 256, rng=(-30.0, 5.0)) -> float:
    x = np.asarray(x, np.float64)
    x = x[np.isfinite(x) & (x > rng[0]) & (x < rng[1])]
    if x.size < 10:
        return float("nan")
    hist, edges = np.histogram(x, bins=bins, range=rng)
    centre = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    s0 = np.cumsum(hist * centre)
    with np.errstate(divide="ignore", invalid="ignore"):
        m0 = s0 / w0
        m1 = (s0[-1] - s0) / w1
        var = w0 * w1 * (m0 - m1) ** 2
    return float(centre[np.nanargmax(var[:-1])])


def fit_otsu(stack, layer: str, t_index, mask: np.ndarray, max_pixels: int = 2_000_000, seed: int = 0) -> float:
    """Otsu threshold pooled over the given (training) time steps inside ``mask``."""
    idx = np.flatnonzero(mask.ravel())
    t_index = list(t_index)
    if not len(idx) or not t_index:
        return float("nan")
    per = max(1000, max_pixels // len(t_index))
    rng = np.random.default_rng(seed)
    vals = []
    for t in t_index:
        a = stack.get(layer, t).ravel()[idx]
        if a.size > per:
            a = a[rng.choice(a.size, per, replace=False)]
        vals.append(a)
    return otsu(np.concatenate(vals))


def calibrate_tracks(stack, layer: str, table: pd.DataFrame, region: np.ndarray, px_area: np.ndarray,
                     base_thr: float, ref_track: str, train_before: pd.Timestamp, max_gap: float = 2.0,
                     grid_thr=None) -> tuple[dict, pd.DataFrame]:
    """Per-track thresholds (Wajo method). Returns ({track: thr}, diagnostics).

    ``table`` needs ``date`` and ``track``; each row's stack time step is its
    ``t`` column, or else its index (so a filtered slice of the session table works).
    Only pairs whose later date is before ``train_before`` are used.
    """
    grid_thr = np.round(np.arange(-20.0, -9.999, 0.05), 2) if grid_thr is None else np.asarray(grid_thr)
    edges = np.arange(-35.0, 5.0001, 0.05)
    area = px_area[region]

    def cum(t):
        v = np.clip(stack.get(layer, t)[region], edges[0], edges[-1] - 1e-4)
        ok = np.isfinite(v)
        h, _ = np.histogram(v[ok], bins=edges, weights=area[ok])
        return np.concatenate([[0.0], np.cumsum(h)])

    def area_at(c, thr):
        return float(np.interp(thr, edges, c))

    # rows may be a subset of the stack: keep each row's stack index
    tix = table["t"].to_numpy() if "t" in table else table.index.to_numpy()
    tb = table.reset_index(drop=True)
    tracks = sorted(set(tb["track"]) - {"unknown"})
    out = {ref_track: float(base_thr)}
    diag = []
    cache: dict[int, np.ndarray] = {}
    for tr in tracks:
        if tr == ref_track:
            continue
        pairs = []
        for i in range(1, len(tb)):
            a, b = tb.loc[i - 1], tb.loc[i]
            if (b["date"] - a["date"]).days > max_gap or b["date"] >= train_before:
                continue
            if {a["track"], b["track"]} == {ref_track, tr}:
                pairs.append((i - 1, i) if a["track"] == ref_track else (i, i - 1))
        if not pairs:
            out[tr] = float(base_thr)
            diag.append({"track": tr, "pairs": 0, "threshold_db": float(base_thr), "note": "no training pairs"})
            continue
        for i_ref, i_o in pairs:
            for k in (i_ref, i_o):
                if k not in cache:
                    cache[k] = cum(int(tix[k]))
        ref = np.log(np.array([area_at(cache[i], base_thr) for i, _ in pairs]) + 1.0)
        cost = np.array([abs(np.median(np.log(np.array([area_at(cache[j], t) for _, j in pairs]) + 1.0) - ref))
                         for t in grid_thr])
        near = grid_thr[cost <= cost.min() + 0.002]
        thr = float(near[np.argmin(np.abs(near - base_thr))])
        out[tr] = thr
        diag.append({"track": tr, "pairs": len(pairs), "threshold_db": thr, "note": ""})
    return out, pd.DataFrame(diag)


# [label] source = "auto". Sentinel-1 VV is the better label (10 m radar that
# sees through clouds, against 250 m MODIS with cloud gaps), but a label source
# is only useful if it has enough label-ready dates: a two-week download with
# one Sentinel-1 date and several clear MODIS days cannot even run the EDA on
# Sentinel-1. The rule, the same for every notebook so that prepared data and
# models always share one label:
#   1. Sentinel-1 VV when it has at least as many label-ready observations as
#      any other source (ties go to Sentinel-1), or at least S1_MIN_OBS of them
#      (2, what the EDA needs: the fewest any component needs);
#   2. otherwise the source with the most label-ready observations
#      (MODIS FLOOD before Sentinel-1 VH on a tie).
# A task that needs more observations than the chosen source has says so and
# suggests the other source if that one would be enough (rules.evaluate).
S1_MIN_OBS = 2
_AUTO_ORDER = ("s1_vv", "modis_flood", "s1_vh")
_NAMES = {"s1_vv": "Sentinel-1 VV", "s1_vh": "Sentinel-1 VH", "modis_flood": "MODIS FLOOD"}


def choose_source_why(cfg_source: str, available: list[str],
                      n_obs: dict[str, int] | None = None) -> tuple[str | None, str]:
    """The label source to use and a one-line reason (see the rule above).

    ``n_obs``: label-ready observations per source (``SeriesProfile.n_obs``).
    Without it "auto" falls back to the fixed order S1 VV, MODIS FLOOD, S1 VH.
    """
    if cfg_source and cfg_source != "auto":
        return (cfg_source if cfg_source in available else None), "set in orbitkit.toml"
    cands = [x for x in _AUTO_ORDER if x in available]
    if not cands:
        return None, "the data has no label source"
    if n_obs is None:
        return cands[0], "Sentinel-1 VV when present, else MODIS FLOOD"
    n = {x: int(n_obs.get(x, 0) or 0) for x in cands}
    counts = ", ".join(f"{_NAMES[x]} {n[x]}" for x in cands)
    if "s1_vv" in n:
        others = max((n[x] for x in cands if x != "s1_vv"), default=0)
        if n["s1_vv"] >= others:
            return "s1_vv", f"Sentinel-1 VV (10 m radar) has the most label-ready observations ({counts})"
        if n["s1_vv"] >= S1_MIN_OBS:
            return "s1_vv", (f"Sentinel-1 VV (10 m radar) preferred: it has at least {S1_MIN_OBS} label-ready "
                             f"observations, although another source has more ({counts})")
    best = max(cands, key=lambda x: n[x])      # first in _AUTO_ORDER on a tie
    why = f"{_NAMES[best]} has the most label-ready observations ({counts})"
    if "s1_vv" in n:
        why += f"; Sentinel-1 VV is used only with at least {S1_MIN_OBS} or as many as the others"
    return best, why


def choose_source(cfg_source: str, available: list[str], n_obs: dict[str, int] | None = None) -> str | None:
    return choose_source_why(cfg_source, available, n_obs)[0]
