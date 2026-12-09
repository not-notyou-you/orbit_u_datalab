"""Exploratory data analysis that adapts to the data.

Combines the EDA of both research studies (Wajo: area series, tracks,
seasonality, stationarity, autocorrelation, rain lag, frequency classes,
change detection; Jabodetabek: trend and anomalies, class balance, case-study
area). Every section checks what it needs first and, when the data cannot
support it (no rain layer, one track, a series too short for a seasonal
decomposition), prints why it was skipped instead of failing.

Start with ``prepare(S)``: one pass over the used scenes that builds the
inventory table, the common-coverage ("intersection") mask and the water
frequency map that the other sections reuse.
"""

from __future__ import annotations

import math
import warnings

import numpy as np
import pandas as pd

from . import plotting as P

warnings.filterwarnings("ignore", category=RuntimeWarning)


def _display(obj) -> None:
    try:
        from IPython.display import display
        display(obj)
    except ImportError:
        print(obj)


def skip(name: str, why: str) -> None:
    print(f"[skipped] {name}: {why}")


def _plt():
    import matplotlib.pyplot as plt
    return plt


RAIN_COLS = ["rf24", "rf72", "rf7d", "rf_daily"]


# =========================================================================== prepare

def prepare(S, max_loss: float | None = None) -> pd.DataFrame:
    """Inventory of every loaded scene and the shared masks. Stores on S:
    ``inv`` (DataFrame), ``intersection`` (bool map), ``freq`` (% of used
    scenes each pixel is water), ``water_count``/``valid_count``."""
    st, land, A = S.stack, S.land.land, S.px_area
    use = S.use
    lay = S.label.layer
    rows = []
    for t in range(st.T):
        r = {"t": t, "date": S.table.at[t, "date"], "track": S.table.at[t, "track"],
             "direction": S.table.at[t, "direction"], "coverage_class": S.table.at[t, "coverage_class"],
             "cov_land": S.table.at[t, "cov_land"], "use": bool(S.table.at[t, "use"])}
        for c in RAIN_COLS + ["ndwi", "ndvi", "ndwi_age"]:
            if st.has(c):
                a = st.get(c, t)[land]
                r[c] = float(np.nanmean(a)) if np.isfinite(a).any() else np.nan
                if c == "rf7d" or c == "rf_daily":
                    r[c + "_max"] = float(np.nanmax(a)) if np.isfinite(a).any() else np.nan
                if c in ("ndwi", "ndvi"):
                    r[c + "_cov"] = float(np.isfinite(a).mean())
        if S.label.is_sar:
            v = st.get(lay, t)[land]
            v = v[np.isfinite(v)]
            if v.size:
                q = np.percentile(v, [10, 50, 90])
                r.update(sig_mean_db=float(v.mean()), sig_p10_db=float(q[0]), sig_median_db=float(q[1]),
                         sig_p90_db=float(q[2]))
        if r["use"]:
            w = S.water(t)
            ok = np.isfinite(w)
            wet = ok & (w == 1)
            r["area_raw_km2"] = float(A[wet].sum())
            valid_area = float(A[ok].sum())
            r["water_pct_valid"] = 100 * r["area_raw_km2"] / valid_area if valid_area else np.nan
        rows.append(r)
    inv = pd.DataFrame(rows)

    n_use = len(use)
    from .nb import analysis_region, region_area
    R = analysis_region(S)
    inter, how = R.mask, R.note
    S.area_method = R.method
    S.intersection = inter
    S.intersection_note = how
    S.valid_count, S.water_count = R.valid_count, R.water_count
    with np.errstate(invalid="ignore", divide="ignore"):
        S.freq = np.where(R.valid_count > 0, R.water_count / np.maximum(R.valid_count, 1) * 100, np.nan)
    area_inter = float(A[inter].sum())
    S.area_intersection = area_inter
    inv["area_km2"] = np.nan
    for t in use:
        inv.loc[inv["t"] == t, "area_km2"] = region_area(S, R, S.water(t))
    inv["water_pct"] = inv["area_km2"] / area_inter * 100 if area_inter else np.nan
    d = inv[inv["use"]].copy()
    inv.loc[d.index, "gap_days"] = d["date"].diff().dt.total_seconds() / 86400
    inv["month"] = inv["date"].dt.month
    inv["year"] = inv["date"].dt.year
    S.inv = inv
    land_area = float(A[land].sum())
    print(f"Scenes loaded {len(inv)}, used {n_use}. Land area {land_area:,.1f} km2, "
          f"intersection mask {area_inter:,.1f} km2 ({how}).")
    S.save_table(inv, "inventory_all_scenes")
    return inv


def used(S) -> pd.DataFrame:
    return S.inv[S.inv["use"]].reset_index(drop=True)


# =========================================================================== maps

def land_mask(S):
    plt = _plt()
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    import matplotlib.colors as mcolors
    import matplotlib.patches as mpatches
    # 0 sea, 1 land analysed, 2 never observed (not sea), 3 excluded for another reason
    cls = np.where(S.land.land, 1, 3)
    if S.land.sea is not None:
        cls = np.where(S.land.sea & ~S.land.land, 0, cls)
    if S.land.unobserved is not None:
        cls = np.where(S.land.unobserved & ~S.land.land, 2, cls)
    colors = ["#9ec5f0", "#cfe8c4", "#d9d9d9", "#f2c6a0"]
    axes[0].imshow(cls, cmap=mcolors.ListedColormap(colors), vmin=-0.5, vmax=3.5, extent=S.grid.extent(),
                   interpolation="nearest")
    P.map_axes(axes[0], "Land mask", S.grid.geographic)
    labels = ["Sea", "Land (analysed)", "Never observed (no valid data)", "Excluded"]
    handles = [mpatches.Patch(color=colors[k], label=f"{labels[k]} {np.mean(cls == k):.1%}")
               for k in range(4) if (cls == k).any()]
    axes[0].legend(handles=handles, loc="lower left", fontsize=8)
    if S.land.dist is not None:
        P.show_map(axes[1], S.land.dist, S.grid, "Distance to coastline", "YlOrBr", colorbar="m", fig=fig)
    else:
        P.show_map(axes[1], S.water_freq_all * 100, S.grid, "Water frequency (all label-ready scenes)", "Blues",
                   0, 100, colorbar="% of scenes", fig=fig)
    fig.suptitle(S.land.note, fontsize=9)
    plt.tight_layout()
    P.save(fig, "eda_01_land_mask")
    plt.show()


def composition(S):
    plt = _plt()
    inv = S.inv
    fig, axes = plt.subplots(1, 3, figsize=(17, 4.5))
    order = ["full", "slightly cut", "heavily cut"]
    vc = inv["coverage_class"].value_counts().reindex(order).fillna(0)
    axes[0].bar(vc.index, vc.values, color=["#2a78d6", "#eda100", "#9ca3af"])
    axes[0].set_title("Scenes per coverage class")
    tc = inv[inv["track"] != "unknown"]["track"].value_counts()
    if len(tc):
        axes[1].bar(tc.index, tc.values, color=P.PALETTE[:len(tc)])
        axes[1].tick_params(axis="x", rotation=20)
    axes[1].set_title("Scenes per Sentinel-1 track" if len(tc) else "No Sentinel-1 track information")
    tb = pd.crosstab(inv["year"], inv["month"]).reindex(columns=range(1, 13), fill_value=0)
    im = axes[2].imshow(tb.values, cmap="Blues", aspect="auto")
    axes[2].set_xticks(range(12), P.MONTHS)
    axes[2].set_yticks(range(len(tb)), tb.index)
    for (i, j), v in np.ndenumerate(tb.values):
        axes[2].text(j, i, v, ha="center", va="center", fontsize=8,
                     color="white" if v > tb.values.max() * 0.6 else P.DARK)
    axes[2].set_title("Scenes per year and month")
    axes[2].grid(False)
    fig.colorbar(im, ax=axes[2], fraction=0.046)
    plt.tight_layout()
    P.save(fig, "eda_02_composition")
    plt.show()
    t = inv.groupby(["track", "coverage_class"]).size().unstack(fill_value=0)
    t["used"] = inv.groupby("track")["use"].sum()
    _display(t)


def coverage_maps(S):
    plt = _plt()
    inv = S.inv
    classes = [c for c in ["full", "slightly cut", "heavily cut"] if (inv["coverage_class"] == c).any()]
    fig, axes = plt.subplots(1, len(classes), figsize=(5.5 * len(classes), 4.8), squeeze=False)
    for ax, c in zip(axes[0], classes):
        ts = inv.loc[inv["coverage_class"] == c, "t"]
        cnt = np.zeros(S.grid.shape, np.float32)
        for t in ts:
            cnt += np.isfinite(S.stack.get(S.label.layer, int(t)))
        m = cnt / max(1, len(ts))
        m[~S.land.land] = np.nan
        P.show_map(ax, m, S.grid, f"{c} ({len(ts)} scenes)", "Blues", 0, 1)
    fig.suptitle("Share of scenes with a valid label value, per coverage class", fontweight="bold")
    plt.tight_layout()
    P.save(fig, "eda_03_coverage_maps")
    plt.show()


# =========================================================================== series

def area_series(S):
    plt = _plt()
    u = used(S)
    rain = [c for c in ("rf7d", "rf_daily") if c in u and u[c].notna().any()]
    n = 2 + bool(rain)
    fig, axes = plt.subplots(n, 1, figsize=(15, 3.4 * n), sharex=True)
    axes = np.atleast_1d(axes)
    a = axes[0]
    a.plot(u["date"], u["area_km2"], color="#c9c7c0", lw=1, zorder=1)
    colors = P.color_cycle(sorted(u["track"].unique()))
    for tr, g in u.groupby("track"):
        a.scatter(g["date"], g["area_km2"], s=24, color=colors[tr], label=tr, zorder=2, edgecolor="white", lw=0.4)
    a.set_title("Flooded area per observation (intersection mask)")
    a.set_ylabel("km2")
    a.legend(ncol=4, loc="upper left")
    i = 1
    if rain:
        r = rain[0]
        axes[i].bar(u["date"], u[r], width=3, color=P.RAIN, label=r)
        if "rf24" in u and r != "rf24":
            axes[i].plot(u["date"], u["rf24"], color="#e87ba4", lw=1.2, label="rf24")
        axes[i].set_title("Rain, AOI mean (GPM)")
        axes[i].set_ylabel("mm")
        axes[i].legend(loc="upper left")
        i += 1
    if "sig_mean_db" in u:
        axes[i].plot(u["date"], u["sig_mean_db"], color="#1baf7a")
        axes[i].set_title("Mean backscatter on land")
        axes[i].set_ylabel("dB")
    else:
        axes[i].plot(u["date"], u["water_pct"], color="#1baf7a")
        axes[i].set_title("Water share of the intersection mask")
        axes[i].set_ylabel("%")
    axes[-1].set_xlabel("Date")
    plt.tight_layout()
    P.save(fig, "eda_04_area_series")
    plt.show()
    if not rain:
        skip("rain panel", "this series has no GPM layer")


def descriptive(S) -> pd.DataFrame:
    u = used(S)
    cols = [c for c in ["area_km2", "water_pct", "sig_mean_db", "sig_median_db", *RAIN_COLS, "rf7d_max",
                        "ndvi", "ndwi", "ndwi_cov", "ndwi_age", "cov_land", "gap_days"] if c in u]
    d = u[cols].describe().T
    d["skew"] = u[cols].skew()
    d["kurtosis"] = u[cols].kurt()
    d["missing_%"] = u[cols].isna().mean() * 100
    S.save_table(d, "descriptive", index=True)
    _display(d.round(3))
    return d


def distribution(S):
    plt = _plt()
    y = used(S)["area_km2"].dropna()
    if len(y) < 4:
        return skip("distribution", "fewer than 4 used scenes")
    q1, q3 = y.quantile([0.25, 0.75])
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.2), gridspec_kw={"width_ratios": [2, 1]})
    axes[0].hist(y, bins=min(30, max(5, len(y) // 3)), color=P.PRIMARY, edgecolor="white")
    axes[0].axvline(y.mean(), color="#e34948", ls="--", label=f"mean {y.mean():.1f}")
    axes[0].axvline(y.median(), color=P.DARK, ls=":", label=f"median {y.median():.1f}")
    axes[0].set_title("Flooded area distribution")
    axes[0].set_xlabel("km2")
    axes[0].legend()
    axes[1].boxplot(y, widths=0.5)
    axes[1].set_title("Boxplot")
    plt.tight_layout()
    P.save(fig, "eda_05_distribution")
    plt.show()
    out = used(S)[(used(S)["area_km2"] < lo) | (used(S)["area_km2"] > hi)]
    print(f"IQR bounds [{lo:.2f}, {hi:.2f}] km2; {len(out)} outlier scene(s). Outliers can be real floods: "
          "check them against rain and track before removing anything.")
    if len(out):
        _display(out[["date", "track", "area_km2", *[c for c in ("rf7d", "sig_mean_db") if c in out]]].round(
            {"area_km2": 2, "rf7d": 2, "sig_mean_db": 2}))


def trend_anomalies(S, window: int = 5, z: float = 2.5):
    plt = _plt()
    from scipy.stats import linregress, spearmanr
    u = used(S).dropna(subset=["area_km2"])
    if len(u) < 6:
        return skip("trend and anomalies", "fewer than 6 used scenes")
    ts = u.set_index("date")["area_km2"]
    years = (ts.index - ts.index[0]).days.values / 365.25
    lr = linregress(years, ts.values)
    rho, p_rho = spearmanr(years, ts.values)
    med = ts.rolling(window, center=True, min_periods=1).median()
    res = ts - med
    mad = np.median(np.abs(res - res.median())) * 1.4826
    rz = res / max(mad, 1e-9)
    anom = rz.abs() > z
    fig, ax = plt.subplots(figsize=(15, 4.5))
    ax.plot(ts.index, ts.values, "o-", ms=3, color=P.PRIMARY, lw=1, label="Flooded area")
    ax.plot(ts.index, med.values, color=P.DARK, lw=2, label=f"Rolling median ({window})")
    ax.plot(ts.index, lr.intercept + lr.slope * years, "--", color="#e34948",
            label=f"Linear trend {lr.slope:+.2f} km2/yr (p={lr.pvalue:.3f})")
    ax.scatter(ts.index[anom], ts.values[anom], s=140, facecolors="none", edgecolors="#e34948", lw=2,
               label=f"Anomaly |robust z| > {z}")
    ax.set_ylabel("km2")
    ax.set_title("Trend and anomalies")
    ax.legend(fontsize=8)
    plt.tight_layout()
    P.save(fig, "eda_06_trend_anomalies")
    plt.show()
    S.trend = {"slope_km2_per_year": lr.slope, "p": lr.pvalue, "spearman_rho": rho, "spearman_p": p_rho,
               "n_anomalies": int(anom.sum())}
    print(f"Trend {lr.slope:+.3f} km2/yr (p={lr.pvalue:.4f}); Spearman vs time rho={rho:+.3f} (p={p_rho:.4f}); "
          f"{int(anom.sum())} anomalous scene(s).")


def seasonality(S):
    plt = _plt()
    from scipy import stats
    u = used(S).dropna(subset=["area_km2"])
    months = u["month"].nunique()
    if months < 3:
        return skip("seasonality", f"only {months} calendar month(s) observed")
    rain = next((c for c in ("rf7d", "rf_daily") if c in u and u[c].notna().any()), None)
    clim = u.groupby("month")["area_km2"].agg(["mean", "std", "count"]).reindex(range(1, 13))
    wet = []
    if rain:
        mr = u.groupby("month")[rain].mean().reindex(range(1, 13))
        wet = sorted(mr[mr > mr.median()].index.tolist())
    S.wet_months = wet
    fig, axes = plt.subplots(1, 2 + bool(rain), figsize=(6 * (2 + bool(rain)), 4.5))
    colors = ["#2a78d6" if m in wet else "#eda100" for m in range(1, 13)]
    axes[0].bar(P.MONTHS, clim["mean"].fillna(0), yerr=clim["std"].fillna(0), color=colors, capsize=3)
    axes[0].set_title("Mean flooded area per month (+- SD)")
    axes[0].set_ylabel("km2")
    data = [u.loc[u["month"] == m, "area_km2"].values for m in range(1, 13)]
    axes[1].boxplot([d if len(d) else [np.nan] for d in data])
    axes[1].set_xticks(range(1, 13), P.MONTHS)
    axes[1].set_title("Flooded area per month")
    if rain:
        axes[2].bar(P.MONTHS, mr.fillna(0), color=colors)
        axes[2].axhline(mr.median(), color=P.DARK, ls="--", lw=1, label="median of months")
        axes[2].set_title(f"Mean {rain} per month (wet months in blue)")
        axes[2].legend()
    plt.tight_layout()
    P.save(fig, "eda_07_seasonality")
    plt.show()
    S.save_table(clim.reset_index(), "monthly_climatology")
    if wet:
        u["season"] = np.where(u["month"].isin(wet), "wet", "dry")
        a, b = (u.loc[u["season"] == s, "area_km2"] for s in ("wet", "dry"))
        if len(a) > 2 and len(b) > 2:
            mw = stats.mannwhitneyu(a, b, alternative="two-sided")
            S.season_test = {"wet_months": wet, "p": mw.pvalue}
            print(f"Wet months (from GPM, above the median month): {', '.join(P.MONTHS[m - 1] for m in wet)}. "
                  f"Mann-Whitney wet vs dry area: p = {mw.pvalue:.3g}")
    else:
        skip("wet/dry season test", "no rain layer to define the seasons from")


def decomposition(S):
    plt = _plt()
    u = used(S).dropna(subset=["area_km2"])
    if len(u) < 8:
        return skip("seasonal decomposition", "fewer than 8 used scenes")
    from statsmodels.tsa.seasonal import seasonal_decompose
    weekly = u.set_index("date")["area_km2"].resample("7D").mean().interpolate("time")
    period = 52 if len(weekly) >= 104 else max(2, len(weekly) // 2)
    if len(weekly) < 2 * period or len(weekly) < 8:
        return skip("seasonal decomposition", f"{len(weekly)} weekly points; need two full cycles")
    dec = seasonal_decompose(weekly, model="additive", period=period, extrapolate_trend=1)
    fig, axes = plt.subplots(4, 1, figsize=(14, 9), sharex=True)
    for ax, (comp, lab) in zip(axes, [(dec.observed, "Observed (weekly)"), (dec.trend, "Trend"),
                                      (dec.seasonal, f"Seasonal (period {period} weeks)"), (dec.resid, "Residual")]):
        ax.plot(comp.index, comp.values, color=P.PRIMARY)
        ax.set_title(lab)
    plt.tight_layout()
    P.save(fig, "eda_08_decomposition")
    plt.show()
    vr = np.nanvar(dec.resid)
    S.seasonal_strength = max(0, 1 - vr / np.nanvar(dec.seasonal + dec.resid))
    S.trend_strength = max(0, 1 - vr / np.nanvar(dec.trend + dec.resid))
    note = "" if period == 52 else " (period shorter than a year: the series is too short for an annual cycle)"
    print(f"Seasonal strength {S.seasonal_strength:.2f}, trend strength {S.trend_strength:.2f} (0 weak, 1 strong){note}")


def stationarity(S) -> pd.DataFrame | None:
    u = used(S).dropna(subset=["area_km2"])
    if len(u) < 10:
        return skip("stationarity tests", "fewer than 10 used scenes")
    from statsmodels.tsa.stattools import adfuller, kpss

    warnings.simplefilter("ignore", FutureWarning)

    def test(x, name):
        x = pd.Series(x).dropna().values
        if len(x) < 10 or np.nanstd(x) == 0:
            return None
        adf = adfuller(x, autolag="AIC")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            kp = kpss(x, regression="c", nlags="auto")
        a_st, k_st = adf[1] < 0.05, kp[1] >= 0.05
        c = ("stationary" if a_st and k_st else "non-stationary" if not a_st and not k_st
             else "trend-stationary / needs differencing" if not a_st else "difference-stationary (ambiguous)")
        return {"series": name, "n": len(x), "ADF stat": adf[0], "ADF p": adf[1], "KPSS stat": kp[0],
                "KPSS p": kp[1], "conclusion": c}
    y = u["area_km2"]
    rows = [test(y, "area per observation"), test(y.diff(), "differenced area")]
    for c in ("rf7d", "rf_daily"):
        if c in u and u[c].notna().sum() >= 10:
            rows.append(test(u[c], c))
    rows = [r for r in rows if r]
    if not rows:
        return skip("stationarity tests", "the series is constant")
    t = pd.DataFrame(rows)
    S.stationarity = t
    S.save_table(t, "stationarity")
    _display(t.round(4))
    return t


def autocorrelation(S):
    plt = _plt()
    u = used(S).dropna(subset=["area_km2"])
    if len(u) < 12:
        return skip("ACF/PACF", "fewer than 12 used scenes")
    from statsmodels.tsa.stattools import acf, pacf
    x = u["area_km2"].values
    nl = min(20, len(x) // 2 - 1)
    a, p = acf(x, nlags=nl), pacf(x, nlags=nl, method="ywm")
    ci = 1.96 / np.sqrt(len(x))
    fig, axes = plt.subplots(1, 2, figsize=(14, 4))
    for ax, v, t in ((axes[0], a, "ACF"), (axes[1], p, "PACF")):
        lags = np.arange(len(v))
        ax.vlines(lags[1:], 0, v[1:], color=P.PRIMARY, lw=2)
        ax.axhspan(-ci, ci, color=P.GREY, alpha=0.25, label="95% band")
        ax.axhline(0, color="#6b7280", lw=0.8)
        ax.set_title(f"{t} of flooded area (lag = observations)")
        ax.legend()
    plt.tight_layout()
    P.save(fig, "eda_09_acf_pacf")
    plt.show()
    sig = [k for k in range(1, min(11, len(p))) if abs(p[k]) > ci]
    S.lookback_hint = max(sig) if sig else 3
    gap = u["date"].diff().dt.days.median()
    print(f"Significant PACF lags (1-10): {sig or 'none'}. Suggested lookback: {S.lookback_hint} observations "
          f"(~{S.lookback_hint * gap:.0f} days at a median gap of {gap:.1f} days). The time-series task tunes it.")


def rain_relation(S):
    plt = _plt()
    from scipy import stats
    u = used(S).dropna(subset=["area_km2"])
    rains = [c for c in RAIN_COLS if c in u and u[c].notna().sum() >= 5]
    if not rains:
        return skip("rain vs flooded area", "no rain layer, or fewer than 5 scenes with rain")
    fig, axes = plt.subplots(1, len(rains), figsize=(5.5 * len(rains), 4.3), squeeze=False)
    rows = []
    for ax, c in zip(axes[0], rains):
        d = u[[c, "area_km2"]].dropna()
        r, pr = stats.pearsonr(d[c], d["area_km2"]) if d[c].std() > 0 else (np.nan, np.nan)
        rs, ps = stats.spearmanr(d[c], d["area_km2"]) if d[c].std() > 0 else (np.nan, np.nan)
        rows.append({"rain": c, "pearson_r": r, "pearson_p": pr, "spearman_rho": rs, "spearman_p": ps, "n": len(d)})
        ax.scatter(d[c], d["area_km2"], s=20, color=P.PRIMARY, alpha=0.75)
        ax.set_title(f"{c}: r={r:.2f}, rho={rs:.2f}")
        ax.set_xlabel("mm")
        ax.set_ylabel("km2")
    plt.tight_layout()
    P.save(fig, "eda_10_rain_scatter")
    plt.show()
    t = pd.DataFrame(rows)
    _display(t.round(4))
    S.rain_corr = t
    key = "rf7d" if "rf7d" in rains else rains[0]
    weekly = u.set_index("date")[["area_km2", key]].resample("7D").mean().interpolate("time")
    if len(weekly) < 12:
        return skip("rain lag (cross-correlation)", "fewer than 12 weekly points")
    lag_rows = []
    for k in range(0, 9):
        d = pd.concat([weekly["area_km2"], weekly[key].shift(k)], axis=1).dropna()
        if len(d) > 5 and d.iloc[:, 1].std() > 0:
            lag_rows.append({"lag_weeks": k, "r": stats.pearsonr(d.iloc[:, 1], d.iloc[:, 0])[0]})
    lag = pd.DataFrame(lag_rows)
    if len(lag):
        S.rain_lag_weeks = int(lag.loc[lag["r"].idxmax(), "lag_weeks"])
        print(f"Strongest response of flooded area to {key}: {S.rain_lag_weeks} week(s) lag "
              f"(r = {lag['r'].max():.2f}).")
        _display(lag.round(3).T)


def feature_correlation(S):
    plt = _plt()
    u = used(S)
    cols = [c for c in ["area_km2", "sig_mean_db", "sig_median_db", "sig_p10_db", "sig_p90_db", *RAIN_COLS,
                        "rf7d_max", "ndvi", "ndwi", "ndwi_cov", "gap_days"] if c in u and u[c].notna().sum() > 3
            and u[c].std() > 0]
    if "area_km2" not in cols or len(cols) < 3:
        return skip("feature correlation", "fewer than 3 varying variables")
    f = u[cols].copy()
    f["area_lag1"] = u["area_km2"].shift(1)
    doy = u["date"].dt.day_of_year
    f["doy_sin"], f["doy_cos"] = np.sin(2 * np.pi * doy / 365.25), np.cos(2 * np.pi * doy / 365.25)
    c = f.corr(method="spearman")
    fig, ax = plt.subplots(figsize=(0.7 * len(c) + 3, 0.6 * len(c) + 2))
    im = ax.imshow(c.values, cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(len(c)), c.columns, rotation=60, ha="right")
    ax.set_yticks(range(len(c)), c.columns)
    for (i, j), v in np.ndenumerate(c.values):
        if np.isfinite(v):
            ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=7, color="white" if abs(v) > 0.6 else P.DARK)
    ax.grid(False)
    ax.set_title("Spearman correlation between scene-level variables")
    fig.colorbar(im, ax=ax, fraction=0.046)
    plt.tight_layout()
    P.save(fig, "eda_11_correlation")
    plt.show()
    X = f.drop(columns="area_km2").dropna()
    X = X.loc[:, X.std() > 0]
    if len(X) > X.shape[1] + 2 and X.shape[1] >= 2:
        from statsmodels.stats.outliers_influence import variance_inflation_factor
        Xs = (X - X.mean()) / X.std()
        Xs.insert(0, "const", 1.0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            vif = pd.DataFrame({"feature": Xs.columns[1:],
                                "VIF": [variance_inflation_factor(Xs.values, i) for i in range(1, Xs.shape[1])]})
        S.vif = vif
        _display(vif.sort_values("VIF", ascending=False).round(2))
        print("VIF > 10: strong multicollinearity. Harmless for trees and neural nets; matters for SVR and for "
              "reading feature importance.")


def tracks(S):
    plt = _plt()
    from scipy import stats
    from .labels import otsu
    u = used(S)
    trs = [t for t in u["track"].unique() if t != "unknown" and (u["track"] == t).sum() > 1]
    if len(trs) < 2 or not S.label.is_sar:
        return skip("track comparison", "needs Sentinel-1 labels from at least two tracks")
    inter = np.flatnonzero(S.intersection.ravel())
    rng = np.random.default_rng(42)
    samp = rng.choice(inter, size=min(20000, inter.size), replace=False) if inter.size else inter
    for k in ("sig_mean_db", "area_km2"):
        u[k + "_deseason"] = u[k] - u.groupby("month")[k].transform("mean")
    rows = []
    for tr in trs:
        g = u[u["track"] == tr]
        px = np.concatenate([S.stack.get(S.label.layer, int(t)).ravel()[samp] for t in g["t"]])
        px = px[np.isfinite(px)]
        rows.append({"track": tr, "scenes": len(g), "mean_dB": g["sig_mean_db"].mean(),
                     "mean_dB_deseasoned": g["sig_mean_db_deseason"].mean(), "area_km2": g["area_km2"].mean(),
                     "area_deseasoned": g["area_km2_deseason"].mean(), "otsu_dB": otsu(px),
                     f"water_%_at_{S.label.threshold:g}dB": float((px < S.label.threshold).mean() * 100)})
    t = pd.DataFrame(rows)
    _display(t.round(3))
    S.track_table = t
    kw = []
    for k in ("sig_mean_db", "sig_mean_db_deseason", "area_km2", "area_km2_deseason"):
        groups = [u.loc[u["track"] == tr, k].dropna() for tr in trs]
        groups = [g for g in groups if len(g) > 1]
        if len(groups) >= 2:
            h, p = stats.kruskal(*groups)
            kw.append({"variable": k, "H": h, "p": p, "differs (5%)": p < 0.05})
    S.track_kw = pd.DataFrame(kw)
    _display(S.track_kw.round(4))
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.boxplot([u.loc[u["track"] == tr, "area_km2_deseason"].dropna() for tr in trs])
    ax.set_xticks(range(1, len(trs) + 1), trs, rotation=15)
    ax.set_title("Flooded area without the monthly cycle, per track")
    ax.set_ylabel("km2")
    plt.tight_layout()
    P.save(fig, "eda_12_tracks")
    plt.show()
    print("Different Otsu thresholds or deseasoned areas between tracks mean one fixed dB threshold reads the "
          "tracks differently. The time-series task can calibrate one threshold per track ([label] calibrate_tracks).")


def frequency(S):
    plt = _plt()
    import matplotlib.colors as mcolors
    import matplotlib.patches as mpatches
    f = np.where(S.intersection, S.freq, np.nan)
    cls = np.full(S.grid.shape, np.nan)
    cls[S.intersection] = 0
    cls[S.intersection & (f > 0)] = 1
    cls[S.intersection & (f >= 10)] = 2
    cls[S.intersection & (f >= 90)] = 3
    names = ["never", "rare (<10%)", "seasonal (10-90%)", "permanent (>=90%)"]
    colors = ["#e7e5df", "#bfd6f2", "#5b9be3", "#1c4f96"]
    areas = [float(S.px_area[cls == i].sum()) for i in range(4)]
    S.freq_classes = pd.DataFrame({"class": names, "km2": areas,
                                   "% of mask": np.array(areas) / max(S.area_intersection, 1e-9) * 100})
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.5))
    P.show_map(axes[0], f, S.grid, "Flood frequency (% of used scenes)", "Blues", 0, 100, "%", fig)
    axes[1].imshow(cls, cmap=mcolors.ListedColormap(colors), vmin=-0.5, vmax=3.5, extent=S.grid.extent())
    P.map_axes(axes[1], "Permanent vs seasonal water", S.grid.geographic)
    axes[1].legend(handles=[mpatches.Patch(color=c, label=f"{n} ({a:,.1f} km2)") for c, n, a in zip(colors, names, areas)],
                   loc="lower left", fontsize=8)
    plt.tight_layout()
    P.save(fig, "eda_13_frequency")
    plt.show()
    _display(S.freq_classes.round(2))


def extreme_maps(S):
    plt = _plt()
    u = used(S).dropna(subset=["area_km2"]).sort_values("area_km2").reset_index(drop=True)
    if len(u) < 3:
        return skip("min/median/max maps", "fewer than 3 used scenes")
    pick = {"minimum": u.iloc[0], "median": u.iloc[len(u) // 2], "maximum": u.iloc[-1]}
    fig, axes = plt.subplots(1, 3, figsize=(16, 5))
    for ax, (n, r) in zip(axes, pick.items()):
        w = np.where(S.intersection, S.water(int(r["t"])), np.nan)
        ax.imshow(w, cmap=P.water_cmap(), vmin=0, vmax=1, extent=S.grid.extent())
        P.map_axes(ax, f"{n}: {r['date']:%d %b %Y}\n{r['area_km2']:,.1f} km2, {r['track']}", S.grid.geographic)
    plt.tight_layout()
    P.save(fig, "eda_14_min_median_max")
    plt.show()


def scene_grid(S, max_scenes: int = 60, cols: int = 10):
    plt = _plt()
    u = used(S)
    if len(u) > max_scenes:
        u = u.iloc[np.linspace(0, len(u) - 1, max_scenes).astype(int)]
        print(f"Showing {max_scenes} evenly spaced scenes of {len(used(S))}.")
    rows = math.ceil(len(u) / cols)
    fig, axes = plt.subplots(rows, cols, figsize=(cols * 1.6, rows * 1.9), squeeze=False)
    for a in axes.flat:
        a.axis("off")
    sub = max(1, max(S.grid.shape) // 150)
    for a, (_, r) in zip(axes.flat, u.iterrows()):
        w = np.where(S.intersection, S.water(int(r["t"])), np.nan)[::sub, ::sub]
        a.imshow(w, cmap=P.water_cmap(), vmin=0, vmax=1)
        a.set_title(f"{r['date']:%d-%m-%y}\n{r['area_km2']:.0f} km2", fontsize=7)
    fig.suptitle("Water maps of the used scenes (blue = water)", fontweight="bold")
    plt.tight_layout()
    P.save(fig, "eda_15_scene_grid")
    plt.show()


def scene_detail(S, t: int | None = None):
    plt = _plt()
    u = used(S).dropna(subset=["area_km2"])
    if not len(u):
        return skip("scene detail", "no used scene")
    if t is None:
        t = int(u.loc[u["area_km2"].idxmax(), "t"])
    panels = []
    if S.label.is_sar:
        panels.append((S.layer(S.label.layer, t), "Backscatter (dB)", "gray", (-25, 0)))
    panels.append((S.water(t), f"Water: {S.label.describe()}", P.water_cmap(), (0, 1)))
    for name, title, cmap, rng in (("ndwi", "MODIS NDWI", "RdBu", (-0.6, 0.6)), ("flood_water", "MODIS FLOOD water share", "Blues", (0, 1)),
                                   ("rf7d", "GPM rain 7 days (mm)", "Purples", None), ("rf_daily", "GPM daily rain (mm)", "Purples", None)):
        if S.stack.has(name) and not (name == "flood_water" and S.label.layer == "flood_water"):
            panels.append((S.layer(name, t), title, cmap, rng))
    fig, axes = plt.subplots(1, len(panels), figsize=(5 * len(panels), 4.6), squeeze=False)
    for ax, (arr, title, cmap, rng) in zip(axes[0], panels):
        ok = np.isfinite(arr)
        vmin, vmax = rng if rng else ((np.nanmin(arr), np.nanmax(arr)) if ok.any() else (0, 1))
        P.show_map(ax, arr, S.grid, title, cmap, vmin, vmax)
    fig.suptitle(f"Scene {S.table.at[t, 'date']:%d %B %Y}", fontweight="bold")
    plt.tight_layout()
    P.save(fig, "eda_16_scene_detail")
    plt.show()


def change_detection(S):
    plt = _plt()
    u = used(S)
    if len(u) < 3:
        return skip("change detection", "fewer than 3 used scenes")
    m, A = S.intersection, S.px_area
    rows, maps = [], []
    prev = None
    for _, r in u.iterrows():
        w = S.water(int(r["t"]))
        if prev is not None:
            a0, a1 = prev[1], w
            rows.append({"from": prev[0], "to": r["date"], "gap_days": (r["date"] - prev[0]).days,
                         "new_km2": float(A[m & (a0 == 0) & (a1 == 1)].sum()),
                         "receded_km2": float(A[m & (a0 == 1) & (a1 == 0)].sum()),
                         "persistent_km2": float(A[m & (a0 == 1) & (a1 == 1)].sum())})
        prev = (r["date"], w)
    cd = pd.DataFrame(rows)
    cd["net_km2"] = cd["new_km2"] - cd["receded_km2"]
    S.save_table(cd, "change_detection")
    fig, ax = plt.subplots(figsize=(15, 4.2))
    ax.bar(cd["to"], cd["new_km2"], width=3, color="#eb6834", label="newly flooded")
    ax.bar(cd["to"], -cd["receded_km2"], width=3, color="#1baf7a", label="receded (negative)")
    ax.plot(cd["to"], cd["net_km2"], color=P.DARK, lw=1.2, label="net change")
    ax.axhline(0, color="#6b7280", lw=0.8)
    ax.set_title("Change between consecutive observations")
    ax.set_ylabel("km2")
    ax.legend(loc="upper left")
    plt.tight_layout()
    P.save(fig, "eda_17_change")
    plt.show()
    _display(cd.describe().round(2))


def gaps(S):
    plt = _plt()
    u = used(S)
    g = u["gap_days"].dropna()
    if len(g) < 2:
        return skip("observation gaps", "fewer than 3 used scenes")
    fig, ax = plt.subplots(figsize=(9, 3.6))
    vc = g.round().value_counts().sort_index()
    ax.bar(vc.index, vc.values, color=P.PRIMARY)
    ax.set_title("Days between used observations")
    ax.set_xlabel("days")
    plt.tight_layout()
    P.save(fig, "eda_18_gaps")
    plt.show()
    tr = (u["track"].shift(1).astype(str) + " -> " + u["track"].astype(str)).iloc[1:]
    _display(pd.DataFrame({"transition": tr.values, "gap": g.values}).groupby("transition")["gap"]
             .agg(["size", "mean", "min", "max"]).round(2))


def class_balance(S):
    u = used(S)
    pos = u["water_pct_valid"].dropna()
    if not len(pos):
        return skip("class balance", "no used scene")
    print(f"Water share of valid land pixels per scene: median {pos.median():.2f}%, range {pos.min():.2f}% to "
          f"{pos.max():.2f}%."
          + (" Water pixels are a minority, which is why the pixel-map task scores with PR-AUC, not accuracy."
             if pos.median() < 30 else ""))


def s1_vs_modis(S):
    if not (S.label.is_sar and S.stack.has("flood_water")):
        return skip("Sentinel-1 vs MODIS agreement", "needs both Sentinel-1 labels and MODIS FLOOD")
    rows = []
    for t in S.use:
        a = S.water(t)
        b = S.stack.get("flood_water", int(t))
        ok = np.isfinite(a) & np.isfinite(b) & S.land.land
        if ok.sum() < 50:
            continue
        aw, bw = a[ok] == 1, b[ok] >= 0.5
        inter = (aw & bw).sum()
        union = (aw | bw).sum()
        rows.append({"date": S.table.at[t, "date"], "pixels": int(ok.sum()), "agreement_%": float((aw == bw).mean() * 100),
                     "IoU_water": float(inter / union) if union else np.nan})
    if not rows:
        return skip("Sentinel-1 vs MODIS agreement", "MODIS is cloudy on every used date")
    t = pd.DataFrame(rows)
    S.s1_modis = t
    print(f"Sentinel-1 vs MODIS FLOOD on {len(t)} scenes: median agreement {t['agreement_%'].median():.1f}%, "
          f"median water IoU {t['IoU_water'].median():.2f} (MODIS is 250 m, so some disagreement is expected).")
    _display(t.describe().round(3))


def case_study(S):
    plt = _plt()
    from scipy.ndimage import uniform_filter
    cfg = S.cfg
    pk = S.grid.pixel_km()
    half = max(2, int(round(float(cfg.get("case.radius_km")) / pk)))
    H, W = S.grid.shape
    half = min(half, max(2, min(H, W) // 4))
    lon, lat = cfg.get("case.lon"), cfg.get("case.lat")
    cx, cy = S.grid.center_lonlat()
    lon = cx if lon == "auto" else float(lon)
    lat = cy if lat == "auto" else float(lat)
    r, c = S.grid.rowcol(lon, lat)
    inside = half <= r < H - half and half <= c < W - half
    land_ok = inside and S.land.land[r - half:r + half, c - half:c + half].mean() >= float(cfg.get("case.min_land"))
    name = cfg.get("case.name")
    if not land_ok:
        dyn = np.zeros(S.grid.shape, np.float32)
        f = np.nan_to_num(S.freq / 100.0)
        dyn = f * (1 - f) * S.land.land
        blk = uniform_filter(dyn, 2 * half, mode="constant")
        lb = uniform_filter(S.land.land.astype(np.float32), 2 * half, mode="constant")
        blk[lb < float(cfg.get("case.min_land"))] = -1
        blk[:half, :] = blk[H - half:, :] = -1
        blk[:, :half] = blk[:, W - half:] = -1
        r, c = np.unravel_index(int(np.argmax(blk)), blk.shape)
        print(f"Point ({lon:.4f}, {lat:.4f}) is outside the grid or mostly sea; using the most dynamic window instead.")
        name = "most dynamic area"
    sl = (slice(r - half, r + half), slice(c - half, c + half))
    S.case = {"name": name, "row": int(r), "col": int(c), "half": int(half), "lonlat": S.grid.xy(r, c)}
    rows = []
    for _, u in used(S).iterrows():
        w = S.water(int(u["t"]))[sl]
        ok = np.isfinite(w)
        rows.append({"date": u["date"], "valid_%": ok.mean() * 100,
                     "water_km2": float(S.px_area[sl][ok & (w == 1)].sum())})
    t = pd.DataFrame(rows)
    q = t["water_km2"].quantile(0.9) if len(t) else np.nan
    t["event"] = t["water_km2"] >= q
    fig, axes = plt.subplots(1, 2, figsize=(15, 4.5), gridspec_kw={"width_ratios": [1, 2]})
    P.show_map(axes[0], np.where(S.land.land, S.freq, np.nan)[sl], S.grid, f"{name}: flood frequency (%)", "Blues", 0, 100)
    axes[0].set_xticks([])
    axes[0].set_yticks([])
    axes[1].plot(t["date"], t["water_km2"], "o-", ms=3, color=P.PRIMARY)
    axes[1].scatter(t.loc[t["event"], "date"], t.loc[t["event"], "water_km2"], color="#e34948", zorder=3,
                    label="top 10% scenes")
    axes[1].set_title(f"Flooded area in the case-study window ({2 * half * pk:.1f} km side)")
    axes[1].set_ylabel("km2")
    axes[1].legend()
    plt.tight_layout()
    P.save(fig, "eda_19_case_study")
    plt.show()
    S.save_table(t, "case_study_timeline")


def summary(S) -> pd.DataFrame:
    u = used(S)
    y = u["area_km2"].dropna()
    rows = {
        "Series": S.series.id,
        "Scenes loaded / used": f"{S.stack.T} / {len(u)}",
        "Date range (used)": f"{u['date'].min():%Y-%m-%d} to {u['date'].max():%Y-%m-%d}" if len(u) else "-",
        "Label": S.label.describe(),
        "Land mask": S.land.method,
        "Intersection mask (km2)": f"{S.area_intersection:,.1f}",
        "Flooded area min / median / max (km2)": f"{y.min():.1f} / {y.median():.1f} / {y.max():.1f}" if len(y) else "-",
        "Median gap (days)": f"{u['gap_days'].median():.1f}" if u["gap_days"].notna().any() else "-",
        "Tracks used": ", ".join(sorted(set(u["track"]) - {"unknown"})) or "-",
        "Tracks dropped": ", ".join(S.cfg.get("filter.drop_tracks") or []) or "-",
    }
    for attr, label, fmt in (("trend", "Linear trend (km2/yr, p)", lambda v: f"{v['slope_km2_per_year']:+.2f} (p={v['p']:.3f})"),
                             ("season_test", "Wet vs dry months p", lambda v: f"{v['p']:.3g}"),
                             ("seasonal_strength", "Seasonal strength", lambda v: f"{v:.2f}"),
                             ("lookback_hint", "Suggested lookback (obs)", str),
                             ("rain_lag_weeks", "Rain response lag (weeks)", str)):
        if hasattr(S, attr):
            rows[label] = fmt(getattr(S, attr))
    if hasattr(S, "freq_classes"):
        fc = S.freq_classes
        rows["Permanent / seasonal water (km2)"] = f"{fc.loc[3, 'km2']:.1f} / {fc.loc[2, 'km2']:.1f}"
    t = pd.DataFrame(rows.items(), columns=["aspect", "value"])
    S.save_table(t, "eda_summary")
    _display(t)
    return t
