# etl/report_rain_indices.py
"""Indeks curah hujan berbasis regulasi/standar untuk laporan audiens
"weather" dan "analyst" (etl/report_weather.py, etl/report_analyst.py).

Setiap ambang di modul ini berasal dari sumber resmi -- TIDAK ada angka
karangan. Rujukan (juga dicetak di laporan, lihat REFERENCES):

B1  Peraturan BMKG No. 9 Tahun 2022 tentang Penyediaan dan Penyebarluasan
    Peringatan Dini Cuaca Ekstrem, Pasal 7-11: urutan status (tidak ada
    peringatan / waspada / siaga / awas) dan warnanya (RGB). Regulasi ini
    TIDAK menetapkan ambang mm.
B2  Peraturan BMKG No. 9 Tahun 2019 tentang Penyediaan dan Penyebaran
    Peringatan Dini Iklim Ekstrim, Pasal 18-20: curah hujan tinggi
    dasarian > 150 / 200 / 300 mm, bulanan > 300 / 400 / 500 mm.
B3  Peraturan BMKG No. 9 Tahun 2019, Pasal 5, 6, 15-17: hari tanpa hujan
    (< 1 mm/hari, dihitung mundur dari hari pengamatan terakhir) >= 21 / 31
    / 61 hari; dasarian < 20 mm untuk 2 dasarian.
B4  Klasifikasi curah hujan harian BMKG (halaman monitoring hujan harian
    BMKG): ringan 0,5-20, sedang 20-50, lebat 50-100, sangat lebat 100-150,
    ekstrem > 150 mm/hari.
B5  ETCCDI, daftar 27 indeks inti (etccdi.pacificclimate.org): Rx1day,
    Rx5day, SDII, Rnnmm, CDD, CWD, PRCPTOT; hari basah = RR >= 1 mm.

Catatan penerapan (dicetak juga di laporan): B2/B3 di regulasi diterapkan
pada PRAKIRAAN probabilistik BMKG (peluang > 70%). Di sini ambang yang sama
diterapkan pada AKUMULASI TERAMATI dari GPM IMERG (rata-rata AOI), sehingga
hasilnya adalah *indikator* menurut ambang BMKG, bukan peringatan resmi.

Data yang hilang tidak pernah ditebak. Karena curah hujan tidak negatif,
jumlah dari periode yang tidak lengkap adalah BATAS BAWAH: kalau batas bawah
itu sudah melampaui ambang curah-hujan-tinggi, statusnya pasti minimal
setingkat itu ("at least"); sebaliknya kesimpulan "kering" tidak bisa ditarik
dari periode yang tidak lengkap.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

# -- B1: tingkatan status & warna -------------------------------------------------

NONE, WASPADA, SIAGA, AWAS = 0, 1, 2, 3
LEVEL_NAMES = {NONE: "No warning", WASPADA: "Waspada", SIAGA: "Siaga", AWAS: "Awas"}
LEVEL_EN = {NONE: "no warning", WASPADA: "watch", SIAGA: "alert", AWAS: "warning"}
# Perban BMKG 9/2022 Pasal 8-11 (RGB).
LEVEL_RGB = {NONE: (102, 255, 51), WASPADA: (255, 255, 0), SIAGA: (255, 192, 0), AWAS: (255, 0, 0)}

REF_2022 = "Perban BMKG No. 9/2022"
REF_2019 = "Perban BMKG No. 9/2019"

# -- B2 -----------------------------------------------------------------------------
DASARIAN_HIGH_MM = ((300.0, AWAS, "Pasal 20a"), (200.0, SIAGA, "Pasal 19a"), (150.0, WASPADA, "Pasal 18a"))
MONTHLY_HIGH_MM = ((500.0, AWAS, "Pasal 20b"), (400.0, SIAGA, "Pasal 19b"), (300.0, WASPADA, "Pasal 18b"))

# -- B3 -----------------------------------------------------------------------------
DRY_DAY_MM = 1.0  # Pasal 5 ayat (1): hari tanpa hujan = < 1 mm/hari
DRY_SPELL_DAYS = ((61, AWAS, "Pasal 17a"), (31, SIAGA, "Pasal 16a"), (21, WASPADA, "Pasal 15a"))
DRY_DASARIAN_MM = 20.0  # Pasal 6 ayat (1) & 15b: < 20 mm/dasarian, 2 dasarian (Pasal 6 ayat 2)

# -- B4 -----------------------------------------------------------------------------
# Rentang BMKG bertumpuk di batasnya (0,5-20, 20-50, ...); batas bawah dianggap
# inklusif, dan "ekstrem" adalah > 150 sesuai tulisan BMKG.
NO_RAIN, LIGHT, MODERATE, HEAVY, VERY_HEAVY, EXTREME = (
    "No rain", "Light", "Moderate", "Heavy", "Very heavy", "Extreme")
BMKG_DAILY_CLASSES = [
    (NO_RAIN, "< 0.5"), (LIGHT, "0.5–20"), (MODERATE, "20–50"), (HEAVY, "50–100"),
    (VERY_HEAVY, "100–150"), (EXTREME, "> 150"),
]
BMKG_DAILY_THRESHOLDS = (20.0, 50.0, 100.0, 150.0)  # untuk garis di chart

# -- B5 -----------------------------------------------------------------------------
WET_DAY_MM = 1.0

REFERENCES = [
    ("B1", "Peraturan Badan Meteorologi, Klimatologi, dan Geofisika No. 9 Tahun 2022 tentang Penyediaan dan "
           "Penyebarluasan Peringatan Dini Cuaca Ekstrem, Pasal 7–11 (status levels and RGB colours)."),
    ("B2", "Peraturan BMKG No. 9 Tahun 2019 tentang Penyediaan dan Penyebaran Peringatan Dini Iklim Ekstrim, "
           "Pasal 18–20 (high rainfall: dasarian > 150/200/300 mm, monthly > 300/400/500 mm)."),
    ("B3", "Peraturan BMKG No. 9 Tahun 2019, Pasal 5, 6 and 15–17 (meteorological drought: days without rain "
           "< 1 mm/day ≥ 21/31/61 days; dasarian < 20 mm)."),
    ("B4", "BMKG daily rainfall classification (BMKG daily rainfall monitoring page): light 0.5–20, moderate "
           "20–50, heavy 50–100, very heavy 100–150, extreme > 150 mm/day."),
    ("B5", "ETCCDI — Expert Team on Climate Change Detection and Indices, list of 27 core indices "
           "(etccdi.pacificclimate.org/list_27_indices.shtml): Rx1day, Rx5day, SDII, Rnnmm, CDD, CWD, PRCPTOT."),
    ("B6", "WMO-No. 1090 (2012), Standardized Precipitation Index User Guide: SPI needs at least 20–30 years "
           "of monthly values — therefore not computed here."),
    ("B7", "NASA GPM IMERG V07 Technical Documentation / FAQ: Early ≈4 h, Late ≈14 h, Final ≈3.5 months "
           "latency; Final is gauge-adjusted (GPCC)."),
    ("B8", "NASA LANCE MODIS NRT Global Flood Product (MCDWD) User Guide Rev. D, Table 7 and §8.1 "
           "(pixel classes, composites, usage notes)."),
]


@dataclass
class Trigger:
    """Satu aturan yang terpicu: dipakai untuk menjelaskan status gabungan."""
    hazard: str           # "High rainfall" / "Meteorological drought"
    rule: str             # kalimat aturan
    article: str          # "Perban BMKG No. 9/2019 Pasal 18a"
    value: str            # nilai terukur
    level: int
    lower_bound: bool = False  # True: dari data tidak lengkap -> status "minimal"

    def as_dict(self) -> dict:
        return {"hazard": self.hazard, "rule": self.rule, "article": self.article, "value": self.value,
                "level": LEVEL_NAMES[self.level], "at_least": self.lower_bound}


# -- B4 -----------------------------------------------------------------------------

def bmkg_daily_category(mm: float | None) -> str | None:
    if mm is None:
        return None
    if mm > 150.0:
        return EXTREME
    if mm >= 100.0:
        return VERY_HEAVY
    if mm >= 50.0:
        return HEAVY
    if mm >= 20.0:
        return MODERATE
    if mm >= 0.5:
        return LIGHT
    return NO_RAIN


# -- dasarian & bulan -------------------------------------------------------------------

def dasarian_of(d: date) -> tuple[int, int, int]:
    """Dasarian BMKG: I = tgl 1-10, II = 11-20, III = 21-akhir bulan."""
    return d.year, d.month, 1 if d.day <= 10 else 2 if d.day <= 20 else 3


def dasarian_range(year: int, month: int, k: int) -> tuple[date, date]:
    last = calendar.monthrange(year, month)[1]
    start = {1: 1, 2: 11, 3: 21}[k]
    end = {1: 10, 2: 20, 3: last}[k]
    return date(year, month, start), date(year, month, end)


def _level_from(total: float, table) -> tuple[int, str | None, float | None]:
    for thr, level, art in table:  # urut dari level tertinggi
        if total > thr:
            return level, art, thr
    return NONE, None, None


def _period_rows(daily: dict[date, float], start: date, end: date, keyfn, rangefn, table, label) -> list[dict]:
    keys = []
    d = start
    while d <= end:
        k = keyfn(d)
        if not keys or keys[-1] != k:
            keys.append(k)
        d += timedelta(days=1)
    rows = []
    for k in keys:
        a, b = rangefn(*k)
        days = [a + timedelta(days=i) for i in range((b - a).days + 1)]
        obs = [daily[x] for x in days if x in daily]
        total = sum(obs) if obs else None
        complete = len(obs) == len(days)
        level, art, thr = _level_from(total, table) if total is not None else (NONE, None, None)
        rows.append({
            "key": k, "label": label(k), "start": a, "end": b, "days": len(days), "observed_days": len(obs),
            "total_mm": total, "complete": complete,
            # Data tidak lengkap: jumlah = batas bawah; level > NONE tetap sah ("minimal"),
            # level NONE tidak bisa disimpulkan.
            "level": level if (complete or level > NONE) else None,
            "at_least": (not complete) and level > NONE,
            "article": art, "threshold_mm": thr,
        })
    return rows


def dasarian_table(daily: dict[date, float], start: date, end: date) -> list[dict]:
    return _period_rows(daily, start, end, dasarian_of, dasarian_range, DASARIAN_HIGH_MM,
                        lambda k: f"{calendar.month_abbr[k[1]]} {k[0]} — {'I' * k[2]}")


def monthly_table(daily: dict[date, float], start: date, end: date) -> list[dict]:
    return _period_rows(daily, start, end, lambda d: (d.year, d.month),
                        lambda y, m: (date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])),
                        MONTHLY_HIGH_MM, lambda k: f"{calendar.month_name[k[1]]} {k[0]}")


# -- B3 -------------------------------------------------------------------------------------

def dry_spell(daily: dict[date, float], end: date, start: date) -> dict:
    """Pasal 5 ayat (2): hari tanpa hujan berturut-turut, dihitung mundur dari
    hari pengamatan terakhir sampai ada hujan >= 1 mm. Hari tanpa data
    menghentikan hitungan -> hasilnya batas bawah (`at_least`)."""
    n = 0
    d = end
    stop = None
    while d >= start:
        if d not in daily:
            stop = "missing"
            break
        if daily[d] >= DRY_DAY_MM:
            stop = "rain"
            break
        n += 1
        d -= timedelta(days=1)
    if stop is None:
        stop = "period_start"
    level, art = NONE, None
    for thr, lv, a in DRY_SPELL_DAYS:
        if n >= thr:
            level, art = lv, a
            break
    at_least = stop != "rain"
    return {
        "days": n, "stop": stop, "stop_date": d if stop != "period_start" else None, "at_least": at_least,
        # Hitungan terpotong yang belum mencapai 21 hari tidak bisa disimpulkan "tidak ada peringatan".
        "level": level if (level > NONE or not at_least) else None, "article": art,
    }


def dry_dasarians(rows: list[dict]) -> dict | None:
    """Pasal 15b/6(2), padanan teramati: dua dasarian LENGKAP terakhir sama-sama < 20 mm."""
    complete = [r for r in rows if r["complete"]]
    if len(complete) < 2:
        return None
    last2 = complete[-2:]
    dry = all(r["total_mm"] < DRY_DASARIAN_MM for r in last2)
    return {"dasarians": [r["label"] for r in last2], "totals_mm": [r["total_mm"] for r in last2], "dry": dry}


# -- B5: ETCCDI ---------------------------------------------------------------------------

def _runs(daily: dict[date, float], start: date, end: date, pred) -> int:
    best = cur = 0
    d = start
    while d <= end:
        v = daily.get(d)
        if v is not None and pred(v):
            cur += 1
            best = max(best, cur)
        else:
            cur = 0  # hari tanpa data memutus rangkaian (tidak ditebak)
        d += timedelta(days=1)
    return best


def etccdi(daily: dict[date, float], start: date, end: date) -> dict:
    """Indeks ETCCDI dihitung untuk PERIODE DATASET (bukan tahunan seperti
    definisi aslinya) -- dicetak dengan label itu di laporan."""
    vals = [v for v in daily.values() if v is not None]
    if not vals:
        return {}
    wet = [v for v in vals if v >= WET_DAY_MM]
    rx5 = None
    d = start + timedelta(days=4)
    while d <= end:
        window = [daily.get(d - timedelta(days=i)) for i in range(5)]
        if all(w is not None for w in window):
            s = sum(window)
            rx5 = s if rx5 is None else max(rx5, s)
        d += timedelta(days=1)
    return {
        "observed_days": len(vals),
        "period_days": (end - start).days + 1,
        "Rx1day": max(vals),
        "Rx5day": rx5,
        "SDII": (sum(wet) / len(wet)) if wet else None,
        "R10mm": sum(1 for v in vals if v >= 10.0),
        "R20mm": sum(1 for v in vals if v >= 20.0),
        "R50mm": sum(1 for v in vals if v >= 50.0),
        "CDD": _runs(daily, start, end, lambda v: v < WET_DAY_MM),
        "CWD": _runs(daily, start, end, lambda v: v >= WET_DAY_MM),
        "PRCPTOT": sum(wet),
    }


ETCCDI_DEFS = {
    "Rx1day": ("mm", "Maximum 1-day precipitation"),
    "Rx5day": ("mm", "Maximum consecutive 5-day precipitation (5 observed days)"),
    "SDII": ("mm/day", "Simple precipitation intensity index: total on wet days (≥1 mm) / number of wet days"),
    "R10mm": ("days", "Days with RR ≥ 10 mm"),
    "R20mm": ("days", "Days with RR ≥ 20 mm (BMKG: moderate rain or heavier)"),
    "R50mm": ("days", "Rnnmm with nn = 50: days with RR ≥ 50 mm (BMKG: heavy rain or heavier)"),
    "CDD": ("days", "Maximum consecutive dry days (RR < 1 mm)"),
    "CWD": ("days", "Maximum consecutive wet days (RR ≥ 1 mm)"),
    "PRCPTOT": ("mm", "Total precipitation on wet days (RR ≥ 1 mm)"),
}


# -- status gabungan ------------------------------------------------------------------------

@dataclass
class IndicatorStatus:
    level: int = NONE
    triggers: list[Trigger] = field(default_factory=list)
    undetermined: list[str] = field(default_factory=list)

    @property
    def determined(self) -> bool:
        """"No warning" hanya sah bila semua aturan bisa dievaluasi. Bila tidak ada
        yang terpicu tetapi sebagian tidak bisa dievaluasi (data tidak lengkap),
        statusnya "Undetermined" -- bukan level BMKG, dan tanpa warna BMKG."""
        return bool(self.triggers) or not self.undetermined

    @property
    def name(self) -> str:
        return LEVEL_NAMES[self.level] if self.determined else "Undetermined"

    def as_dict(self) -> dict:
        return {"level": self.name,
                "level_en": LEVEL_EN[self.level] if self.determined else "insufficient data",
                "colour_rgb": list(LEVEL_RGB[self.level]) if self.determined else None,
                "basis": f"{REF_2022} Pasal 7–11", "triggers": [t.as_dict() for t in self.triggers],
                "undetermined": self.undetermined}


def indicator_status(daily: dict[date, float], start: date, end: date) -> IndicatorStatus:
    """Status indikator per ambang BMKG untuk kondisi TERKINI: dasarian &
    bulan terakhir (B2) dan hari tanpa hujan / dasarian kering (B3).
    Level = tertinggi dari aturan yang terpicu (urutan B1)."""
    out = IndicatorStatus()
    if not daily:
        out.undetermined.append("No GPM daily rainfall in the dataset.")
        return out

    for name, rows, unit in (("Dasarian", dasarian_table(daily, start, end), "dasarian"),
                             ("Monthly", monthly_table(daily, start, end), "month")):
        if not rows:
            continue
        last = rows[-1]
        if last["level"] is None and len(rows) > 1:
            # dasarian/bulan berjalan belum lengkap dan belum melampaui ambang -> pakai yang lengkap terakhir
            last = next((r for r in reversed(rows) if r["complete"]), last)
        if last["level"] is None:
            out.undetermined.append(f"{name} accumulation for {last['label']}: incomplete data "
                                    f"({last['observed_days']}/{last['days']} days).")
            continue
        if last["level"] > NONE:
            out.triggers.append(Trigger(
                "High rainfall",
                f"{name} accumulation > {last['threshold_mm']:.0f} mm/{unit}",
                f"{REF_2019} {last['article']}",
                f"{last['label']}: {last['total_mm']:.0f} mm"
                + (f" ({last['observed_days']}/{last['days']} days observed)" if not last["complete"] else ""),
                last["level"], last["at_least"]))

    ds = dry_spell(daily, end, start)
    if ds["level"] is None:
        out.undetermined.append(f"Days without rain: ≥{ds['days']} (count interrupted by "
                                f"{'missing data' if ds['stop'] == 'missing' else 'the start of the dataset'}).")
    elif ds["level"] > NONE:
        out.triggers.append(Trigger(
            "Meteorological drought", f"Days without rain (< 1 mm/day) ≥ "
            f"{next(t for t, lv, _ in DRY_SPELL_DAYS if lv == ds['level'])} days",
            f"{REF_2019} {ds['article']}", f"{'≥' if ds['at_least'] else ''}{ds['days']} days", ds["level"],
            ds["at_least"]))
    dd = dry_dasarians(dasarian_table(daily, start, end))
    if dd and dd["dry"]:
        out.triggers.append(Trigger(
            "Meteorological drought", "Two consecutive dasarians < 20 mm",
            f"{REF_2019} Pasal 15b (observed analogue of Pasal 6)",
            ", ".join(f"{lbl}: {t:.0f} mm" for lbl, t in zip(dd["dasarians"], dd["totals_mm"])), WASPADA))

    out.level = max((t.level for t in out.triggers), default=NONE)
    return out
