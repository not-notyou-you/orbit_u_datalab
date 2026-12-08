# tests/test_report_rain_indices.py
"""Uji ambang regulasi (etl/report_rain_indices.py) dan metode statistik
laporan analyst (etl/report_analyst.py). Nilai uji diambil langsung dari
pasal/standar yang dirujuk -- lihat docstring modulnya. Tidak butuh DB."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest
from scipy import stats as sps

from etl import report_analyst as ra
from etl import report_rain_indices as rri


def _series(start: date, values) -> dict[date, float]:
    return {start + timedelta(days=i): v for i, v in enumerate(values) if v is not None}


# -- B4: kategori harian BMKG -------------------------------------------------

@pytest.mark.parametrize("mm,cat", [
    (0.0, rri.NO_RAIN), (0.4, rri.NO_RAIN), (0.5, rri.LIGHT), (19.9, rri.LIGHT), (20.0, rri.MODERATE),
    (49.9, rri.MODERATE), (50.0, rri.HEAVY), (100.0, rri.VERY_HEAVY), (150.0, rri.VERY_HEAVY),
    (150.1, rri.EXTREME), (None, None),
])
def test_bmkg_daily_category(mm, cat):
    assert rri.bmkg_daily_category(mm) == cat


# -- dasarian -------------------------------------------------------------------

def test_dasarian_ranges_follow_bmkg_calendar():
    assert rri.dasarian_of(date(2024, 2, 10)) == (2024, 2, 1)
    assert rri.dasarian_of(date(2024, 2, 11)) == (2024, 2, 2)
    assert rri.dasarian_of(date(2024, 2, 21)) == (2024, 2, 3)
    assert rri.dasarian_range(2024, 2, 3) == (date(2024, 2, 21), date(2024, 2, 29))  # kabisat
    assert rri.dasarian_range(2024, 1, 3) == (date(2024, 1, 21), date(2024, 1, 31))


@pytest.mark.parametrize("total,level", [
    (150.0, rri.NONE), (150.1, rri.WASPADA), (200.0, rri.WASPADA), (200.1, rri.SIAGA),
    (300.0, rri.SIAGA), (300.1, rri.AWAS),
])
def test_dasarian_high_rain_thresholds_pasal_18_20(total, level):
    daily = _series(date(2024, 1, 1), [total / 10] * 10)
    row = rri.dasarian_table(daily, date(2024, 1, 1), date(2024, 1, 10))[0]
    assert row["complete"]
    assert row["level"] == level


@pytest.mark.parametrize("total,level", [
    (300.0, rri.NONE), (300.5, rri.WASPADA), (400.5, rri.SIAGA), (500.5, rri.AWAS),
])
def test_monthly_high_rain_thresholds_pasal_18_20(total, level):
    daily = _series(date(2024, 4, 1), [total / 30] * 30)
    row = rri.monthly_table(daily, date(2024, 4, 1), date(2024, 4, 30))[0]
    assert row["level"] == level


def test_incomplete_dasarian_is_lower_bound_only():
    # 5 dari 10 hari, total 160 mm -> pasti > 150 -> minimal Waspada
    daily = _series(date(2024, 1, 1), [32.0] * 5)
    row = rri.dasarian_table(daily, date(2024, 1, 1), date(2024, 1, 10))[0]
    assert not row["complete"] and row["at_least"] and row["level"] == rri.WASPADA
    # 5 dari 10 hari, total 50 mm -> tidak bisa disimpulkan
    daily = _series(date(2024, 1, 1), [10.0] * 5)
    row = rri.dasarian_table(daily, date(2024, 1, 1), date(2024, 1, 10))[0]
    assert row["level"] is None


# -- B3: hari tanpa hujan -----------------------------------------------------------

@pytest.mark.parametrize("dry_days,level", [(20, rri.NONE), (21, rri.WASPADA), (31, rri.SIAGA), (61, rri.AWAS)])
def test_dry_spell_thresholds_pasal_15_17(dry_days, level):
    start = date(2024, 1, 1)
    daily = _series(start, [5.0] + [0.9] * dry_days)  # 0,9 mm = hari tanpa hujan (< 1 mm)
    end = start + timedelta(days=dry_days)
    ds = rri.dry_spell(daily, end, start)
    assert ds["days"] == dry_days and ds["stop"] == "rain" and not ds["at_least"]
    assert ds["level"] == level


def test_dry_spell_missing_day_is_not_guessed():
    start = date(2024, 1, 1)
    daily = _series(start, [5.0, None] + [0.0] * 10)
    ds = rri.dry_spell(daily, start + timedelta(days=11), start)
    assert ds["days"] == 10 and ds["stop"] == "missing" and ds["at_least"]
    assert ds["level"] is None  # < 21 dan terpotong -> tidak ditentukan


def test_dry_dasarians_pasal_15b():
    start = date(2024, 1, 1)
    daily = _series(start, [1.5] * 10 + [1.0] * 10 + [5.0] * 11)  # 15 mm, 10 mm, 55 mm
    rows = rri.dasarian_table(daily, start, date(2024, 1, 31))
    assert rri.dry_dasarians(rows)["dry"] is False
    daily = _series(start, [5.0] * 10 + [1.5] * 10 + [1.0] * 11)  # 50, 15, 11
    assert rri.dry_dasarians(rri.dasarian_table(daily, start, date(2024, 1, 31)))["dry"] is True


# -- B5: ETCCDI ------------------------------------------------------------------------

def test_etccdi_hand_computed():
    start = date(2024, 1, 1)
    vals = [0, 0, 0, 12, 25, 60, 0.5, 2, 0, 0]
    daily = _series(start, vals)
    idx = rri.etccdi(daily, start, start + timedelta(days=9))
    assert idx["Rx1day"] == 60
    assert idx["Rx5day"] == pytest.approx(max(sum(vals[i:i + 5]) for i in range(6)))  # 12+25+60+0.5+2
    wet = [v for v in vals if v >= 1]
    assert idx["SDII"] == pytest.approx(sum(wet) / len(wet))
    assert idx["PRCPTOT"] == pytest.approx(sum(wet))
    assert idx["R10mm"] == 3 and idx["R20mm"] == 2 and idx["R50mm"] == 1
    assert idx["CDD"] == 3  # tiga hari awal (0,5 mm juga kering tapi diselingi hari basah)
    assert idx["CWD"] == 3  # 12, 25, 60


# -- status gabungan --------------------------------------------------------------------

def test_indicator_status_takes_highest_level():
    start = date(2024, 1, 1)
    daily = _series(start, [25.0] * 10 + [5.0] * 10)  # dasarian I = 250 mm (Siaga), II = 50 mm
    st = rri.indicator_status(daily, start, date(2024, 1, 20))
    # dasarian terakhir lengkap = II (50 mm) -> tidak terpicu; bulan Januari belum lengkap (300 mm < ambang)
    assert st.level == rri.NONE
    daily = _series(start, [5.0] * 10 + [25.0] * 10)  # dasarian II = 250 mm
    st = rri.indicator_status(daily, start, date(2024, 1, 20))
    assert st.level == rri.SIAGA
    assert any("Pasal 19a" in t.article for t in st.triggers)
    assert st.as_dict()["colour_rgb"] == [255, 192, 0]  # Perban 9/2022 Pasal 10


# -- metode statistik analyst ------------------------------------------------------------

def test_modified_z_matches_nist_formula():
    vals = [10.0, 10.5, 9.8, 10.2, 10.1, 9.9, 30.0]
    mz = ra.modified_z(vals)
    med = np.median(vals)
    mad = np.median(np.abs(np.array(vals) - med))
    assert mz[-1] == pytest.approx(0.6745 * (30.0 - med) / mad)
    assert abs(mz[-1]) > ra.MODIFIED_Z_LIMIT and all(abs(z) <= ra.MODIFIED_Z_LIMIT for z in mz[:-1])
    assert ra.modified_z([1.0, 1.0, 1.0, 2.0]) is None  # MAD = 0 -> tidak terdefinisi


def test_mann_kendall_monotonic_and_sen_slope():
    t = list(range(20))
    y = [0.5 * i + (0.1 if i % 2 else -0.1) for i in t]
    res = ra.mann_kendall(t, y)
    assert res["S"] > 0 and res["p"] < 0.05
    assert res["sen_slope"] == pytest.approx(sps.theilslopes(y, t).slope)
    assert res["normal_approx_ok"]
    flat = ra.mann_kendall(t, [1.0] * 20)
    assert flat["S"] == 0 and flat["p"] == 1.0


def test_mann_kendall_variance_with_ties():
    y = [1, 2, 2, 3, 3, 3]
    res = ra.mann_kendall(list(range(6)), y)
    n = 6
    expected = (n * (n - 1) * (2 * n + 5) - (2 * 1 * 9) - (3 * 2 * 11)) / 18
    assert res["var_S"] == pytest.approx(expected)


def test_monthly_completeness_wmo_rule():
    start, end = date(2024, 1, 1), date(2024, 1, 31)
    all_days = {start + timedelta(days=i) for i in range(31)}
    ok = ra.monthly_completeness(all_days - {date(2024, 1, d) for d in (2, 5, 9, 12)}, start, end)[0]
    assert ok["complete"]
    run5 = ra.monthly_completeness(all_days - {date(2024, 1, d) for d in range(10, 15)}, start, end)[0]
    assert run5["longest_missing_run"] == 5 and not run5["complete"]
    many = ra.monthly_completeness(all_days - {date(2024, 1, d) for d in range(1, 31, 3)} - {date(2024, 1, 31)},
                                   start, end)[0]
    assert many["missing"] == 11 and not many["complete"]


def test_indicator_status_undetermined_when_data_incomplete():
    """Tanpa aturan terpicu dan dengan data bolong, status bukan 'No warning'."""
    start = date(2024, 1, 1)
    daily = {start + timedelta(days=i): 3.0 for i in range(0, 60, 9)}  # 1 hari per ~dasarian
    st = rri.indicator_status(daily, start, max(daily))
    assert not st.triggers and st.undetermined
    assert st.name == "Undetermined" and st.as_dict()["colour_rgb"] is None
    full = _series(start, [3.0] * 31)  # Januari lengkap, basah, tidak terpicu
    st = rri.indicator_status(full, start, date(2024, 1, 31))
    assert st.determined and st.name == "No warning"
