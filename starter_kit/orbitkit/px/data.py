"""Pixel-map task: which pixels will be water at the next observation?

Following the Jabodetabek study. Scene k is predicted from what was known
before it (the previous scenes' water maps and backscatter) and the non-SAR
data of scene k itself (rain, MODIS). The Sentinel-1 image of scene k is never
an input.

- Tabular models (persistence, Random Forest) see one row of features per
  pixel: previous water (gaps filled with the historical frequency), its
  neighbourhood mean, the historical water frequency up to k-1, previous
  backscatter, rain and its change, MODIS NDVI/NDWI, distance to the coast,
  days since the previous scene.
- Sequence models (ContextCNN, Transformer) see ``seq_len`` frames of maps
  (k-seq_len+1 .. k); on frame k the SAR channels are blanked.

Scenes are split in time order into train / validation / test. Every
statistic (normalisation, class weight, permanent-water mask) comes from the
training scenes. All models are validated on the same fixed pool of pixels.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
import pandas as pd

from ..nb import KitStop
from ..split import chrono_split

RAIN = ("rf24", "rf72", "rf7d", "rf_daily")


def nan_uniform(a: np.ndarray, size: int) -> np.ndarray:
    """Mean over a size x size window ignoring NaN."""
    from scipy.ndimage import uniform_filter
    v = np.nan_to_num(a, nan=0.0).astype(np.float32)
    m = np.isfinite(a).astype(np.float32)
    num = uniform_filter(v, size, mode="nearest")
    den = uniform_filter(m, size, mode="nearest")
    return np.where(den > 1e-6, num / np.maximum(den, 1e-6), np.nan).astype(np.float32)


def auto_patch(shape) -> int:
    side = min(shape)
    return int(min(64, 2 ** int(math.floor(math.log2(max(side, 1))))))


class PXData:
    def __init__(self, S, verbose: bool = True):
        say = print if verbose else (lambda *a, **k: None)
        cfg = S.cfg
        self.S = S
        self.grid = S.grid
        self.H, self.W = S.grid.shape
        self.land = S.land.land
        self.px_area = S.px_area
        self.is_sar = S.label.is_sar
        self.seed = int(cfg.get("run.seed"))
        use = list(map(int, S.use))
        if len(use) < 4:
            raise KitStop("Too few observations for the pixel-map task.", [f"{len(use)} usable scenes."],
                          ["Download a longer date range."])
        self.t = np.array(use)
        self.dates = pd.DatetimeIndex(S.table.loc[use, "date"].values)
        self.tracks = S.table.loc[use, "track"].values
        N = self.N = len(use)
        gaps = np.diff(self.dates.values).astype("timedelta64[s]").astype(float) / 86400
        self.gap = np.concatenate([[np.median(gaps) if len(gaps) else 0.0], gaps]).astype(np.float32)

        # ------------------------------------------------------------- labels and history
        self.water = np.empty((N, self.H, self.W), np.float16)
        for k, t in enumerate(use):
            self.water[k] = S.water(t)
        self.hist = np.full((N, self.H, self.W), np.nan, np.float16)
        cw = np.zeros((self.H, self.W), np.float32)
        cn = np.zeros((self.H, self.W), np.float32)
        for k in range(N):
            if k:
                self.hist[k] = np.where(cn > 0, cw / np.maximum(cn, 1), np.nan)
            w = self.water[k].astype(np.float32)
            v = np.isfinite(w)
            cw[v] += w[v]
            cn[v] += 1

        # ------------------------------------------------------------- split by target scene
        targets = np.arange(1, N)
        try:
            tr, va, te = chrono_split(targets, float(cfg.get("px.train_frac")), float(cfg.get("px.val_frac")),
                                      min_train=2, min_each=1)
        except ValueError as exc:
            raise KitStop("Too few scenes to split into train, validation and test.", [str(exc)],
                          ["Download a longer date range."]) from None
        self.train_k, self.val_k, self.test_k = list(tr), list(va), list(te)
        self.split = {**{k: "train" for k in tr}, **{k: "val" for k in va}, **{k: "test" for k in te}}

        # ------------------------------------------------------------- permanent water (training only)
        perm_t = float(cfg.get("px.perm_thresh"))
        last_train = self.train_k[-1]
        freq_train = self.hist[last_train + 1].astype(np.float32) if last_train + 1 < N else self.hist[last_train]
        self.permanent = self.land & (np.nan_to_num(freq_train) >= perm_t)
        say(f"Scenes {N}: targets {len(targets)} (train {len(tr)}, validation {len(va)}, test {len(te)}). "
            f"Permanent water (water on >= {perm_t:.0%} of training scenes): "
            f"{float(self.px_area[self.permanent].sum()):,.2f} km2.")

        # ------------------------------------------------------------- static layers and features
        self.land_dist = S.land.dist if S.land.dist is not None else None
        self.rain = [c for c in RAIN if S.stack.has(c)]
        self.nbr = int(cfg.get("px.nbr_size"))
        feats = ["prev_water", "prev_water_nbr", "hist_freq"]
        if self.is_sar:
            feats.append("prev_sig")
        feats += self.rain
        if self.rain:
            feats.append("d_rain")
        for c in ("ndvi", "ndwi"):
            if S.stack.has(c):
                feats.append(c)
        if S.stack.has("ndwi"):
            feats.append("ndwi_valid")
        if self.land_dist is not None:
            feats.append("land_dist")
        feats.append("gap_days")
        self.features = feats
        ch = ["water", "water_valid"] + (["sig"] if self.is_sar else []) + self.rain
        ch += [c for c in ("ndvi", "ndwi") if S.stack.has(c)] + (["ndwi_valid"] if S.stack.has("ndwi") else [])
        ch += (["land_dist"] if self.land_dist is not None else []) + ["gap_days", "hist_freq"]
        self.channels = ch
        self.seq_len = int(cfg.get("px.seq_len"))
        p = cfg.get("px.patch")
        self.patch = auto_patch((self.H, self.W)) if p == "auto" else int(p)
        if p == "auto":
            cfg.resolve_auto("px.patch", self.patch, f"{self.H} x {self.W} grid")

        # ------------------------------------------------------------- normalisation (training scenes)
        from ..runtime import preset
        pr = preset(cfg, "px")
        rng = np.random.default_rng(self.seed)
        land_idx = np.flatnonzero(self.land.ravel())
        ks = [self.train_k[i] for i in np.linspace(0, len(self.train_k) - 1,
                                                   min(int(pr["norm_scenes"]), len(self.train_k))).astype(int)]
        samp = {f: [] for f in feats}
        for k in ks:
            cube = self.cube(k)
            idx = rng.choice(land_idx, min(int(pr["norm_samples"]), len(land_idx)), replace=False)
            for f in feats:
                samp[f].append(cube[f].ravel()[idx])
        self.norm = {}
        for f in feats:
            v = np.concatenate(samp[f])
            v = v[np.isfinite(v)]
            sd = float(v.std()) if len(v) else 0.0
            # a constant feature (e.g. regular revisits) keeps scale 1 instead of exploding
            self.norm[f] = (float(v.mean()) if len(v) else 0.0, sd if sd > 1e-3 else 1.0)
        y_tr = np.concatenate([self.target(k)[0][self.target(k)[1]] for k in ks])
        pos = float(y_tr.mean()) if len(y_tr) else 0.5
        self.pos_rate = pos
        self.pos_weight = float(min(20.0, (1 - pos) / max(pos, 1e-6)))

        # ------------------------------------------------------------- fixed validation pool
        n_val = int(pr["val_samples"])
        parts = []
        for k in self.val_k:
            v = np.flatnonzero(self.target(k)[1].ravel())
            parts.append(np.column_stack([np.full(len(v), k), v]))
        pool = np.concatenate(parts) if parts else np.zeros((0, 2), int)
        if len(pool) > n_val:
            pool = pool[np.sort(rng.choice(len(pool), n_val, replace=False))]
        self.val_pool = pool
        self.y_val = np.concatenate([self.target(k)[0].ravel()[pool[pool[:, 0] == k, 1]] for k in self.val_k])
        say(f"Pixel features: {', '.join(feats)}")
        say(f"Sequence channels ({self.seq_len} frames): {', '.join(ch)}; patch {self.patch} px")
        say(f"Water share of training pixels {pos:.1%} (class weight {self.pos_weight:.1f}); validation pool "
            f"{len(self.y_val):,} pixels from {len(self.val_k)} scene(s), identical for every model.")

    # ----------------------------------------------------------------- per scene
    @lru_cache(maxsize=8)
    def target(self, k: int):
        """(y uint8, valid bool) of scene k."""
        w = self.water[k].astype(np.float32)
        valid = self.land & np.isfinite(w)
        return (np.nan_to_num(w) > 0.5).astype(np.uint8), valid

    def layer(self, name: str, k: int) -> np.ndarray:
        return self.S.stack.get(name, int(self.t[k])).astype(np.float32)

    def prev_filled(self, k: int) -> np.ndarray:
        prev = self.water[k - 1].astype(np.float32)
        return np.where(np.isnan(prev), self.hist[k].astype(np.float32), prev)

    def cube(self, k: int) -> dict:
        """Feature maps for target scene k (k >= 1)."""
        prev = self.prev_filled(k)
        c = {"prev_water": prev, "prev_water_nbr": nan_uniform(prev, self.nbr),
             "hist_freq": self.hist[k].astype(np.float32)}
        if self.is_sar:
            c["prev_sig"] = self.layer(self.S.label.layer, k - 1)
        for r in self.rain:
            c[r] = self.layer(r, k)
        if self.rain:
            r = "rf7d" if "rf7d" in self.rain else self.rain[0]
            c["d_rain"] = self.layer(r, k) - self.layer(r, k - 1)
        for m in ("ndvi", "ndwi"):
            if m in self.features:
                c[m] = self.layer(m, k)
        if "ndwi_valid" in self.features:
            c["ndwi_valid"] = np.isfinite(self.layer("ndwi", k)).astype(np.float32)
        if self.land_dist is not None:
            c["land_dist"] = np.asarray(self.land_dist, np.float32)
        c["gap_days"] = np.full((self.H, self.W), self.gap[k], np.float32)
        return c

    def table(self, k: int, n: int | None = None, idx=None):
        """(X, y, idx) for the valid pixels of scene k (optionally n random ones)."""
        y, valid = self.target(k)
        if idx is None:
            idx = np.flatnonzero(valid.ravel())
            if n is not None and n < len(idx):
                idx = np.sort(np.random.default_rng(self.seed + k).choice(idx, n, replace=False))
        cube = self.cube(k)
        X = np.column_stack([cube[f].ravel()[idx] for f in self.features]).astype(np.float32)
        return X, y.ravel()[idx], idx

    def stack_tables(self, ks, n):
        Xs, ys, gs = [], [], []
        for k in ks:
            X, y, _ = self.table(k, n)
            Xs.append(X)
            ys.append(y)
            gs.append(np.full(len(y), k))
        return np.vstack(Xs), np.concatenate(ys), np.concatenate(gs)

    # ----------------------------------------------------------------- sequences
    def _z(self, a: np.ndarray, key: str) -> np.ndarray:
        m, s = self.norm.get(key, (0.0, 1.0))
        return np.nan_to_num((a.astype(np.float32) - m) / s, nan=0.0)

    def frame(self, j: int, hide_sar: bool) -> np.ndarray:
        zero = np.zeros((self.H, self.W), np.float32)
        out = []
        w = self.water[j].astype(np.float32)
        for c in self.channels:
            if c == "water":
                out.append(zero if hide_sar else np.nan_to_num(w))
            elif c == "water_valid":
                out.append(zero if hide_sar else np.isfinite(w).astype(np.float32))
            elif c == "sig":
                out.append(zero if hide_sar else self._z(self.layer(self.S.label.layer, j), "prev_sig"))
            elif c in self.rain or c in ("ndvi", "ndwi"):
                out.append(self._z(self.layer(c, j), c))
            elif c == "ndwi_valid":
                out.append(np.isfinite(self.layer("ndwi", j)).astype(np.float32))
            elif c == "land_dist":
                out.append(self._z(np.asarray(self.land_dist), "land_dist"))
            elif c == "gap_days":
                out.append(np.full((self.H, self.W), (self.gap[j] - self.norm["gap_days"][0]) / self.norm["gap_days"][1],
                                   np.float32))
            elif c == "hist_freq":
                out.append(self._z(self.hist[j], "hist_freq") if j > 0 else zero)
        fr = np.clip(np.stack(out), -20, 20)
        fr[:, ~self.land] = 0
        return fr

    @lru_cache(maxsize=24)
    def seq(self, k: int) -> np.ndarray:
        """(seq_len, channels, H, W) float16 input for target scene k."""
        C = len(self.channels)
        frames = [np.zeros((C, self.H, self.W), np.float32) if j < 0 else self.frame(j, hide_sar=(j == k))
                  for j in range(k - self.seq_len + 1, k + 1)]
        return np.stack(frames).astype(np.float16)

    # ----------------------------------------------------------------- pools
    def pool(self, prob_fn, ks) -> tuple[np.ndarray, np.ndarray]:
        """Probabilities and labels over all valid pixels of scenes ``ks``."""
        ps, ys = [], []
        for k in ks:
            y, v = self.target(k)
            ps.append(prob_fn(k)[v].astype(np.float32))
            ys.append(y[v])
        return np.concatenate(ps), np.concatenate(ys)

    def val_probs(self, prob_fn) -> np.ndarray:
        return np.concatenate([prob_fn(k).ravel()[self.val_pool[self.val_pool[:, 0] == k, 1]] for k in self.val_k])

    def fit_scenes(self, n: int) -> list[int]:
        """``n`` training scenes spread over the training period for the fit diagnosis.

        Only scenes that hold both water and dry land are used when there are
        any: PR-AUC is undefined on a scene without water, and a dry-season run
        of training scenes left the diagnosis table empty ("unknown").
        """
        ks = list(self.train_k)
        mixed = []
        for k in ks:
            y, v = self.target(k)
            pos = int(np.count_nonzero(y[v]))
            if 0 < pos < int(np.count_nonzero(v)):
                mixed.append(k)
        ks = mixed or ks
        return [ks[i] for i in np.linspace(0, len(ks) - 1, min(n, len(ks))).astype(int)]

    def persistence(self, k: int) -> np.ndarray:
        return np.nan_to_num(self.prev_filled(k), nan=0.0).astype(np.float32)


def get(S, verbose: bool = True) -> PXData:
    return PXData(S, verbose=verbose)
