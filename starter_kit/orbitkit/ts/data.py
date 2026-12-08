"""Time-series task: from the loaded stack to model-ready datasets.

The question: given the observations up to t-1, how large is the flooded
area at observation t (one step ahead)? Following the Wajo study:

1. Area is measured inside a fixed region (``nb.analysis_region``), so a
   change in the series is a change in water, not in footprint.
2. Quality control (Sentinel-1 only): a date on which the "core" water (pixels
   water on >= 90% of training dates) suddenly goes missing is a detection
   failure (wind, wet snow, processing) and is dropped.
3. Targets are the observations from position Lmax on, split chronologically
   into train / validation / test. Earlier observations are history only.
4. Track harmonisation (Sentinel-1, several tracks): each track gets the
   threshold that makes its area match the reference track on near-
   simultaneous pairs from the training period only.
5. Two ways to model the series: one series for the whole area ("aoi"), or
   one series per square block ("block": more samples, same total). Both are
   evaluated on the total area in km2.
6. Features: per history step (water fraction, backscatter statistics, rain,
   MODIS, gap, orbit direction) and for the target date (acquisition schedule,
   and optionally rain and MODIS of that date).

Everything learnt from data (QC reference, thresholds, normalisation, block
weights) uses the training period only.
"""

from __future__ import annotations

import hashlib
import json
import math
import pickle
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .. import __version__
from ..labels import LabelSpec, calibrate_tracks, water
from ..nb import KitStop, Region, analysis_region
from ..split import chrono_split

RAIN_PRIORITY = ("rf7d", "rf72", "rf24", "rf_daily")

FEATURE_GROUPS = {
    "flood history": ("y_frac", "y_hist_mean", "y_diff", "y_same_track"),
    "backscatter": ("sig_mean", "sig_p10"),
    "rain": ("rf24", "rf72", "rf7d", "rf_daily", "rf7d_max", "rf_35d", "rain_between", "rain"),
    "MODIS": ("ndvi", "ndwi", "ndwi_cov", "ndwi_age", "ndwi_valid"),
    "schedule": ("gap", "desc", "doy_sin", "doy_cos"),
    "block size": ("block_area",),
}


def feature_group(name: str) -> str:
    base = name.split("@")[0]
    for g, names in FEATURE_GROUPS.items():
        if base in names:
            return g
    return base


@dataclass
class TSData:
    obs: pd.DataFrame                    # one row per observation kept, in time order
    region: np.ndarray
    region_note: str
    scaled: bool
    region_area: float
    thresholds: dict
    calibration: pd.DataFrame
    qc: pd.DataFrame
    lookbacks: list[int]
    Lmax: int
    tpos: np.ndarray                     # target positions (index into obs)
    idx_train: np.ndarray
    idx_val: np.ndarray
    idx_test: np.ndarray
    block_px: int
    block_id: np.ndarray                 # (H, W) block index inside the region, -1 outside
    block_area: np.ndarray               # km2 per block
    Y: dict                              # strategy -> (N, nb) water fraction
    step: dict                           # strategy -> (N, nb, fs) step features
    step_names: list[str]
    target_names: list[str]
    target_frame: pd.DataFrame           # (N, ...) date-level target features
    reference_track: str | None = None
    strategy: str | None = None
    strategy_table: pd.DataFrame | None = None
    notes: list[str] = field(default_factory=list)
    key: str = ""
    _ds: dict = field(default_factory=dict, repr=False)

    # ----------------------------------------------------------------- basics
    @property
    def y_total(self) -> np.ndarray:
        return self.obs["y_total"].values

    @property
    def strategies(self) -> list[str]:
        return list(self.Y)

    def split_of(self, pos) -> str:
        return self.obs.at[int(pos), "split"]

    def dates(self, pos) -> pd.Series:
        return self.obs["date"].iloc[np.asarray(pos)].reset_index(drop=True)

    # ----------------------------------------------------------------- datasets
    def dataset(self, strategy: str | None = None, L: int | None = None) -> dict:
        """Model-ready arrays for one strategy and lookback.

        xs (n, L, fs) history steps, xe (n, fe) target-date features, tab the
        two flattened side by side (for RF / SVR), y water fraction, area km2
        of the sample's block, tidx the target's position in ``obs``, w sample
        weight (block area), and boolean masks m_tr / m_va / m_te. Features are
        standardised with training statistics; missing values become 0 (the
        training mean)."""
        strategy = strategy or self.strategy or "aoi"
        L = int(L or self.lookbacks[len(self.lookbacks) // 2])
        k = (strategy, L)
        if k in self._ds:
            return self._ds[k]
        Y, F = self.Y[strategy], self.step[strategy]
        nb = Y.shape[1]
        area = self.block_area if strategy == "block" else np.array([self.region_area])
        same = self.obs["same_track_pos"].values
        tf = self.target_frame.values
        cum = np.nancumsum(Y, axis=0)
        cnt = np.cumsum(np.isfinite(Y), axis=0)
        xs, xe, y, ar, tidx, blk = [], [], [], [], [], []
        for t in self.tpos:
            xs.append(F[t - L:t].transpose(1, 0, 2))
            hist_mean = cum[t - 1] / np.maximum(cnt[t - 1], 1)
            y_diff = Y[t - 1] - Y[t - 2] if t >= 2 else np.zeros(nb)
            xe.append(np.column_stack([np.repeat(tf[t][None, :], nb, axis=0), hist_mean, y_diff, Y[same[t]],
                                       area / area.max()]))
            y.append(Y[t])
            ar.append(area)
            tidx.append(np.full(nb, t))
            blk.append(np.arange(nb))
        xs = np.concatenate(xs).astype(np.float32)
        xe = np.concatenate(xe).astype(np.float32)
        y, ar, tidx, blk = (np.concatenate(a) for a in (y, ar, tidx, blk))
        m_tr, m_va, m_te = (np.isin(tidx, ix) for ix in (self.idx_train, self.idx_val, self.idx_test))
        ok = np.isfinite(y)
        m_tr, m_va, m_te = m_tr & ok, m_va & ok, m_te & ok

        def standardise(a, axes):
            ref = a[m_tr]
            mu = np.nanmean(ref, axis=axes)
            sd = np.nanstd(ref, axis=axes)
            mu = np.where(np.isfinite(mu), mu, 0.0)
            sd = np.where(np.isfinite(sd) & (sd > 1e-9), sd, 1.0)
            return np.nan_to_num((a - mu) / sd, nan=0.0).astype(np.float32), mu, sd

        xs, xs_mu, xs_sd = standardise(xs, (0, 1))
        xe, xe_mu, xe_sd = standardise(xe, 0)
        xe_names = self.target_names + ["y_hist_mean", "y_diff", "y_same_track", "block_area"]
        tab_names = [f"{n}@t-{L - i}" for i in range(L) for n in self.step_names] + xe_names
        ds = {
            "strategy": strategy, "L": L, "xs": xs, "xe": xe,
            "tab": np.concatenate([xs.reshape(len(xs), -1), xe], axis=1),
            "y": np.nan_to_num(y.astype(np.float32)), "area": ar, "tidx": tidx, "block": blk,
            "w": ar / ar.mean(), "m_tr": m_tr, "m_va": m_va, "m_te": m_te,
            "y_mu": float(np.mean(y[m_tr])), "y_sd": float(np.std(y[m_tr]) or 1.0),
            "step_names": list(self.step_names), "xe_names": xe_names, "tab_names": tab_names,
            "norm": {"xs_mean": xs_mu, "xs_std": xs_sd, "xe_mean": xe_mu, "xe_std": xe_sd},
        }
        self._ds[k] = ds
        return ds

    def totals(self, pred_frac, ds: dict, mask) -> pd.Series:
        """Predicted water fractions -> total km2 per target position."""
        p = np.clip(np.asarray(pred_frac, float), 0, 1) * ds["area"][mask]
        return pd.Series(p).groupby(ds["tidx"][mask]).sum()

    def mae_total(self, pred_frac, ds: dict, mask) -> float:
        s = self.totals(pred_frac, ds, mask)
        return float(np.mean(np.abs(s.values - self.y_total[s.index])))

    def frame(self, pos, pred) -> pd.DataFrame:
        """Predictions at target positions as a tidy frame."""
        pos = np.asarray(pos)
        return pd.DataFrame({"pos": pos, "date": self.obs["date"].values[pos], "split": self.obs["split"].values[pos],
                             "track": self.obs["track"].values[pos], "y_true": self.y_total[pos],
                             "y_pred": np.asarray(pred, float)})


# =========================================================================== helpers

def _auto_lookbacks(n: int) -> list[int]:
    """Wajo used 4, 6 and 10 observations on ~160 dates. Keep at least 85% of
    the dates (and 20) as targets."""
    keep = max(20, int(math.ceil(0.85 * n)))
    c = [L for L in (4, 6, 10) if n - L >= keep]
    if not c:
        c = [L for L in (3, 2) if n - L >= 20][:1] or [2]
    return c


def _auto_block_px(region: np.ndarray, pixel_km: float) -> int:
    """About 6 km blocks (Wajo), but between 4 and ~150 blocks."""
    rows = np.flatnonzero(region.any(axis=1))
    cols = np.flatnonzero(region.any(axis=0))
    if not len(rows):
        return 1
    h, w = rows[-1] - rows[0] + 1, cols[-1] - cols[0] + 1
    side = max(2, int(round(6.0 / max(pixel_km, 1e-6))))
    while side > 2 and math.ceil(h / side) * math.ceil(w / side) < 4:
        side = max(2, side // 2)
    while math.ceil(h / side) * math.ceil(w / side) > 150:
        side = int(side * 1.5) + 1
    return side


def _blocks(region: np.ndarray, side: int, px_area: np.ndarray):
    H, W = region.shape
    rr, cc = np.divmod(np.arange(H * W), W)
    nbx = math.ceil(W / side)
    raw = ((rr // side) * nbx + cc // side).reshape(H, W)
    uniq, inv = np.unique(raw[region], return_inverse=True)
    bid = np.full((H, W), -1)
    bid[region] = inv
    area = np.bincount(inv, weights=px_area[region], minlength=len(uniq))
    return bid, area


def _key(S) -> str:
    h = hashlib.sha1()
    h.update(__version__.encode())
    h.update(str(S.stack.path).encode())
    for sec in ("label", "filter", "landmask", "ts", "case"):
        h.update(json.dumps(S.cfg.get(sec), sort_keys=True, default=str).encode())
    h.update(json.dumps(S.cfg.get("models.ts", {}) or {}, sort_keys=True, default=str).encode())
    h.update(str(S.cfg.get("run.mode")).encode())
    h.update(json.dumps(list(map(int, S.use))).encode())
    return h.hexdigest()[:16]


# =========================================================================== build

def build(S, verbose: bool = True) -> TSData:
    cfg = S.cfg
    key = _key(S)
    say = print if verbose else (lambda *a, **k: None)
    table = S.table
    use = list(map(int, S.use))
    is_sar = S.label.is_sar
    land, A = S.land.land, S.px_area

    # ------------------------------------------------------------- QC on core water
    qc = pd.DataFrame({"t": use, "date": table.loc[use, "date"].values})
    qc["passed"] = True
    if is_sar and cfg.get("filter.qc_core_water") and len(use) >= 10:
        n_ref = max(3, int(len(use) * float(cfg.get("ts.train_frac"))))
        ref = use[:n_ref]
        base = LabelSpec(S.label.source, threshold=S.label.threshold)
        freq = np.mean([np.nan_to_num(water(S.stack.get(S.label.layer, t), base, None), nan=0) for t in ref], axis=0)
        core = land & (freq >= 0.90)
        core_area = float(A[core].sum())
        if core_area > 0 and core.sum() >= 20:
            det = [float(A[core & (np.nan_to_num(water(S.stack.get(S.label.layer, t), base, None)) == 1)].sum())
                   / core_area for t in use]
            qc["core_detected"] = det
            prev = pd.Series(det).shift(1).rolling(3, min_periods=1).median()
            qc["core_before"] = prev.values
            qc["passed"] = ~((qc["core_detected"] < 0.5) & (qc["core_detected"] < 0.5 * qc["core_before"]))
            nfail = int((~qc["passed"]).sum())
            say(f"Quality control: core water {core_area:,.2f} km2 (water on >= 90% of the first {n_ref} dates); "
                f"{nfail} date(s) where it suddenly disappears are dropped.")
        else:
            say("Quality control skipped: no permanent water body to use as a reference.")
    kept = qc.loc[qc["passed"], "t"].tolist()
    if len(kept) < 6:
        raise KitStop("Too few observations for the time-series task.",
                      [f"{len(kept)} observations remain after filtering."],
                      ["Download a longer date range."])

    # ------------------------------------------------------------- region
    R: Region = analysis_region(S, use=kept, water_fn=S.water)
    region = R.mask
    region_area = float(A[region].sum())
    say(f"Measurement region: {region_area:,.2f} km2 ({R.note}).")

    obs = table.loc[kept, ["date", "track", "direction"]].reset_index(drop=True)
    obs.insert(0, "t", kept)
    N = len(obs)
    obs["gap_days"] = obs["date"].diff().dt.total_seconds() / 86400
    obs["month"] = obs["date"].dt.month
    tracks = obs["track"].values
    obs["same_track_pos"] = [next((j for j in range(i - 1, -1, -1) if tracks[j] == tracks[i]), max(i - 1, 0))
                             for i in range(N)]

    # ------------------------------------------------------------- targets and split
    lk = cfg.get("ts.lookbacks")
    lookbacks = _auto_lookbacks(N) if lk == "auto" else sorted({int(x) for x in lk})
    if lk == "auto":
        cfg.resolve_auto("ts.lookbacks", lookbacks, f"{N} observations (keep most dates as targets)")
    Lmax = max(lookbacks)
    tpos = np.arange(max(Lmax, 2), N)
    try:
        tr, va, te = chrono_split(tpos, float(cfg.get("ts.train_frac")), float(cfg.get("ts.val_frac")),
                                  min_train=8, min_each=2)
    except ValueError as exc:
        raise KitStop("The series is too short to split into train, validation and test.", [str(exc)],
                      ["Download a longer date range, or lower [ts] lookbacks."]) from None
    obs["split"] = "history"
    obs.loc[tr, "split"], obs.loc[va, "split"], obs.loc[te, "split"] = "train", "val", "test"
    val_start = obs.at[int(va[0]), "date"]

    # ------------------------------------------------------------- per-track thresholds
    thresholds, calib = {}, pd.DataFrame()
    ref_track = None
    spec = S.label
    trk = sorted(set(obs["track"]) - {"unknown"})
    if is_sar and cfg.get("label.calibrate_tracks") and len(trk) >= 2:
        ref = cfg.get("ts.reference_track")
        if ref == "auto" or ref not in trk:
            cnt = obs.loc[obs["split"].isin(["history", "train"]), "track"].value_counts()
            cov = table.loc[kept].groupby("track")["cov_land"].median()
            ref = max(trk, key=lambda x: (cnt.get(x, 0), cov.get(x, 0)))
            cfg.resolve_auto("ts.reference_track", ref, "track with the most training observations")
        sub = table.loc[kept]
        ref_track = ref
        thresholds, calib = calibrate_tracks(S.stack, spec.layer, sub, region, A, spec.threshold, ref, val_start)
        spec = LabelSpec(spec.source, spec.method, spec.threshold, thresholds, spec.modis_min_fraction)
        S.label = spec
        no_pairs = calib.loc[calib["pairs"] == 0, "track"].tolist() if len(calib) else []
        say(f"Water threshold per track (reference {ref}; others calibrated on training pairs at most 2 days "
            "apart): " + ", ".join(f"{k} {v:.2f} dB" for k, v in thresholds.items()))
        if no_pairs:
            say("  No pair of observations at most 2 days apart for " + ", ".join(no_pairs)
                + ": the reference threshold is kept for them.")
    obs["threshold"] = [spec.threshold_for(x) for x in obs["track"]] if spec.is_sar else np.nan

    # ------------------------------------------------------------- blocks
    bp = cfg.get("ts.block_px")
    block_px = _auto_block_px(region, S.grid.pixel_km()) if bp == "auto" else int(bp)
    if bp == "auto":
        cfg.resolve_auto("ts.block_px", block_px, f"about 6 km blocks ({block_px * S.grid.pixel_km():.1f} km)")
    bid, barea = _blocks(region, block_px, A)
    nb = len(barea)
    ireg = bid[region]
    a_reg = A[region]

    # ------------------------------------------------------------- per-date statistics
    Yb = np.full((N, nb), np.nan)
    Ya = np.full((N, 1), np.nan)
    sig_b = np.full((N, nb, 2), np.nan)
    sig_a = np.full((N, 1, 2), np.nan)
    rows = []
    for i, t in enumerate(kept):
        w = water(S.stack.get(spec.layer, t), spec, obs.at[i, "track"])
        w[~land] = np.nan
        wr = w[region]
        ok = np.isfinite(wr)
        wet_b = np.bincount(ireg, weights=a_reg * (wr == 1), minlength=nb)
        val_b = np.bincount(ireg, weights=a_reg * ok, minlength=nb)
        with np.errstate(invalid="ignore", divide="ignore"):
            Yb[i] = np.where(val_b > 0, wet_b / (val_b if R.scaled else barea), np.nan)
        Ya[i, 0] = (wet_b.sum() / val_b.sum()) if R.scaled else wet_b.sum() / region_area
        r = {}
        if is_sar:
            v = S.stack.get(spec.layer, t)[region]
            okv = np.isfinite(v)
            cnt = np.bincount(ireg[okv], minlength=nb)
            sig_b[i, :, 0] = np.bincount(ireg[okv], weights=v[okv], minlength=nb) / np.maximum(cnt, 1)
            sig_b[i, cnt == 0, 0] = np.nan
            sig_b[i, :, 1] = pd.Series(v[okv]).groupby(ireg[okv]).quantile(0.10).reindex(range(nb)).values
            if okv.any():
                sig_a[i, 0] = [v[okv].mean(), np.percentile(v[okv], 10)]
        for c in ("rf24", "rf72", "rf7d", "rf_daily", "ndvi", "ndwi", "ndwi_age"):
            if S.stack.has(c):
                a = S.stack.get(c, t)[land]
                fin = np.isfinite(a)
                r[c] = float(a[fin].mean()) if fin.any() else np.nan
                if c in ("rf7d", "rf_daily"):
                    r[c + "_max"] = float(a[fin].max()) if fin.any() else np.nan
                if c == "ndwi":
                    r["ndwi_cov"] = float(fin.mean())
        rows.append(r)
    ex = pd.DataFrame(rows, index=obs.index)
    obs["y_total"] = Ya[:, 0] * region_area
    obs = pd.concat([obs, ex], axis=1)

    # ------------------------------------------------------------- features
    gap = obs["gap_days"].fillna(obs["gap_days"].median() if N > 1 else 0)
    desc = (obs["direction"] == "descending").astype(float).where(obs["direction"] != "unknown")
    rain = next((c for c in RAIN_PRIORITY if c in obs and obs[c].notna().any()), None)
    step_date = pd.DataFrame(index=obs.index)
    if rain:
        step_date["rain"] = obs[rain]
    if "ndwi" in obs:
        step_date["ndwi"] = obs["ndwi"].where(obs["ndwi_cov"] >= 0.1)
        step_date["ndwi_valid"] = (obs["ndwi_cov"] >= 0.5).astype(float)
    step_date["gap"] = gap
    if desc.notna().any() and desc.nunique() > 1:
        step_date["desc"] = desc

    tfr = pd.DataFrame(index=obs.index)
    tfr["gap"] = gap
    if "desc" in step_date:
        tfr["desc"] = desc
    doy = obs["date"].dt.day_of_year
    tfr["doy_sin"], tfr["doy_cos"] = np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25)
    exog = bool(cfg.get("ts.target_date_exog"))
    if exog:
        for c in ("rf24", "rf72", "rf7d", "rf_daily", "rf7d_max", "rf_daily_max"):
            if c in obs and obs[c].notna().any():
                tfr[c] = obs[c]
        if rain:
            tfr["rf_35d"] = obs.set_index("date")[rain].rolling("35D").mean().values
            tfr["rain_between"] = obs[rain] * np.minimum(gap, 7) / 7
        if "ndwi" in obs:
            tfr["ndwi"] = obs["ndwi"].where(obs["ndwi_cov"] >= 0.1)
            tfr["ndwi_cov"] = obs["ndwi_cov"]
            tfr["ndwi_valid"] = (obs["ndwi_cov"] >= 0.5).astype(float)
        if "ndvi" in obs:
            tfr["ndvi"] = obs["ndvi"]
        if "ndwi_age" in obs:
            tfr["ndwi_age"] = obs["ndwi_age"]
    tfr = tfr.loc[:, tfr.notna().any()]

    def steps(Y, sig):
        parts = [Y[..., None]]
        names = ["y_frac"]
        if is_sar:
            parts.append(sig)
            names += ["sig_mean", "sig_p10"]
        sd = np.repeat(step_date.values[:, None, :], Y.shape[1], axis=1)
        return np.concatenate(parts + [sd], axis=2).astype(np.float32), names + list(step_date.columns)

    step_a, step_names = steps(Ya, sig_a)
    Y = {"aoi": Ya}
    step = {"aoi": step_a}
    if nb > 1 and not R.scaled:
        Y["block"] = Yb
        step["block"], _ = steps(Yb, sig_b)

    T = TSData(obs=obs, region=region, region_note=R.note, scaled=R.scaled, region_area=region_area,
               thresholds=thresholds, calibration=calib, qc=qc, lookbacks=lookbacks, Lmax=Lmax, tpos=tpos,
               idx_train=np.asarray(tr), idx_val=np.asarray(va), idx_test=np.asarray(te), block_px=block_px,
               block_id=bid, block_area=barea, Y=Y, step=step, step_names=step_names,
               target_names=list(tfr.columns), target_frame=tfr)
    if exog:
        T.notes.append("Target-date rain and MODIS are used as inputs ([ts] target_date_exog = true). GPM windows "
                       "can end a few hours after the Sentinel-1 pass, so this is a nowcast-like setting; set it to "
                       "false for a strict forecast.")
    if R.scaled:
        T.notes.append("Cloud-limited labels: only the whole-area strategy is used.")
    T.key = key
    T.reference_track = ref_track
    say(f"Observations kept {N}; targets {len(tpos)} (train {len(tr)}, validation {len(va)}, test {len(te)}); "
        f"lookbacks {lookbacks}; {nb} block(s) of {block_px} px.")
    return T


# =========================================================================== strategy and cache

def choose_strategy(T: TSData, seed: int = 42, verbose: bool = True) -> str:
    """AOI series vs block series, compared on validation MAE (km2) with a
    default Random Forest (the Wajo study also tried an LSTM; one model keeps
    this step quick and needs no PyTorch)."""
    if len(T.Y) == 1:
        T.strategy = "aoi"
        T.strategy_table = pd.DataFrame([{"strategy": "aoi", "note": "only strategy available"}])
        return T.strategy
    from sklearn.ensemble import RandomForestRegressor
    rows = []
    L = T.lookbacks[len(T.lookbacks) // 2]
    for s in T.Y:
        ds = T.dataset(s, L)
        rf = RandomForestRegressor(n_estimators=200, min_samples_leaf=2, max_features=0.5, n_jobs=-1, random_state=seed)
        rf.fit(ds["tab"][ds["m_tr"]], ds["y"][ds["m_tr"]], sample_weight=ds["w"][ds["m_tr"]])
        rows.append({"strategy": s, "train samples": int(ds["m_tr"].sum()),
                     "val MAE (km2)": T.mae_total(rf.predict(ds["tab"][ds["m_va"]]), ds, ds["m_va"])})
    t = pd.DataFrame(rows)
    T.strategy = str(t.loc[t["val MAE (km2)"].idxmin(), "strategy"])
    T.strategy_table = t
    if verbose:
        print(f"Strategy: {T.strategy} (lower validation MAE with a default Random Forest, lookback {L}).")
    return T.strategy


def _cache_path(S):
    return S.cfg.cache_dir() / f"ts_{_key(S)}.pkl"


def get(S, rebuild: bool = False, verbose: bool = True) -> TSData:
    """Prepared time-series data: loaded from the cache written by
    ts_02_prepare when the settings are unchanged, rebuilt otherwise."""
    p = _cache_path(S)
    if p.exists() and not rebuild:
        try:
            with open(p, "rb") as f:
                T = pickle.load(f)
            if T.thresholds:
                S.label = LabelSpec(S.label.source, S.label.method, S.label.threshold, T.thresholds,
                                    S.label.modis_min_fraction)
            S.cfg.resolve_auto("ts.lookbacks", T.lookbacks, "from the prepared data")
            S.cfg.resolve_auto("ts.block_px", T.block_px, "from the prepared data")
            if T.reference_track:
                S.cfg.resolve_auto("ts.reference_track", T.reference_track, "from the prepared data")
            if verbose:
                summary(T)
            return T
        except Exception:
            pass
    T = build(S, verbose=verbose)
    want = S.cfg.get("ts.strategy")
    if want in ("aoi", "block") and want in T.Y:
        T.strategy = want
    else:
        choose_strategy(T, int(S.cfg.get("run.seed")), verbose)
    T._ds = {}
    try:
        with open(p, "wb") as f:
            pickle.dump(T, f)
    except OSError:
        pass
    return T


def summary(T: TSData) -> None:
    print(f"Time-series data: {len(T.obs)} observations, {len(T.tpos)} targets "
          f"(train {len(T.idx_train)}, validation {len(T.idx_val)}, test {len(T.idx_test)}), "
          f"strategy {T.strategy}, lookbacks {T.lookbacks}.")
    for n in T.notes:
        print("  note:", n)
