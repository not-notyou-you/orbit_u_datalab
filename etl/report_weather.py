# etl/report_weather.py
"""Buletin untuk PEMANTAU CUACA / peringatan dini (`?audience=weather`).

Ringkas (beberapa halaman), menjawab: bagaimana kondisi hujan terkini
menurut kategori BMKG, apakah ambang peringatan BMKG terlampaui, berapa
lama tidak hujan, kejadian ekstrem apa yang terjadi, bagaimana genangan,
dan apa prospek jangka pendeknya.

Semua kategori/ambang berasal dari etl/report_rain_indices.py (B1-B5,
dirujuk ke Perban BMKG 9/2022, Perban BMKG 9/2019, klasifikasi hujan harian
BMKG, ETCCDI). Keterbatasan produk dari dokumentasi resminya: GPM IMERG
(B7) dan MODIS MCDWD (B8). Hasilnya *indikator* menurut ambang BMKG yang
diterapkan pada data satelit teramati -- bukan peringatan resmi BMKG; ini
dicetak di halaman pertama dan di JSON.
"""
from __future__ import annotations

from datetime import date, timedelta

import matplotlib
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import CondPageBreak, Paragraph, Spacer, Table, TableStyle

from etl import report_forecast as rf
from etl import report_generator as rg
from etl import report_rain_indices as rri
from etl import report_stats as rs

RECENT_CHART_DAYS = 14
RECENT_TABLE_DAYS = 7
DASARIAN_ROWS = 12
MODIS_VALID_MIN = 0.5   # aturan yang sama dengan rf.observations()
FLOOD_RESPONSE_DAYS = 3  # sama dengan Section 8.2 laporan engineer

# Label kelas MCDWD sesuai User Guide Rev. D, Table 7 (B8).
MCDWD_CLASSES = {0: "No water", 1: "Surface water (matching expected water)",
                 2: "Recurring flood (not yet populated by NASA)", 3: "Flood (unusual)"}

DISCLAIMER = (
    "This status is an <b>indicator computed with BMKG thresholds</b> on observed GPM IMERG satellite rainfall "
    "averaged over the area of interest. In the regulation (Perban BMKG No. 9/2019) these thresholds apply to "
    "BMKG's multi-model probabilistic forecasts. It is <b>not an official BMKG warning</b>; for operational decisions "
    "use the official warnings from BMKG (bmkg.go.id, InfoBMKG).")

CAVEATS = [
    "GPM IMERG has 0.1° (~11 km) grid cells; an AOI mean smooths short, local convective peaks — the maximum "
    "pixel is shown alongside for that reason (B7).",
    "GPM IMERG Final is gauge-adjusted but published ~3.5 months after the observation month; the pipeline falls "
    "back to the Late run (~14 h latency, not gauge-adjusted) for recent days (B7).",
    "MODIS cannot see water under cloud, tree canopy or buildings; flash floods are usually not detected; cloud "
    "and terrain shadows can create false water (B8).",
    "Sentinel-1 SAR sees through cloud but revisits only every several days.",
    "SPI (drought index) is not computed: it needs at least 20–30 years of monthly data (B6).",
]


def rain_daily(st) -> tuple[dict[date, float], dict[date, float | None]]:
    obs = [o for o in st.raster_band("GPM", "RAIN_24H") if o.mean is not None]
    return {o.day: o.mean for o in obs}, {o.day: o.max for o in obs}


def flood_response(st, day: date) -> float | None:
    """Maks % banjir MODIS (hari valid) dalam 0..3 hari setelah `day`."""
    by_day = {o.day: o for o in st.raster_band("MODIS", "FLOOD")}
    vals = [by_day[day + timedelta(days=k)].mean for k in range(FLOOD_RESPONSE_DAYS + 1)
            if day + timedelta(days=k) in by_day and by_day[day + timedelta(days=k)].mean is not None
            and by_day[day + timedelta(days=k)].valid_frac >= MODIS_VALID_MIN]
    return max(vals) if vals else None


def _status(st):
    daily, _ = rain_daily(st)
    if not daily or st.period_start is None:
        s = rri.IndicatorStatus()
        s.undetermined.append("No GPM daily rainfall in this dataset — the indicator cannot be computed.")
        return s, None
    last = max(daily)
    return rri.indicator_status(daily, st.period_start, last), last


# =============================================================================
# Story
# =============================================================================

def build_story(gen, ctx, S) -> list:
    story: list = []
    _bulletin(story, ctx, S)
    _recent(gen, story, ctx, S)
    _accumulation(story, ctx, S)
    _dry(story, ctx, S)
    _extremes(story, ctx, S)
    _inundation(story, ctx, S)
    _outlook(story, ctx, S)
    _limits(story, ctx, S)
    return story


def _status_box(status) -> Table:
    # Undetermined bukan level BMKG -> abu-abu netral, bukan salah satu warna Pasal 8-11.
    rgb = rri.LEVEL_RGB[status.level] if status.determined else (217, 217, 217)
    fg = colors.white if status.determined and status.level == rri.AWAS else colors.black
    text = (f"<font size=15><b>INDICATOR STATUS: {status.name.upper()}</b></font>"
            f"<font size=10> ({status.as_dict()['level_en']})</font>")
    from reportlab.lib.styles import ParagraphStyle
    t = Table([[Paragraph(text, ParagraphStyle("box", fontName=rg._FONTS["body"], fontSize=12, leading=18,
                                               textColor=fg))]], colWidths=[rg._TEXT_W])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.Color(*(c / 255 for c in rgb))),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#555555")),
        ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
    ]))
    t.spaceAfter = 8
    return t


def _bulletin(story, ctx, S) -> None:
    st = ctx.stats
    rg._audience_cover(story, ctx, S, "WEATHER MONITORING BULLETIN")
    story.append(Paragraph("1. Status Bulletin", S.section))
    status, last = _status(st)
    story.append(_status_box(status))
    story.append(Paragraph(
        f"Status levels and colours follow {rri.REF_2022} Pasal 7–11 (B1). The level is the highest one triggered "
        "by the rules below.", S.note))
    if status.triggers:
        rows = [rg._hdr(["Hazard", "Rule triggered", "Basis", "Observed"])]
        for t in status.triggers:
            rows.append([Paragraph(rg._e(x), rg._cell_style()) for x in
                         (t.hazard, t.rule, t.article, ("at least " if t.lower_bound else "") + t.value
                          + f" → {rri.LEVEL_NAMES[t.level]}")])
        story.append(rg._table(rows, [1.2 * inch, 1.9 * inch, 1.8 * inch, 1.8 * inch], S))
    elif not status.determined:
        story.append(Paragraph(
            "No rule was triggered, but not every rule could be evaluated because the rainfall record is incomplete "
            "(items below). \"No warning\" cannot be concluded from incomplete data, so the status is shown as "
            "undetermined (grey — not a BMKG level).", S.body))
    elif last is not None:
        story.append(Paragraph(
            "No BMKG threshold is exceeded: latest dasarian ≤ 150 mm, latest month ≤ 300 mm (Pasal 18), fewer than "
            "21 consecutive days without rain (Pasal 15a), and the last two dasarians are not both < 20 mm.",
            S.body))
    if status.triggers and status.undetermined:
        story.append(Paragraph("Some rules could not be evaluated (below); the true level may be higher.", S.note))
    for u in status.undetermined:
        story.append(Paragraph(f"• Undetermined — {rg._e(u)}", S.bullet))
    story.append(Paragraph(DISCLAIMER, S.body))
    prod = ", ".join(st.nasa_products.get("GPM", [])) or "GPM IMERG daily (Final, Late fallback)"
    flood_last = next((o for o in reversed(st.raster_band("MODIS", "FLOOD"))
                       if o.mean is not None and o.valid_frac >= MODIS_VALID_MIN), None)
    story.append(rg._kv_table([
        ("Rainfall data valid up to", str(last) if last else "—"),
        ("Rainfall product", prod),
        ("Latest MODIS flood (clear day)",
         f"{flood_last.day}: {flood_last.mean:.2f}% of valid pixels" if flood_last else "— (no clear MODIS day)"),
        ("Latest Sentinel-1 scene", str(max(st.obs_dates.get("SENTINEL1", []), default="—"))),
    ], S))


def _recent_chart(gen, ctx, daily, maxpx, last):
    days = [last - timedelta(days=i) for i in range(RECENT_CHART_DAYS - 1, -1, -1)]
    if sum(1 for d in days if d in daily) < 2:
        return None
    fig, ax = rg._fig()
    xs = [d for d in days if d in daily]
    ax.bar(xs, [daily[d] for d in xs], width=0.7, color=rg._SOURCE_COLORS["GPM"], label="AOI mean")
    mx = [(d, maxpx[d]) for d in xs if maxpx.get(d) is not None]
    if mx:
        ax.scatter([d for d, _ in mx], [v for _, v in mx], s=14, color=rg._INK, zorder=3, label="Max pixel")
    top = max([daily[d] for d in xs] + [v for _, v in mx] + [1])
    names = {20.0: "moderate", 50.0: "heavy", 100.0: "very heavy", 150.0: "extreme"}
    for thr in rri.BMKG_DAILY_THRESHOLDS:
        if thr <= top * 1.15:
            ax.axhline(thr, color="#999999", linewidth=0.7, linestyle="--")
            ax.text(xs[0], thr, f" {names[thr]} ≥{thr:.0f}" if thr < 150 else " extreme >150", fontsize=6.5,
                    color="#555555", va="bottom")
    ax.set_ylabel("mm/day")
    ax.set_title(f"GPM daily rainfall, last {RECENT_CHART_DAYS} days (BMKG category lines)", loc="left")
    ax.legend(frameon=False, fontsize=7, ncol=2, loc="upper center", bbox_to_anchor=(0.5, -0.2))
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d %b"))
    fig.autofmt_xdate()
    return gen._save(ctx, fig, "wx_recent_rain.png")


def _recent(gen, story, ctx, S) -> None:
    st = ctx.stats
    daily, maxpx = rain_daily(st)
    story.append(CondPageBreak(4 * inch))
    story.append(Paragraph("2. Recent Rainfall", S.section))
    if not daily:
        story.append(Paragraph("No GPM rainfall in this dataset.", S.note))
        return
    last = max(daily)
    chart = _recent_chart(gen, ctx, daily, maxpx, last)
    if chart:
        story.append(rg._img(chart, h=2.8))
    r72 = {o.day: o.mean for o in st.raster_band("GPM", "RAIN_72H")}
    r7 = {o.day: o.mean for o in st.raster_band("GPM", "RAIN_7D")}
    flood = {o.day: o for o in st.raster_band("MODIS", "FLOOD")}
    rows = [rg._hdr(["Date", "AOI mean", "Category (AOI)", "Max pixel", "Category (max)", "72 h", "7 d", "MODIS flood"])]
    for i in range(RECENT_TABLE_DAYS):
        d = last - timedelta(days=i)
        f = flood.get(d)
        fl = ("—" if f is None or f.mean is None else
              f"{f.mean:.2f}%" if f.valid_frac >= MODIS_VALID_MIN else f"cloudy ({f.valid_frac:.0%} valid)")
        v = daily.get(d)
        rows.append([f"{d:%d %b %Y}", rg._n(v, 1), rri.bmkg_daily_category(v) or "no data", rg._n(maxpx.get(d), 1),
                     rri.bmkg_daily_category(maxpx.get(d)) or "—", rg._n(r72.get(d), 0), rg._n(r7.get(d), 0), fl])
    story.append(rg._table(rows, [0.9 * inch, 0.7 * inch, 0.9 * inch, 0.7 * inch, 0.9 * inch, 0.5 * inch, 0.5 * inch,
                                  1.1 * inch], S))
    story.append(Paragraph(
        "Rainfall in mm/day; categories per BMKG daily classification (B4): light 0.5–20, moderate 20–50, heavy "
        "50–100, very heavy 100–150, extreme > 150 mm/day. 72 h / 7 d are sums ending on that date.", S.note))


def _accumulation(story, ctx, S) -> None:
    st = ctx.stats
    daily, _ = rain_daily(st)
    story.append(CondPageBreak(3 * inch))
    story.append(Paragraph("3. Dasarian &amp; Monthly Accumulation", S.section))
    if not daily:
        story.append(Paragraph("No GPM rainfall in this dataset.", S.note))
        return
    last = max(daily)
    story.append(Paragraph(
        f"High-rainfall thresholds from {rri.REF_2019} Pasal 18–20 (B2): dasarian (10-day period: 1–10, 11–20, "
        "21–end) > 150 / 200 / 300 mm and month > 300 / 400 / 500 mm → Waspada / Siaga / Awas. A period with missing "
        "days is incomplete: its sum is a lower bound, so it can only confirm that a threshold was exceeded "
        "(\"≥\"), never that it was not.", S.body))
    for title, rows_src, limit in (("Dasarian", rri.dasarian_table(daily, st.period_start, last), DASARIAN_ROWS),
                                   ("Month", rri.monthly_table(daily, st.period_start, last), None)):
        rows = [rg._hdr([title, "Days observed", "Total (mm)", "Status", "Basis"])]
        shown = rows_src[-limit:] if limit else rows_src
        for r in shown:
            lvl = ("incomplete" if r["level"] is None else
                   ("≥ " if r["at_least"] else "") + rri.LEVEL_NAMES[r["level"]])
            rows.append([r["label"], f"{r['observed_days']}/{r['days']}", rg._n(r["total_mm"], 0), lvl,
                         r["article"] or "—"])
        story.append(Paragraph(f"{title} totals", S.sub2))
        story.append(rg._table(rows, [1.6 * inch, 1.0 * inch, 1.0 * inch, 1.2 * inch, 1.0 * inch], S))
        if limit and len(rows_src) > limit:
            story.append(Paragraph(f"Last {limit} of {len(rows_src)} dasarians shown; all are in the JSON.", S.note))


def _dry(story, ctx, S) -> None:
    st = ctx.stats
    daily, _ = rain_daily(st)
    if not daily:
        return
    last = max(daily)
    story.append(CondPageBreak(2.5 * inch))
    story.append(Paragraph("4. Days Without Rain", S.section))
    ds = rri.dry_spell(daily, last, st.period_start)
    stop = {"rain": f"last day with ≥ 1 mm: {ds['stop_date']}",
            "missing": f"count stopped at a day with no data ({ds['stop_date']})",
            "period_start": "no rain day since the start of the dataset"}[ds["stop"]]
    lvl = "undetermined (count interrupted before 21 days)" if ds["level"] is None else rri.LEVEL_NAMES[ds["level"]]
    story.append(Paragraph(
        f"Consecutive days without rain (< 1 mm/day) counted back from {last} ({rri.REF_2019} Pasal 5, B3): "
        f"<b>{'≥ ' if ds['at_least'] else ''}{ds['days']} days</b> — {stop}. Thresholds Pasal 15a–17a: ≥ 21 "
        f"Waspada, ≥ 31 Siaga, ≥ 61 Awas. Result: <b>{lvl}</b>.", S.body))
    dd = rri.dry_dasarians(rri.dasarian_table(daily, st.period_start, last))
    if dd:
        story.append(Paragraph(
            "Last two complete dasarians: " + ", ".join(f"{l} = {t:.0f} mm" for l, t in zip(dd["dasarians"],
                                                                                         dd["totals_mm"]))
            + (" — both < 20 mm (Pasal 15b → Waspada)." if dd["dry"] else " — not both < 20 mm."), S.body))
    idx = rri.etccdi(daily, st.period_start, last)
    if idx:
        story.append(Paragraph(f"Longest dry spell in the period (CDD): {idx['CDD']} days; longest wet spell (CWD): "
                               f"{idx['CWD']} days (ETCCDI, B5; a day without data breaks a spell).", S.body))


def _extremes(story, ctx, S) -> None:
    st = ctx.stats
    daily, maxpx = rain_daily(st)
    if not daily:
        return
    last = max(daily)
    story.append(CondPageBreak(3 * inch))
    story.append(Paragraph("5. Extreme Rainfall", S.section))
    idx = rri.etccdi(daily, st.period_start, last)
    story.append(Paragraph(
        f"ETCCDI indices (B5), computed over the dataset period ({idx['observed_days']} of {idx['period_days']} days "
        "observed) rather than per year as in the original definition. Wet day = RR ≥ 1 mm.", S.body))
    rows = [rg._hdr(["Index", "Value", "Definition"])]
    for k, (unit, text) in rri.ETCCDI_DEFS.items():
        v = idx.get(k)
        rows.append([k, "—" if v is None else (f"{v:.1f} {unit}" if isinstance(v, float) else f"{v} {unit}"),
                     Paragraph(rg._e(text), rg._cell_style())])
    story.append(rg._table(rows, [0.9 * inch, 1.1 * inch, 4.7 * inch], S))
    events = rg._extreme_events(st)
    if events:
        story.append(Paragraph("Five wettest days", S.sub2))
        rows = [rg._hdr(["Date", "AOI mean", "Category", "Max pixel", "Category (max)", "72 h", "MODIS flood 0–3 d"])]
        for e in events:
            fr = flood_response(st, e["day"])
            rows.append([f"{e['day']:%d %b %Y}", f"{e['mean']:.1f}", rri.bmkg_daily_category(e["mean"]),
                         rg._n(e["max"], 1), rri.bmkg_daily_category(e["max"]) or "—", rg._n(e["r72"], 0),
                         "no clear day" if fr is None else f"max {fr:.2f}%"])
        story.append(rg._table(rows, [0.95 * inch, 0.7 * inch, 0.85 * inch, 0.75 * inch, 1.0 * inch, 0.55 * inch,
                                      1.2 * inch], S))


def latest_inundation(st) -> dict | None:
    obs = [o for o in st.raster_band("MODIS", "FLOOD") if o.mean is not None and o.valid_frac >= MODIS_VALID_MIN]
    if not obs:
        return None
    o = obs[-1]
    vals = [x.mean for x in obs]
    mu = sum(vals) / len(vals)
    sd = (sum((v - mu) ** 2 for v in vals) / (len(vals) - 1)) ** 0.5 if len(vals) > 1 else None
    return {"date": o.day, "flood_pct": o.mean, "valid_frac": o.valid_frac,
            "classes": {MCDWD_CLASSES[k]: v * 100 for k, v in (o.classes or {}).items()},
            "period_mean_pct": mu, "z_vs_period": (o.mean - mu) / sd if sd else None, "clear_days": len(obs)}


def _inundation(story, ctx, S) -> None:
    st = ctx.stats
    story.append(CondPageBreak(3 * inch))
    story.append(Paragraph("6. Inundation Status", S.section))
    inn = latest_inundation(st)
    if inn is None:
        story.append(Paragraph("No clear-sky (≥ 50% valid pixels) MODIS flood observation in this dataset.", S.note))
    else:
        story.append(Paragraph(
            f"Latest clear MODIS flood map (MCDWD 2-day composite, B8): <b>{inn['date']}</b>, "
            f"{inn['valid_frac']:.0%} of pixels valid. Flood extent <b>{inn['flood_pct']:.2f}%</b> of valid pixels "
            f"vs a period mean of {inn['period_mean_pct']:.2f}% over {inn['clear_days']} clear days"
            + (f" ({inn['z_vs_period']:+.1f} σ)." if inn["z_vs_period"] is not None else "."), S.body))
        rows = [rg._hdr(["MCDWD class (User Guide Table 7)", "% of valid pixels"])]
        rows += [[k, f"{v:.2f}"] for k, v in inn["classes"].items()]
        story.append(rg._table(rows, [4.0 * inch, 1.6 * inch], S))
    vv = sorted(((m["date"], m["mean_db"]) for m in st.s1_metrics if m["band"] == "VV" and m["date"] and rg._ok(m)
                 and m["mean_db"] is not None))
    if len(vv) >= 2:
        vals = [v for _, v in vv]
        mu = sum(vals) / len(vals)
        sd = (sum((v - mu) ** 2 for v in vals) / (len(vals) - 1)) ** 0.5
        d, v = vv[-1]
        story.append(Paragraph(
            f"Latest Sentinel-1 VV (cloud-independent): {d}, {v:.2f} dB vs a period mean of {mu:.2f} dB"
            + (f" ({(v - mu) / sd:+.1f} σ)" if sd else "") + ". A drop in VV is consistent with more open water "
            "(smooth water reflects radar away from the sensor), but no fixed dB water threshold is applied — there "
            "is no single standard value.", S.body))
    rain_fc = next((f for f in ctx.forecasts if f.key == "rain"), None)
    flood = rf.flood_scenario(st, rain_fc)
    if flood and flood.get("usable"):
        story.append(Paragraph(
            f"Rain-driven scenario (linear fit of MODIS flood % on 7-day rain, r = {flood['r']:.2f}, n = {flood['n']}): "
            f"forecast 7-day rain ≈ {flood['rain7_forecast']:.0f} mm → flood ≈ {flood['flood_forecast']:.2f}% "
            f"(80% range {flood['flood_lo']:.2f}–{flood['flood_hi']:.2f}%).", S.body))


def _outlook(story, ctx, S) -> None:
    st = ctx.stats
    fcs = ctx.forecasts
    story.append(CondPageBreak(3 * inch))
    story.append(Paragraph("7. Short Outlook", S.section))
    rain_fc = next((f for f in fcs if f.key == "rain"), None)
    if rain_fc is None or st.period_end is None:
        story.append(Paragraph("Not enough rainfall data (≥ 6 days) for a statistical outlook.", S.body))
        return
    h = rf.horizon_for(st.period_days)
    story.append(Paragraph(
        f"Statistical extrapolation of this dataset's rainfall for {h} days ({st.period_end + timedelta(days=1)} to "
        f"{st.period_end + timedelta(days=h)}); model {rain_fc.model}, confidence <b>{rain_fc.confidence}</b>. Median "
        f"forecast ≈ {rain_fc.forecast_mean:.1f} mm/day (recent {rain_fc.recent_mean:.1f} mm/day).", S.body))
    rain = rf.rain_outlook(st, h)
    if rain:
        story.append(Paragraph(
            f"• Share of days with ≥ {rain['heavy_threshold_mm']:.0f} mm (BMKG: moderate rain or heavier) in the "
            f"period: {rain['p_heavy_day'] * 100:.1f}%; if the pattern continues, probability of at least one such day "
            f"in the next {h} days: {rain['p_at_least_one_heavy'] * 100:.0f}%.", S.bullet))
        if "total_p50" in rain:
            story.append(Paragraph(
                f"• {h}-day total from {rain['windows']} rolling windows in the period: median {rain['total_p50']:.0f} "
                f"mm (p10–p90: {rain['total_p10']:.0f}–{rain['total_p90']:.0f} mm).", S.bullet))
    story.append(Paragraph(
        "This is a statistical extrapolation of one dataset, not a weather model: it cannot anticipate a change of "
        "season or an event outside the observed pattern. Use BMKG forecasts and warnings for decisions.", S.note))


def _limits(story, ctx, S) -> None:
    story.append(CondPageBreak(2.5 * inch))
    story.append(Paragraph("8. Data Limitations &amp; References", S.section))
    for c in CAVEATS:
        story.append(Paragraph(f"• {rg._e(c)}", S.bullet))
    story.append(Spacer(1, 0.08 * inch))
    for code, text in rri.REFERENCES:
        story.append(Paragraph(f"<b>{code}</b> {rg._e(text)}", S.bullet))


# =============================================================================
# JSON
# =============================================================================

def json_summary(ctx) -> dict:
    st = ctx.stats
    daily, maxpx = rain_daily(st)
    status, last = _status(st)
    r72 = {o.day: o.mean for o in st.raster_band("GPM", "RAIN_72H")}
    r7 = {o.day: o.mean for o in st.raster_band("GPM", "RAIN_7D")}
    recent = []
    if last:
        for i in range(RECENT_TABLE_DAYS):
            d = last - timedelta(days=i)
            recent.append({"date": d, "aoi_mean_mm": daily.get(d), "category_aoi": rri.bmkg_daily_category(daily.get(d)),
                           "max_pixel_mm": maxpx.get(d), "category_max_pixel": rri.bmkg_daily_category(maxpx.get(d)),
                           "rain_72h_mm": r72.get(d), "rain_7d_mm": r7.get(d)})

    def clean(rows):
        return [{**{k: v for k, v in r.items() if k != "key"},
                 "level": None if r["level"] is None else rri.LEVEL_NAMES[r["level"]]} for r in rows]

    rain_fc = next((f for f in ctx.forecasts if f.key == "rain"), None)
    h = rf.horizon_for(st.period_days) if st.period_days else 0
    dry = rri.dry_spell(daily, last, st.period_start) if last else None
    if dry:
        dry = {**dry, "level": None if dry["level"] is None else rri.LEVEL_NAMES[dry["level"]]}
    return {
        "report_metadata": {"audience": "weather", "report_version": rg.REPORT_VERSION},
        "dataset": {"id": ctx.dataset["dataset_id"], "name": ctx.dataset["name"],
                    "location": ctx.dataset.get("location_label"), "period_start": st.period_start,
                    "period_end": st.period_end, "rain_data_valid_to": last},
        "indicator_status": status.as_dict(),
        "disclaimer": DISCLAIMER.replace("<b>", "").replace("</b>", ""),
        "recent_days": recent,
        "dasarian": clean(rri.dasarian_table(daily, st.period_start, last)) if last else [],
        "monthly": clean(rri.monthly_table(daily, st.period_start, last)) if last else [],
        "dry_spell": dry,
        "etccdi_period": rri.etccdi(daily, st.period_start, last) if last else {},
        "extreme_events": [{**e, "category_aoi": rri.bmkg_daily_category(e["mean"]),
                            "category_max_pixel": rri.bmkg_daily_category(e["max"]),
                            "modis_flood_max_0_3d_pct": flood_response(st, e["day"])}
                           for e in rg._extreme_events(st)],
        "inundation": latest_inundation(st),
        "outlook": None if rain_fc is None else {
            "horizon_days": h, "model": rain_fc.model, "confidence": rain_fc.confidence,
            "median_forecast_mm_day": rain_fc.forecast_mean, "rain_outlook": rf.rain_outlook(st, h),
            "flood_scenario": rf.flood_scenario(st, rain_fc)},
        "caveats": CAVEATS,
        "references": dict(rri.REFERENCES),
    }
