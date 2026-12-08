# etl/report_analyst.py
"""Laporan untuk DATA ANALYST (`?audience=analyst`).

Fokus: apakah data layak dianalisis, apa arti tiap variabel, statistik
deskriptif, tren, pola musiman, hubungan antar-variabel, outlier, dan
ringkasan prakiraan -- tanpa detail pipeline/tier/storage (itu laporan
engineer).

Setiap metode statistik memakai prosedur baku yang dirujuk di laporan
(Section 10, lihat METHOD_REFERENCES):
  B9  outlier   : modified z-score, |Mz| > 3.5 (Iglewicz & Hoaglin 1993,
                  NIST/SEMATECH e-Handbook §1.3.5.17).
  B10 tren      : Mann-Kendall + Sen's slope, koreksi autokorelasi
                  Hamed & Rao (1998); Kundzewicz & Robson (2000) WMO/TD-1013.
  B11 kelengkapan bulanan: nilai bulanan tidak dihitung bila >= 11 hari
                  hilang atau >= 5 hari hilang berturut-turut (WMO-No. 1203,
                  dikutip lewat dokumentasi WMO CLINO -- sumber sekunder).
  B12 skill prakiraan: 1 - MAE/MAE_naive (etl/report_forecast.py).
Modul ini hanya membaca ReportStats; ia tidak menulis apa pun selain chart.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import mean, median

import numpy as np
from reportlab.lib.units import inch
from reportlab.platypus import CondPageBreak, PageBreak, Paragraph, Spacer
from scipy import stats as sps

from etl import report_forecast as rf
from etl import report_rain_indices as rri
from etl import report_stats as rs
from etl import report_generator as rg

ALPHA = 0.05  # taraf signifikansi konvensional untuk semua uji di laporan ini

MODIFIED_Z_LIMIT = 3.5          # B9
MK_NORMAL_APPROX_MIN_N = 10     # Gilbert (1987): pendekatan normal S untuk n > 10
B11_MAX_MISSING = 10            # >= 11 hari hilang -> tidak lengkap
B11_MAX_CONSECUTIVE = 4         # >= 5 hari berturut-turut hilang -> tidak lengkap
MODIS_VALID_MIN = 0.5           # aturan yang sama dengan rf.observations()
LAG_MAX_DAYS = 7                # = jendela akumulasi terpanjang pipeline (RAIN_7D)

METHOD_REFERENCES = [
    ("B9", "Iglewicz, B. & Hoaglin, D. (1993) How to Detect and Handle Outliers, ASQC; as given in "
           "NIST/SEMATECH e-Handbook of Statistical Methods §1.3.5.17: Mz = 0.6745(xᵢ − x̃)/MAD, |Mz| > 3.5."),
    ("B10", "Mann (1945), Kendall (1975) trend test; Sen (1968) slope estimator; Hamed, K.H. & Rao, A.R. (1998) "
            "J. Hydrology 204:182–196 (modified MK for autocorrelated data); Kundzewicz & Robson (2000) "
            "Detecting Trend and Other Changes in Hydrological Data, WMO/TD-No. 1013; Gilbert (1987) Statistical "
            "Methods for Environmental Pollution Monitoring (normal approximation for n > 10)."),
    ("B11", "WMO-No. 1203 (2017) Guidelines on the Calculation of Climate Normals — monthly value not computed "
            "when ≥ 11 daily values are missing or ≥ 5 consecutive values are missing (cited via the WMO CLINO "
            "documentation; secondary source)."),
    ("B12", "Forecast skill score relative to a naive persistence reference: skill = 1 − MAE/MAE_naive "
            "(see etl/report_forecast.py)."),
]


# =============================================================================
# Fungsi statistik murni (diuji di tests/test_report_rain_indices.py)
# =============================================================================

def describe(vals: list[float]) -> dict | None:
    if not vals:
        return None
    a = np.asarray(vals, dtype=float)
    p = np.percentile(a, [5, 25, 50, 75, 95])  # linear (Hyndman & Fan type 7)
    return {"n": int(a.size), "mean": float(a.mean()), "median": float(p[2]),
            "std": float(a.std(ddof=1)) if a.size > 1 else None,
            "p5": float(p[0]), "p25": float(p[1]), "p75": float(p[3]), "p95": float(p[4]),
            "min": float(a.min()), "max": float(a.max())}


def modified_z(vals: list[float]) -> list[float] | None:
    """B9. None kalau MAD = 0 (rumus tidak terdefinisi)."""
    if len(vals) < 3:
        return None
    a = np.asarray(vals, dtype=float)
    med = np.median(a)
    mad = np.median(np.abs(a - med))
    if mad == 0:
        return None
    return (0.6745 * (a - med) / mad).tolist()


def mann_kendall(t: list[float], y: list[float]) -> dict | None:
    """B10. Uji Mann-Kendall dua sisi (koreksi ties) + varian terkoreksi
    Hamed & Rao (1998) + Sen's slope (per satuan t)."""
    n = len(y)
    if n < 3:
        return None
    y_arr = np.asarray(y, dtype=float)
    t_arr = np.asarray(t, dtype=float)
    s = 0.0
    for i in range(n - 1):
        s += np.sign(y_arr[i + 1:] - y_arr[i]).sum()
    _, counts = np.unique(y_arr, return_counts=True)
    var_s = (n * (n - 1) * (2 * n + 5) - sum(c * (c - 1) * (2 * c + 5) for c in counts)) / 18.0

    def z_p(var):
        if var <= 0:
            return 0.0, 1.0
        z = (s - 1) / math.sqrt(var) if s > 0 else (s + 1) / math.sqrt(var) if s < 0 else 0.0
        return z, float(2 * sps.norm.sf(abs(z)))

    z, p = z_p(var_s)
    sen = sps.theilslopes(y_arr, t_arr)
    # Hamed-Rao: autokorelasi rank dari deret yang sudah di-detrend (Sen), hanya lag signifikan.
    detr = y_arr - sen.slope * t_arr
    r = sps.rankdata(detr)
    r = r - r.mean()
    denom = float((r ** 2).sum())
    ratio = 1.0
    if denom > 0 and n >= 4:
        acc = 0.0
        for k in range(1, n - 1):
            rho = float((r[:-k] * r[k:]).sum()) / denom
            lo = (-1 - 1.96 * math.sqrt(n - k - 1)) / (n - k)
            hi = (-1 + 1.96 * math.sqrt(n - k - 1)) / (n - k)
            if rho < lo or rho > hi:
                acc += (n - k) * (n - k - 1) * (n - k - 2) * rho
        ratio = 1 + 2.0 / (n * (n - 1) * (n - 2)) * acc
    z_hr, p_hr = z_p(var_s * ratio) if ratio > 0 else (z, p)
    return {"n": n, "S": float(s), "var_S": var_s, "Z": z, "p": p, "hr_ratio": ratio, "Z_hr": z_hr, "p_hr": p_hr,
            "sen_slope": float(sen.slope), "sen_lo": float(sen.low_slope), "sen_hi": float(sen.high_slope),
            "normal_approx_ok": n > MK_NORMAL_APPROX_MIN_N}


def correlation(a: list[float], b: list[float]) -> dict | None:
    n = len(a)
    if n < 3 or np.std(a) == 0 or np.std(b) == 0:
        return None
    pr = sps.pearsonr(a, b)
    sr = sps.spearmanr(a, b)
    return {"n": n, "pearson_r": float(pr.statistic), "pearson_p": float(pr.pvalue),
            "spearman_rho": float(sr.statistic), "spearman_p": float(sr.pvalue)}


def monthly_completeness(observed: set[date], start: date, end: date) -> list[dict]:
    """B11 per bulan (dibatasi periode dataset)."""
    rows = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        first = date(y, m, 1)
        last = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
        a, b = max(first, start), min(last, end)
        missing = run = longest = 0
        d = a
        while d <= b:
            if d in observed:
                run = 0
            else:
                missing += 1
                run += 1
                longest = max(longest, run)
            d += timedelta(days=1)
        days = (b - a).days + 1
        rows.append({"year": y, "month": m, "days": days, "observed": days - missing, "missing": missing,
                     "longest_missing_run": longest,
                     "complete": missing <= B11_MAX_MISSING and longest <= B11_MAX_CONSECUTIVE,
                     "partial_month": days < (last - first).days + 1})
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return rows


# =============================================================================
# Deret variabel
# =============================================================================

# key -> (label, unit, source)
VARIABLES = {
    "vv": ("Sentinel-1 VV", "dB", "SENTINEL1"),
    "vh": ("Sentinel-1 VH", "dB", "SENTINEL1"),
    "ndvi": ("MODIS NDVI", "", "MODIS"),
    "ndwi": ("MODIS NDWI", "", "MODIS"),
    "flood": ("MODIS flood extent", "% px", "MODIS"),
    "rain": ("GPM rain 24 h", "mm/day", "GPM"),
    "rain72": ("GPM rain 72 h", "mm", "GPM"),
    "rain7d": ("GPM rain 7 d", "mm", "GPM"),
}


def series(st) -> dict[str, list[tuple[date, float]]]:
    """Deret harian per variabel. Memakai aturan seleksi yang sama dengan
    modul prakiraan (S1 PASS dB; MODIS hanya hari >= 50% piksel valid)."""
    out = dict(rf.observations(st))
    for band, key in (("RAIN_72H", "rain72"), ("RAIN_7D", "rain7d")):
        out[key] = [(o.day, o.mean) for o in st.raster_band("GPM", band) if o.mean is not None]
    return {k: v for k, v in out.items() if v}


def _has(ctx, src: str) -> bool:
    """Source dianggap ada kalau dikonfigurasi di dataset ATAU punya observasi."""
    return src in ctx.dataset.get("sources", {}) or bool(ctx.stats.obs_dates.get(src))


def _fmt_p(p: float | None) -> str:
    if p is None:
        return "—"
    return "<0.001" if p < 0.001 else f"{p:.3f}"


# =============================================================================
# Story
# =============================================================================

def build_story(gen, ctx, S) -> list:
    st = ctx.stats
    ser = series(st)
    story: list = []
    _cover(story, ctx, S, ser)
    rg._toc_flowables(story, S)
    _availability(gen, story, ctx, S)
    _dictionary(story, ctx, S, ser)
    _descriptive(story, ctx, S, ser)
    _patterns(gen, story, ctx, S)
    _relationships(gen, story, ctx, S, ser)
    _outliers(story, ctx, S, ser)
    _forecast(story, ctx, S)
    _methods(story, ctx, S)
    return story


def _verdict(ctx) -> tuple[str, str]:
    worst = rg._worst_severity(ctx.issues)
    return {"HIGH": ("✗ NOT READY", "at least one HIGH-severity data issue must be resolved before analysis"),
            "MEDIUM": ("⚠ USABLE WITH CAVEATS", "MEDIUM-severity issues exist; read Section 1.3 before analysis"),
            "LOW": ("✓ READY FOR ANALYSIS", "only LOW-severity issues were found"),
            None: ("✓ READY FOR ANALYSIS", "no issues were found by the automated checks")}[worst]


def _cover(story, ctx, S, ser) -> None:
    ds, st = ctx.dataset, ctx.stats
    rg._audience_cover(story, ctx, S, "DATA ANALYST REPORT")
    story.append(Paragraph("1. Summary &amp; Fitness for Analysis", S.section))
    verdict, why = _verdict(ctx)
    story.append(Paragraph(f"<b>Verdict: {verdict}</b> — {why}. The verdict uses the same automated data checks "
                           "as the engineering report (worst issue severity).", S.body))
    rows = [rg._hdr(["Variable", "Observations", "First", "Last"])]
    for k, pts in ser.items():
        rows.append([VARIABLES[k][0], str(len(pts)), str(pts[0][0]), str(pts[-1][0])])
    if len(rows) > 1:
        story.append(Paragraph("1.1 Variables available", S.sub))
        story.append(rg._table(rows, [2.2 * inch, 1.2 * inch, 1.5 * inch, 1.5 * inch], S))
    else:
        story.append(Paragraph("No analysable variable series were found in this dataset.", S.note))
    rec = rg._usage_recommendations(ctx)
    story.append(Paragraph("1.2 Recommended uses", S.sub))
    for title, mark, items in (("Suitable for", "✓", rec["suitable"]), ("Use with caution", "⚠", rec["caution"]),
                               ("Not suitable for", "✗", rec["not_suitable"])):
        for t in items:
            story.append(Paragraph(f"{mark} <b>{title}:</b> {rg._e(t)}", S.bullet))
    issues = [i for i in ctx.issues if i["severity"] in ("HIGH", "MEDIUM")]
    story.append(Paragraph("1.3 Data caveats that affect analysis", S.sub))
    if issues:
        for i in issues:
            story.append(Paragraph(f"⚠ <b>[{i['severity']}] {rg._SOURCE_LABEL.get(i['source'], i['source'])}</b>: "
                                   f"{rg._e(i['title'])}. {rg._e(i.get('action') or '')}", S.bullet))
    else:
        story.append(Paragraph("No HIGH or MEDIUM issues.", S.body))
    story.append(PageBreak())


def _availability(gen, story, ctx, S) -> None:
    ds, st = ctx.dataset, ctx.stats
    story.append(Paragraph("2. Data Availability", S.section))
    rows = [rg._hdr(["Source", "Obs. days", "Completeness", "Mean revisit", "Gaps > 10 d", "Longest gap"])]
    for src in ("SENTINEL1", "MODIS", "GPM"):
        if not _has(ctx, src):
            continue
        gaps = st.gaps(src)
        rows.append([rg._SOURCE_LABEL[src], str(len(st.obs_dates.get(src, []))),
                     rg._n(st.completeness(src), 1, "%"), rg._n(st.revisit_days(src), 1, " d"), str(len(gaps)),
                     f"{max(g[2] for g in gaps)} d" if gaps else "—"])
    if len(rows) > 1:
        story.append(rg._table(rows, [1.2 * inch, 0.9 * inch, 1.1 * inch, 1.1 * inch, 1.0 * inch, 1.0 * inch], S))
    chart = gen._chart_completeness(ctx)
    if chart:
        story.append(rg._img(chart, h=2.8))

    story.append(Paragraph("2.1 Monthly completeness (WMO rule)", S.sub))
    story.append(Paragraph(
        f"Per B11, a monthly value is flagged <b>incomplete</b> when ≥ {B11_MAX_MISSING + 1} days are missing or "
        f"≥ {B11_MAX_CONSECUTIVE + 1} consecutive days are missing. Applied to the daily products only: GPM "
        f"(a day counts if RAIN_24H exists) and MODIS (a day counts if ≥ {MODIS_VALID_MIN:.0%} of FLOOD pixels are "
        "valid — the same rule the forecast uses). Sentinel-1 is not a daily product (revisit of several days), so "
        "the rule does not apply to it. Months cut by the dataset period are evaluated on the days inside it.",
        S.body))
    obs = {
        "GPM": {o.day for o in st.raster_band("GPM", "RAIN_24H") if o.mean is not None},
        "MODIS": {o.day for o in st.raster_band("MODIS", "FLOOD") if o.valid_frac >= MODIS_VALID_MIN},
    }
    rows = [rg._hdr(["Source", "Month", "Days", "Observed", "Missing", "Longest gap", "Status"])]
    for src in ("GPM", "MODIS"):
        if not _has(ctx, src) or not st.period_start:
            continue
        for r in monthly_completeness(obs[src], st.period_start, st.period_end):
            rows.append([rg._SOURCE_LABEL[src], f"{rs.MONTH_NAMES[r['month']][:3]} {r['year']}"
                         + (" *" if r["partial_month"] else ""), str(r["days"]), str(r["observed"]),
                         str(r["missing"]), f"{r['longest_missing_run']} d",
                         "complete" if r["complete"] else "INCOMPLETE"])
    if len(rows) > 1:
        story.append(rg._table(rows, [0.9 * inch, 1.0 * inch, 0.6 * inch, 0.8 * inch, 0.8 * inch, 1.0 * inch,
                                      1.1 * inch], S))
        story.append(Paragraph("* month only partly inside the dataset period.", S.note))
    else:
        story.append(Paragraph("No daily product (GPM/MODIS) in this dataset.", S.note))
    story.extend(rg._section_break())


def _dictionary(story, ctx, S, ser) -> None:
    st = ctx.stats
    prod = st.nasa_products
    gpm = ", ".join(prod.get("GPM", [])) or "GPM_3IMERGDF (Final), fallback GPM_3IMERGDL (Late)"
    modis = ", ".join(prod.get("MODIS", [])) or "MCDWD_L3 (flood); MOD09A1 / MOD09GA (reflectance)"
    story.append(Paragraph("3. Variable Dictionary", S.section))
    story.append(Paragraph(
        "Values in this report are <b>AOI means per day</b> (rasters) or <b>scene means</b> (Sentinel-1). "
        "Pixel-level data is in the dataset download.", S.body))
    defs = [
        ("VV / VH", "Sentinel-1 IW GRD, C-band SAR backscatter σ⁰", "dB",
         "10 m pixel spacing; revisit per orbit (observed: "
         f"{rg._n(st.revisit_days('SENTINEL1'), 1, ' d')})", "Scene mean (quality_metrics), PASS scenes in dB only"),
        ("NDVI", f"MODIS surface reflectance ({modis})", "index −1…1",
         "500 m; 8-day composite, daily fallback", "(NIR − Red)/(NIR + Red), cloud-masked, AOI mean"),
        ("NDWI", f"MODIS surface reflectance ({modis})", "index −1…1",
         "500 m; 8-day composite, daily fallback", "McFeeters (Green − NIR)/(Green + NIR): open water, not leaf "
         "moisture"),
        ("FLOOD", "MODIS NRT Global Flood Product MCDWD (B8)", "% of valid pixels",
         "250 m; 2-day composite (≥ 2 water detections)", "Share of valid pixels in class 2 (recurring flood — not yet "
         "populated by NASA) or 3 (flood); class 255 excluded"),
        ("RAIN_24H / 72H / 7D", f"GPM IMERG daily ({gpm}) (B7)", "mm/day; mm",
         "0.1° (~11 km); daily", "AOI mean of daily total; 72 h / 7 d = rolling sums ending on the date"),
    ]
    rows = [rg._hdr(["Variable", "Source / product", "Unit", "Resolution", "Definition / aggregation"])]
    for d in defs:
        rows.append([Paragraph(rg._e(x), rg._cell_style()) for x in d])
    story.append(rg._table(rows, [0.9 * inch, 1.6 * inch, 0.8 * inch, 1.4 * inch, 2.1 * inch], S))
    story.extend(rg._section_break())


def _descriptive(story, ctx, S, ser) -> None:
    story.append(Paragraph("4. Descriptive Statistics &amp; Trend", S.section))
    story.append(Paragraph("4.1 Distribution", S.sub))
    rows = [rg._hdr(["Variable", "n", "Mean", "Median", "σ", "p5", "p25", "p75", "p95", "Min", "Max"])]
    for k, pts in ser.items():
        d = describe([v for _, v in pts])
        dec = 3 if not VARIABLES[k][1] else 2
        rows.append([f"{VARIABLES[k][0]} ({VARIABLES[k][1]})" if VARIABLES[k][1] else VARIABLES[k][0], str(d["n"])]
                    + [rg._n(d[c], dec) for c in ("mean", "median", "std", "p5", "p25", "p75", "p95", "min", "max")])
    if len(rows) > 1:
        story.append(rg._table(rows, [1.6 * inch, 0.4 * inch] + [0.55 * inch] * 9, S))
        story.append(Paragraph("σ = sample standard deviation (n − 1); percentiles use linear interpolation.", S.note))
    else:
        story.append(Paragraph("No data.", S.note))

    story.append(CondPageBreak(3 * inch))
    story.append(Paragraph("4.2 Monotonic trend (Mann-Kendall + Sen's slope)", S.sub))
    story.append(Paragraph(
        "The Mann-Kendall test (B10) checks for a monotonic trend without assuming normality; Sen's slope gives its "
        "size (reported per 30 days, with its 95% interval). Daily satellite series are serially correlated, which "
        "makes the plain test over-confident, so the Hamed–Rao corrected p-value is the one used for the verdict. "
        f"Significance level α = {ALPHA}. With n ≤ {MK_NORMAL_APPROX_MIN_N} the normal approximation is less "
        "reliable (Gilbert 1987) and the row is marked †.", S.body))
    rows = [rg._hdr(["Variable", "n", "S", "p (MK)", "p (Hamed–Rao)", "Sen slope / 30 d (95% CI)", "Verdict"])]
    for k, pts in ser.items():
        t0 = pts[0][0]
        res = mann_kendall([(d - t0).days for d, _ in pts], [v for _, v in pts])
        if res is None:
            continue
        dec = 3 if not VARIABLES[k][1] else 2
        sig = res["p_hr"] < ALPHA
        verdict = (("increasing" if res["S"] > 0 else "decreasing") + " (significant)") if sig else "no significant trend"
        rows.append([VARIABLES[k][0] + ("" if res["normal_approx_ok"] else " †"), str(res["n"]), f"{res['S']:.0f}",
                     _fmt_p(res["p"]), _fmt_p(res["p_hr"]),
                     f"{res['sen_slope'] * 30:+.{dec}f} ({res['sen_lo'] * 30:+.{dec}f}…{res['sen_hi'] * 30:+.{dec}f})",
                     Paragraph(verdict, rg._cell_style())])
    if len(rows) > 1:
        story.append(rg._table(rows, [1.4 * inch, 0.4 * inch, 0.6 * inch, 0.7 * inch, 0.9 * inch, 1.7 * inch,
                                      1.2 * inch], S))
    st = ctx.stats
    if st.period_days < 730:
        story.append(Paragraph(
            f"The period is {st.period_days} days: a trend here describes this window only (often a seasonal "
            "phase), not a climate trend.", S.note))
    story.extend(rg._section_break())


def _patterns(gen, story, ctx, S) -> None:
    st = ctx.stats
    story.append(Paragraph("5. Temporal Patterns &amp; Seasonality", S.section))
    vv = [(m["date"], m["mean_db"]) for m in st.s1_metrics if m["band"] == "VV" and m["date"] and rg._ok(m)
          and m["mean_db"] is not None]
    vh = [(m["date"], m["mean_db"]) for m in st.s1_metrics if m["band"] == "VH" and m["date"] and rg._ok(m)
          and m["mean_db"] is not None]
    ndvi = [(o.day, o.mean) for o in st.raster_band("MODIS", "NDVI") if o.mean is not None]
    ndwi = [(o.day, o.mean) for o in st.raster_band("MODIS", "NDWI") if o.mean is not None]
    rain = [(o.day, o.mean) for o in st.raster_band("GPM", "RAIN_24H") if o.mean is not None]
    for title, name, ylabel, ser, kind in (
            ("Sentinel-1 backscatter (PASS scenes)", "an_s1_series.png", "dB", {"VV": vv, "VH": vh}, "line"),
            ("MODIS indices (daily AOI mean)", "an_modis_series.png", "index", {"NDVI": ndvi, "NDWI": ndwi}, "line"),
            ("GPM daily rainfall (AOI mean)", "an_gpm_series.png", "mm/day", {"RAIN_24H": rain}, "bar")):
        chart = gen._chart_series(ctx, name, title, ylabel, ser, kind)
        if chart:
            story.append(CondPageBreak(3.3 * inch))
            story.append(rg._img(chart))
    table = rg._monthly_combined(st)
    if table:
        story.append(CondPageBreak(3 * inch))
        story.append(Paragraph("5.1 Monthly means (all sources)", S.sub))
        rows = [rg._hdr(["Month", "S1 n", "VV dB", "VH dB", "NDVI", "NDWI", "Flood %", "Rain/day", "Rain total"])]
        for r in table:
            rows.append([f"{rs.MONTH_NAMES[r['month']][:3]} {r['year']}", str(r["s1_n"]), rg._n(r["vv"], 2),
                         rg._n(r["vh"], 2), rg._n(r["ndvi"], 3), rg._n(r["ndwi"], 3), rg._n(r["flood"], 2),
                         rg._n(r["rain"], 2), rg._n(r["rain_sum"], 1)])
        story.append(rg._table(rows, [0.85 * inch, 0.5 * inch, 0.7 * inch, 0.7 * inch, 0.6 * inch, 0.6 * inch,
                                      0.7 * inch, 0.8 * inch, 0.8 * inch], S))
        story.append(Paragraph("Check Section 2.1 before comparing months: an INCOMPLETE month is biased toward the "
                               "days that were observed.", S.note))
        heat = gen._chart_seasonal_heatmap(ctx, table)
        if heat:
            story.append(rg._img(heat, h=2.9))
    rheat = gen._chart_rain_heatmap(ctx)
    if rheat:
        story.append(CondPageBreak(3 * inch))
        n_months = len({(o.day.year, o.day.month) for o in st.raster_band("GPM", "RAIN_24H")})
        story.append(rg._img(rheat, h=0.45 * n_months + 1.3))
    story.extend(rg._section_break())


def correlation_matrix(ser: dict) -> tuple[list[str], dict]:
    keys = [k for k in VARIABLES if k in ser]
    maps = {k: dict(ser[k]) for k in keys}
    out = {}
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            common = sorted(set(maps[a]) & set(maps[b]))
            res = correlation([maps[a][d] for d in common], [maps[b][d] for d in common])
            if res:
                out[(a, b)] = res
    return keys, out


def lag_correlation(ser: dict) -> list[dict]:
    rain = dict(ser.get("rain", []))
    flood = dict(ser.get("flood", []))
    out = []
    if not rain or not flood:
        return out
    for lag in range(0, LAG_MAX_DAYS + 1):
        pairs = [(rain[d - timedelta(days=lag)], v) for d, v in flood.items() if d - timedelta(days=lag) in rain]
        res = correlation([p[0] for p in pairs], [p[1] for p in pairs])
        out.append({"lag_days": lag, **(res or {"n": len(pairs)})})
    return out


def _chart_corr(gen, ctx, keys, mat):
    import matplotlib.pyplot as plt
    if len(keys) < 2 or not mat:
        return None
    n = len(keys)
    grid = np.full((n, n), np.nan)
    fig, ax = plt.subplots(figsize=(6.0, 0.55 * n + 1.4))
    for i in range(n):
        grid[i, i] = 1.0
    for (a, b), r in mat.items():
        i, j = keys.index(a), keys.index(b)
        grid[i, j] = grid[j, i] = r["pearson_r"]
    im = ax.imshow(grid, cmap="RdBu_r", vmin=-1, vmax=1)
    for (a, b), r in mat.items():
        i, j = keys.index(a), keys.index(b)
        star = "*" if r["pearson_p"] < ALPHA else ""
        for x, y in ((j, i), (i, j)):
            ax.text(x, y, f"{r['pearson_r']:.2f}{star}\nn={r['n']}", ha="center", va="center", fontsize=6,
                    color="white" if abs(r["pearson_r"]) > 0.6 else rg._INK)
    labels = [VARIABLES[k][0].replace("Sentinel-1 ", "S1 ").replace("MODIS ", "").replace("GPM ", "") for k in keys]
    ax.set_xticks(range(n))
    ax.set_xticklabels(labels, rotation=35, ha="right", fontsize=7)
    ax.set_yticks(range(n))
    ax.set_yticklabels(labels, fontsize=7)
    ax.set_title(f"Pearson r on same-day pairs (* p < {ALPHA})", loc="left", fontsize=10)
    fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02).ax.tick_params(labelsize=7)
    return gen._save(ctx, fig, "an_corr_matrix.png")


def _relationships(gen, story, ctx, S, ser) -> None:
    story.append(Paragraph("6. Relationships Between Variables", S.section))
    keys, mat = correlation_matrix(ser)
    if not mat:
        story.append(Paragraph("Fewer than two variables share ≥ 3 observation days; no correlation computed.", S.note))
        story.extend(rg._section_break())
        return
    story.append(Paragraph(
        "Pearson r (linear) and Spearman ρ (monotonic, rank-based) on days where both variables exist, with "
        f"two-sided p-values (α = {ALPHA}). Satellite daily series are autocorrelated, so the effective sample size "
        "is smaller than n and these p-values are optimistic; treat them as screening, not confirmation.", S.body))
    chart = _chart_corr(gen, ctx, keys, mat)
    if chart:
        story.append(rg._img(chart, w=5.8, h=0.55 * len(keys) + 1.4))
        story.append(Paragraph("Blank cell = fewer than 3 days on which both variables were observed (or one series "
                               "is constant), so no correlation can be computed.", S.caption))
    rows = [rg._hdr(["Pair", "n", "Pearson r", "p", "Spearman ρ", "p"])]
    for (a, b), r in sorted(mat.items(), key=lambda kv: -abs(kv[1]["pearson_r"])):
        rows.append([f"{VARIABLES[a][0]} ↔ {VARIABLES[b][0]}", str(r["n"]), f"{r['pearson_r']:+.2f}",
                     _fmt_p(r["pearson_p"]), f"{r['spearman_rho']:+.2f}", _fmt_p(r["spearman_p"])])
    story.append(rg._table(rows, [2.8 * inch, 0.5 * inch, 0.8 * inch, 0.7 * inch, 0.9 * inch, 0.7 * inch], S))

    lags = lag_correlation(ser)
    if lags:
        story.append(CondPageBreak(2.5 * inch))
        story.append(Paragraph("6.1 Rainfall → flood lag", S.sub))
        story.append(Paragraph(
            f"Correlation between GPM daily rain on day t − lag and MODIS flood extent on day t, lag 0–{LAG_MAX_DAYS} "
            "days (the longest accumulation window the pipeline produces). Correlation does not establish causation.",
            S.body))
        rows = [rg._hdr(["Lag (days)", "n", "Pearson r", "p", "Spearman ρ", "p"])]
        for r in lags:
            rows.append([str(r["lag_days"]), str(r["n"]), rg._n(r.get("pearson_r"), 2), _fmt_p(r.get("pearson_p")),
                         rg._n(r.get("spearman_rho"), 2), _fmt_p(r.get("spearman_p"))])
        story.append(rg._table(rows, [1.0 * inch, 0.6 * inch, 1.0 * inch, 0.9 * inch, 1.0 * inch, 0.9 * inch], S))
    story.extend(rg._section_break())


def outliers(ser: dict) -> dict[str, list[dict]]:
    out = {}
    for k, pts in ser.items():
        mz = modified_z([v for _, v in pts])
        if mz is None:
            out[k] = None
            continue
        hits = [{"date": d, "value": v, "mz": z} for (d, v), z in zip(pts, mz) if abs(z) > MODIFIED_Z_LIMIT]
        out[k] = sorted(hits, key=lambda h: -abs(h["mz"]))
    return out


def _outliers(story, ctx, S, ser) -> None:
    story.append(Paragraph("7. Outliers", S.section))
    story.append(Paragraph(
        f"Potential outliers use the modified z-score (B9): Mz = 0.6745 (x − median) / MAD, flagged when |Mz| > "
        f"{MODIFIED_Z_LIMIT}. Unlike the classic z-score it is not inflated by the outliers themselves. A flagged "
        "value is not automatically an error — for rainfall it is usually a real event; check it before removing.",
        S.body))
    res = outliers(ser)
    rows = [rg._hdr(["Variable", "Date", "Value", "Mz"])]
    notes = []
    for k, hits in res.items():
        if hits is None:
            notes.append(f"{VARIABLES[k][0]}: MAD = 0 or n < 3 — modified z undefined.")
            continue
        dec = 3 if not VARIABLES[k][1] else 2
        for h in hits[:10]:
            rows.append([VARIABLES[k][0], str(h["date"]), rg._n(h["value"], dec), f"{h['mz']:+.1f}"])
        if len(hits) > 10:
            notes.append(f"{VARIABLES[k][0]}: {len(hits) - 10} more flagged values (see JSON).")
    if len(rows) > 1:
        story.append(rg._table(rows, [2.0 * inch, 1.2 * inch, 1.2 * inch, 0.8 * inch], S))
    else:
        story.append(Paragraph("No values exceed the threshold.", S.body))
    for n in notes:
        story.append(Paragraph(n, S.note))
    story.extend(rg._section_break())


def _forecast(story, ctx, S) -> None:
    fcs = ctx.forecasts
    st = ctx.stats
    story.append(Paragraph("8. Forecast Summary", S.section))
    if not fcs or st.period_end is None:
        story.append(Paragraph("Not enough data (≥ 6 observations per variable) for a forecast.", S.body))
        story.extend(rg._section_break())
        return
    h = rf.horizon_for(st.period_days)
    story.append(Paragraph(
        f"Statistical extrapolation {h} days ahead (one third of the period), using this dataset only. Model chosen "
        "by backtest; skill = 1 − MAE/MAE_naive (B12). Full methodology in the engineering report, Section 10.",
        S.body))
    rows = [rg._hdr(["Variable", "Model", "Skill", "Confidence", "Mean forecast", "80% range (end)", "Direction"])]
    for f in fcs:
        d = 3 if not f.unit else 2
        rows.append([f.label, f.model, rf.fmt(f.backtest.get("skill"), "", 2), f.confidence,
                     rf.fmt(f.forecast_mean, f.unit, d), f"{rf.fmt(f.lo80[-1], '', d)} – {rf.fmt(f.hi80[-1], '', d)}",
                     {"up": "↑", "down": "↓", "stable": "→"}[f.direction]])
    story.append(rg._table(rows, [1.5 * inch, 0.8 * inch, 0.5 * inch, 0.8 * inch, 1.1 * inch, 1.2 * inch, 0.6 * inch],
                           S))
    story.extend(rg._section_break())


def _methods(story, ctx, S) -> None:
    story.append(Paragraph("9. Methods, Limitations &amp; Data Access", S.section))
    for t in (
        "Values are AOI means; a mean hides spatial variation (e.g. a local flood can be invisible in the AOI mean).",
        "Resolutions differ: S1 10 m, MODIS flood 250 m, MODIS indices 500 m, GPM ~11 km. Same-day pairs mix scales.",
        "MODIS optical data is blocked by cloud, canopy and buildings (B8); cloudy days are excluded (< 50% valid).",
        "GPM IMERG Final is gauge-adjusted but has ~3.5 months latency; recent days may come from the Late run (B7).",
        "SPI and percentile-based ETCCDI indices (R95p) need a multi-decade baseline and are not computed (B6).",
    ):
        story.append(Paragraph(f"• {rg._e(t)}", S.bullet))
    story.append(Paragraph("Data access", S.sub2))
    ds_id = ctx.dataset["dataset_id"]
    story.append(Paragraph(f"Full data: <i>GET /api/datasets/{ds_id}/download</i>. All tables in this report: "
                           f"<i>GET /api/datasets/{ds_id}/report/json?audience=analyst</i>.", S.body))
    story.append(Paragraph("References", S.sub2))
    for code, text in [r for r in rri.REFERENCES if r[0] in ("B6", "B7", "B8")] + METHOD_REFERENCES:
        story.append(Paragraph(f"<b>{code}</b> {rg._e(text)}", S.bullet))


# =============================================================================
# JSON
# =============================================================================

def json_summary(ctx) -> dict:
    st = ctx.stats
    ser = series(st)
    _, mat = correlation_matrix(ser)
    obs = {
        "GPM": {o.day for o in st.raster_band("GPM", "RAIN_24H") if o.mean is not None},
        "MODIS": {o.day for o in st.raster_band("MODIS", "FLOOD") if o.valid_frac >= MODIS_VALID_MIN},
    }
    trends = {}
    for k, pts in ser.items():
        t0 = pts[0][0]
        res = mann_kendall([(d - t0).days for d, _ in pts], [v for _, v in pts])
        if res:
            trends[k] = {**res, "sen_slope_per_30d": res["sen_slope"] * 30,
                         "significant": res["p_hr"] < ALPHA, "alpha": ALPHA}
    verdict, why = _verdict(ctx)
    return {
        "report_metadata": {"audience": "analyst", "report_version": rg.REPORT_VERSION},
        "dataset": {"id": ctx.dataset["dataset_id"], "name": ctx.dataset["name"],
                    "period_start": st.period_start, "period_end": st.period_end, "period_days": st.period_days},
        "fitness": {"verdict": verdict, "reason": why, "recommendations": rg._usage_recommendations(ctx),
                    "issues": [i for i in ctx.issues if i["severity"] in ("HIGH", "MEDIUM")]},
        "availability": {src: {"observation_days": len(st.obs_dates.get(src, [])),
                               "completeness_pct": st.completeness(src), "mean_revisit_days": st.revisit_days(src),
                               "gaps_over_10d": [{"start": a, "end": b, "days": n} for a, b, n in st.gaps(src)]}
                         for src in ("SENTINEL1", "MODIS", "GPM") if _has(ctx, src)},
        "monthly_completeness": {src: monthly_completeness(obs[src], st.period_start, st.period_end)
                                 for src in ("GPM", "MODIS")
                                 if _has(ctx, src) and st.period_start},
        "variables": {k: {"label": VARIABLES[k][0], "unit": VARIABLES[k][1], "source": VARIABLES[k][2]}
                      for k in ser},
        "descriptive": {k: describe([v for _, v in pts]) for k, pts in ser.items()},
        "trends": trends,
        "correlations": [{"a": a, "b": b, **r} for (a, b), r in mat.items()],
        "lag_correlation_rain_to_flood": lag_correlation(ser),
        "outliers": {"method": f"modified z-score, |Mz| > {MODIFIED_Z_LIMIT}", "by_variable": outliers(ser)},
        "forecast": rg._forecast_json(ctx),
        "references": dict([r for r in rri.REFERENCES if r[0] in ("B6", "B7", "B8")] + METHOD_REFERENCES),
    }
