"""Notebook session: everything a stage needs, prepared in one call.

    from orbitkit import nb
    S = nb.session("eda")

``session`` loads orbitkit.toml, profiles the data folder, checks that the
component can run (and stops with a readable explanation if not), loads the
chosen series onto the analysis grid (cached), assigns Sentinel-1 tracks,
builds the land mask and the label definition, and decides which
observations are used. Every automatic decision is printed with its reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as _config
from . import labels as _labels
from . import landmask as _landmask
from . import qc as _qc
from .grid import AnalysisGrid, analysis_grid
from .profile import DataProfile, build_profile, label_ready
from .rules import LABEL_NAMES, evaluate, load_manifest
from .stack import Stack, build_stack
from .tracks import assign_tracks


class KitStop(Exception):
    """Stops a notebook with a plain message instead of a traceback."""

    def __init__(self, title: str, reasons=(), hints=()):
        self.title, self.reasons, self.hints = title, list(reasons), list(hints)
        super().__init__(self.text())

    def text(self) -> str:
        lines = [self.title]
        lines += [f"  - {r}" for r in self.reasons]
        if self.hints:
            lines.append("What to do:")
            lines += [f"  - {h}" for h in self.hints]
        return "\n".join(lines)

    def _render_traceback_(self):  # IPython hook
        return ["", "ORBIT-U STARTER KIT: this stage cannot run.", "", *self.text().splitlines()]


@dataclass
class Session:
    cfg: _config.Config
    profile: DataProfile
    stack: Stack
    grid: AnalysisGrid
    table: pd.DataFrame
    land: _landmask.LandMask
    label: _labels.LabelSpec
    px_area: np.ndarray
    out: Path
    component: str
    notes: list[str] = field(default_factory=list)

    # ------------------------------------------------------------ convenience
    @property
    def use(self) -> np.ndarray:
        """Stack indices of the observations used as labelled scenes, in time order."""
        return np.flatnonzero(self.table["use"].values)

    @property
    def series(self):
        return self.profile.series_by_id()

    def water(self, t: int) -> np.ndarray:
        """Label map of time step t: 1 water, 0 dry, NaN no data or off land."""
        tr = self.table.at[t, "track"] if "track" in self.table else None
        w = _labels.water(self.stack.get(self.label.layer, t), self.label, tr)
        w[~self.land.land] = np.nan
        return w

    def layer(self, name: str, t: int, land_only: bool = True) -> np.ndarray:
        a = self.stack.get(name, t)
        if land_only:
            a = a.copy()
            a[~self.land.land] = np.nan
        return a

    def save_table(self, df: pd.DataFrame, name: str, index: bool = False) -> Path:
        p = self.out / "tables" / f"{name}.csv"
        p.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(p, index=index)
        return p

    def say(self, msg: str) -> None:
        self.notes.append(msg)
        print(msg)


def _print_header(S: Session) -> None:
    s = S.series
    g = S.grid
    print(f"Data folder   : {S.cfg.data_folder()}")
    print(f"Series        : {s.id}  ({s.n_files} files, {s.first_date} to {s.last_date})")
    print(f"Analysis grid : {g.H} x {g.W} pixels, step {g.step}, ~{g.pixel_km() * 1000:,.0f} m per pixel")
    print(f"Land mask     : {S.land.note}")
    obs_share = getattr(S, "observed_share", None)
    if obs_share is not None:
        extra = ("" if obs_share >= 0.9 else
                 "; the rest was never observed (cloud or outside the swath), which is not sea")
        print(f"Observed area : {obs_share:.1%} of the grid has a valid label on at least one date{extra}")
    print(f"Label         : {LABEL_NAMES[S.label.source]}, {S.label.describe()}")
    n_use = int(S.table['use'].sum())
    print(f"Observations  : {S.stack.T} loaded, {n_use} used as labelled scenes")
    print(f"Mode          : {S.cfg.get('run.mode')}   output: {S.out}")
    for n in S.cfg.notes + S.notes:
        print(f"  auto: {n}")
    for n in getattr(S, "qc_warnings", []):
        print(f"WARNING: {n}")


def session(component: str = "core", config: str | Path | None = None, quiet: bool = False,
            **overrides) -> Session:
    cfg = _config.load(config, **overrides)
    if cfg.path is None and not cfg.get("data.folder"):
        raise KitStop("No orbitkit.toml found.",
                      ["The kit needs to know where your DataLab downloads are."],
                      ["In a terminal, in the kit folder: python -m orbitkit init PATH/TO/DOWNLOADS",
                       "Then re-run this notebook."])
    folder = cfg.data_folder()
    if not folder.exists():
        raise KitStop(f"Data folder not found: {folder}", [],
                      ["Fix [data] folder in orbitkit.toml, or run python -m orbitkit init PATH."])

    manifest = load_manifest()
    profile, obs, otable = build_profile(folder, series=cfg.get("data.series"), manifest=None)
    s = profile.series_by_id()
    label_auto = cfg.is_auto("label.source")
    label_source, label_why = _labels.choose_source_why(cfg.get("label.source"), s.label_sources if s else [],
                                                        s.n_obs if s else None)
    if s is not None:
        cfg.resolve_auto("data.series", s.id, "series with the most label-ready observations")
    if label_source:
        cfg.resolve_auto("label.source", label_source, label_why)

    # ---------------------------------------------------------------- grid
    ld = cfg.get("data.land_distance")
    ld = profile.reference.get("land_distance") if ld == "auto" else (None if str(ld).lower() == "none" else ld)
    wo = cfg.get("data.water_occurrence")
    wo = profile.reference.get("water_occurrence") if wo == "auto" else (None if str(wo).lower() == "none" else wo)
    grid = None
    if s is not None and s.grid.get("shape"):
        mode = str(cfg.get("run.mode"))
        g0, origin, st = analysis_grid(s.grid, ld, mode, int(cfg.get("grid.target_pixels_full")),
                                       int(cfg.get("grid.target_pixels_quick")))
        cfg.resolve_auto("grid.step", st, f"{g0.ref_shape[0]} x {g0.ref_shape[1]} reference grid ({origin}), {mode} mode")
        grid = AnalysisGrid(g0.ref_shape, g0.ref_transform, g0.crs, int(cfg.get("grid.step")))

    verdict = evaluate(manifest, component, profile, grid.shape if grid else None, label_source)
    if not verdict.ok:
        reasons = list(verdict.reasons)
        if label_source and label_auto:
            reasons.append(f"Label source chosen automatically: {LABEL_NAMES[label_source]}. Why: {label_why}.")
        raise KitStop(f"Component '{component}' cannot run on this data.", reasons, verdict.hints)

    # ---------------------------------------------------------------- stack
    sidx = otable.index[otable["series"] == s.id]
    sobs = [obs[i] for i in otable.loc[sidx, "i"]]
    stable = otable.loc[sidx].reset_index(drop=True)
    lon = profile.aoi["center_lon"] if profile.aoi else grid.center_lonlat()[0]
    stack = build_stack(sobs, stable, grid, cfg.cache_dir(), cfg.get("label.modis_flood_classes"),
                        progress=not quiet)
    table = stack.table.copy()
    if "acq_utc" in table:
        table["acq_utc"] = pd.to_datetime(table["acq_utc"], utc=True, errors="coerce")
    table = assign_tracks(table, lon)

    spec = _labels.LabelSpec(source=label_source, method=str(cfg.get("label.method")),
                             threshold=float(cfg.get("label.threshold_db")),
                             modis_min_fraction=float(cfg.get("label.modis_min_fraction")))
    layer = spec.layer

    # label-ready by raw coverage (profile) and FULL_COVERAGE offset rule
    ready = label_ready(table, label_source, None, int(cfg.get("label.max_s1_offset_days")))
    if not ready.any():
        raise KitStop("No observation has usable labels.",
                      [f"No date has enough valid {LABEL_NAMES[label_source]} pixels."],
                      ["Check the dataset in DataLab: did Sentinel-1/MODIS processing finish?"])

    # ---------------------------------------------------------------- land mask
    valid_any = np.zeros(grid.shape, bool)
    wsum = np.zeros(grid.shape, np.float32)
    wcnt = np.zeros(grid.shape, np.float32)
    psum = np.zeros(grid.shape, np.float32)
    pcnt = np.zeros(grid.shape, np.float32)
    for t in np.flatnonzero(ready.values):
        w = _labels.water(stack.get(layer, t), spec, None)
        ok = np.isfinite(w)
        valid_any |= ok
        wsum[ok] += w[ok]
        wcnt[ok] += 1
        if stack.has("flood_perm"):
            pm = stack.get("flood_perm", t)
            okp = np.isfinite(pm)
            psum[okp] += pm[okp] >= 0.5
            pcnt[okp] += 1
    wfreq = np.where(wcnt > 0, wsum / np.maximum(wcnt, 1), np.nan)
    pfreq = np.where(pcnt > 0, psum / np.maximum(pcnt, 1), np.nan) if stack.has("flood_perm") else None
    land = _landmask.build(grid, ld, wo, wfreq, pfreq, valid_any, float(cfg.get("landmask.buffer_m")),
                           str(cfg.get("landmask.fallback")), float(cfg.get("landmask.edge_dark_freq")),
                           float(cfg.get("landmask.edge_min_share")))
    if land.land.sum() == 0:
        raise KitStop("The land mask is empty.", [land.note],
                      ["Set [landmask] fallback = \"none\" or check land_distance.tif."])

    # ---------------------------------------------------------------- which observations are used
    n_land = land.land.sum()
    cov = np.array([np.isfinite(stack.get(layer, t))[land.land].sum() / n_land for t in range(stack.T)])
    table["cov_land"] = cov
    ref_cov = float(np.nanpercentile(cov[ready.values], 95)) if ready.any() else 1.0
    cfg.resolve_auto("filter.min_coverage", round(0.30 * ref_cov, 3),
                     f"30% of the typical best land coverage ({ref_cov:.0%})")
    full_t = float(cfg.get("filter.coverage_full")) * ref_cov
    part_t = float(cfg.get("filter.coverage_partial")) * ref_cov
    table["coverage_class"] = np.select([cov >= full_t, cov >= part_t], ["full", "slightly cut"], "heavily cut")

    # ---------------------------------------------------------------- suspicious scenes (MODIS)
    qc_action = str(cfg.get("filter.suspicious_scenes")).lower()
    if qc_action not in _qc.ACTIONS:
        raise KitStop(f"Unknown [filter] suspicious_scenes = {qc_action!r}.", [],
                      ["Use \"warn\", \"drop\" or \"off\"."])
    wshare = np.full(stack.T, np.nan)
    nvalid = np.zeros(stack.T)
    if not spec.is_sar:
        for t in np.flatnonzero(ready.values):
            w = _labels.water(stack.get(layer, t), spec, None)[land.land]
            ok = np.isfinite(w)
            nvalid[t] = ok.sum()
            if ok.any():
                wshare[t] = float(w[ok].mean())
    table["water_share_valid"] = wshare
    susp = (_qc.suspicious(wshare, nvalid, float(cfg.get("filter.suspicious_water_share")))
            if qc_action != "off" and not spec.is_sar else np.zeros(stack.T, bool))
    table["suspicious"] = susp

    tracks_ok = table.loc[ready.values & (table["track"] != "unknown")]
    drop = cfg.get("filter.drop_tracks")
    if drop == "auto":
        drop = []
        if spec.is_sar and tracks_ok["track"].nunique() >= 2:
            med = tracks_ok.groupby("track")["cov_land"].median()
            drop = sorted(med.index[med < part_t])
            if len(drop) == len(med):
                drop = []
        cfg.set("filter.drop_tracks", drop)
        cfg.notes.append(f"filter.drop_tracks = {drop!r}: tracks whose median land coverage is below "
                         f"{cfg.get('filter.coverage_partial'):.0%} of the best"
                         if drop else "filter.drop_tracks = []: every track covers the area well")
    use = ready.values & (cov >= float(cfg.get("filter.min_coverage"))) & ~table["track"].isin(drop).values
    if qc_action == "drop":
        use &= ~susp
    table["use"] = use
    if cfg.get("filter.dedup_same_day"):
        # two acquisitions on one calendar day: keep the one covering more land
        day = table["date"].dt.normalize()
        used = table["use"].values
        dup = used & day.duplicated(keep=False).values & pd.Series(day.values).where(used).duplicated(keep=False).values
        if dup.any():
            cand = table[dup].assign(day=day[dup])
            best = cand.sort_values("cov_land", ascending=False).drop_duplicates("day")
            table.loc[cand.index.difference(best.index), "use"] = False

    task = manifest["components"].get(component, {}).get("task", component)
    out = cfg.out_dir(task if task in ("eda", "timeseries", "pixelmap") else component)
    from . import plotting
    plotting.setup(out / "figures", int(cfg.get("run.dpi")))
    S = Session(cfg=cfg, profile=profile, stack=stack, grid=grid, table=table, land=land, label=spec,
                px_area=grid.px_area_km2(), out=out, component=component)
    S.ready = ready.values
    S.observed_share = float(valid_any.mean())
    S.qc_warnings = []
    if susp.any():
        idx = np.flatnonzero(susp)
        S.qc_warnings.append(f"{len(idx)} suspicious scene(s), almost all water where observed: "
                       + _qc.describe(table["date"].values[idx], wshare[idx],
                                      np.array([np.isfinite(stack.get(layer, t)).mean() for t in idx]))
                       + "; " + _qc.action_text(qc_action))
    S.water_freq_all = wfreq
    if not quiet:
        _print_header(S)
    return S


# ------------------------------------------------------------------ data check helpers

def check(folder: str | Path | None = None, mode: str | None = None, series: str | None = None):
    """Print the data check for ``folder`` (default: [data] folder of
    orbitkit.toml) and return ``(profile, observation_table)``."""
    from .__main__ import report
    cfg = _config.load()
    if folder is None:
        if not cfg.get("data.folder"):
            raise KitStop("No data folder given.",
                          ["There is no orbitkit.toml yet, and DATA_FOLDER is empty."],
                          ["Set DATA_FOLDER in the first code cell to the folder with your DataLab downloads."])
        folder = cfg.data_folder()
    folder = Path(folder)
    if not folder.exists():
        raise KitStop(f"Data folder not found: {folder}", [], ["Check the path; use forward slashes or a raw string."])
    manifest = load_manifest()
    prof, _obs, table = build_profile(folder, series=series or cfg.get("data.series"), manifest=manifest)
    report(prof, manifest, mode or str(cfg.get("run.mode")), None)
    return prof, table


def init(folder: str | Path, mode: str = "quick", force: bool = False) -> Path | None:
    """Write orbitkit.toml in the kit folder for ``folder`` (same as
    ``python -m orbitkit init``). Existing files are kept unless ``force``."""
    from .__main__ import main
    from .rules import KIT_ROOT
    target = Path(_config.find_config() or (KIT_ROOT / _config.FILE_NAME))
    if target.exists() and not force:
        print(f"Keeping the existing {target}. Pass force=True to rewrite it.")
        return target
    args = ["init", str(folder), "--mode", mode, "--output", str(target)] + (["--force"] if force else [])
    return target if main(args) == 0 else None


# ------------------------------------------------------------------ analysis region

@dataclass
class Region:
    mask: np.ndarray          # pixels in which areas are measured
    method: str               # "intersection" | "scaled"
    note: str
    valid_count: np.ndarray   # per pixel: used dates with a valid label
    water_count: np.ndarray   # per pixel: used dates labelled water

    @property
    def scaled(self) -> bool:
        return self.method == "scaled"


def analysis_region(S: Session, use=None, water_fn=None) -> Region:
    """The fixed area in which flooded area is measured (Wajo's intersection
    mask): land pixels valid on every used date. With patchy coverage it falls
    back to pixels valid on >= 95% of dates, and with cloud-limited labels
    (MODIS) to all land, measuring area as the water share of the valid
    pixels times the land area ("scaled")."""
    use = S.use if use is None else np.asarray(use)
    water_fn = water_fn or S.water
    land = S.land.land
    cnt_valid = np.zeros(S.grid.shape, np.int32)
    cnt_water = np.zeros(S.grid.shape, np.int32)
    for t in use:
        w = water_fn(int(t))
        cnt_valid += np.isfinite(w)
        cnt_water += (w == 1)
    n = len(use)
    mask = land & (cnt_valid == n)
    note, method = "valid on every used date", "intersection"
    if n and mask.sum() < 0.2 * land.sum():
        mask = land & (cnt_valid >= 0.95 * n)
        note = "valid on >= 95% of used dates (the full intersection is too small)"
    if mask.sum() < 0.2 * land.sum():
        mask = land.copy()
        method = "scaled"
        note = ("all land; no area is valid on 95% of dates (cloud gaps), so flooded area = water share of the "
                "valid land pixels x land area")
    return Region(mask, method, note, cnt_valid, cnt_water)


def region_area(S: Session, region: Region, w: np.ndarray, weights: np.ndarray | None = None) -> float:
    """Flooded area (km2) of one label map inside the region."""
    A = S.px_area if weights is None else weights
    m = region.mask
    wet = float(A[m & (w == 1)].sum())
    if not region.scaled:
        return wet
    v = float(A[m & np.isfinite(w)].sum())
    return wet / v * float(A[m].sum()) if v else float("nan")
