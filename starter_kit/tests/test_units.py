"""Unit tests for the building blocks."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from orbitkit import config, labels, landmask, metrics, split, stats, tracks
from orbitkit.grid import AnalysisGrid, auto_step, block_reduce
from orbitkit.rules import closure, effective_needs, files_for, load_manifest, KIT_ROOT


# --------------------------------------------------------------------------- manifest

def test_manifest_is_consistent():
    m = load_manifest()
    comps = m["components"]
    assert "core" in comps
    for cid, c in comps.items():
        for d in c["depends"]:
            assert d in comps, f"{cid} depends on unknown {d}"
        for r in c.get("requirements", []):
            assert (KIT_ROOT / r).exists(), f"{cid}: missing requirement file {r}"
    assert set(closure(m, ["px-contextcnn"])) >= {"core", "pixelmap", "infra-dl", "px-contextcnn"}
    assert "core" in closure(m, [])
    files = files_for(m, ["ts-lstm"])
    assert "orbitkit/dl.py" in files and "orbitkit/nb.py" in files


def test_effective_needs_take_the_strictest():
    m = load_manifest()
    n = effective_needs(m, "ts-lstm")
    assert n["min_obs"] >= 40
    assert "torch" in n["modules"] and "sklearn" in n["modules"]


# --------------------------------------------------------------------------- config

def test_config_defaults_overrides_and_dump(tmp_path):
    cfg = config.load(None, run__mode="full", label__threshold_db=-16.5)
    assert cfg.get("run.mode") == "full"
    assert cfg.get("label.threshold_db") == -16.5
    assert cfg.is_auto("grid.step")
    cfg.resolve_auto("grid.step", 3, "because")
    assert cfg.get("grid.step") == 3 and any("because" in n for n in cfg.notes)
    text = config.dumps(dict(cfg), {"grid.step": "detected value"})
    p = tmp_path / "orbitkit.toml"
    p.write_text(text, "utf-8")
    again = config.load(p)
    assert again.get("run.mode") == "full"
    assert "detected value" in text


# --------------------------------------------------------------------------- grid

def test_auto_step_and_block_reduce():
    assert auto_step((100, 100), "quick", 200_000, 40_000) == 1
    st = auto_step((2000, 1000), "quick", 200_000, 40_000)
    assert (2000 // st) * (1000 // st) <= 40_000 * 1.5
    a = np.arange(16, dtype=float).reshape(4, 4)
    a[0, 0] = np.nan
    r = block_reduce(a, 2, "mean")
    assert r.shape == (2, 2)
    assert r[0, 0] == pytest.approx(np.nanmean([1, 4, 5]))


def test_pixel_area_geographic():
    g = AnalysisGrid((10, 10), (0.001, 0, 120.0, 0, -0.001, -4.0), "EPSG:4326", 1)
    A = g.px_area_km2()
    assert A.shape == (10, 10)
    assert A.mean() == pytest.approx(0.111 * 0.1106 * np.cos(np.radians(4.005)), rel=0.02)


# --------------------------------------------------------------------------- labels

def test_sar_threshold_and_tracks():
    spec = labels.LabelSpec(source="s1_vv", threshold=-15.0, by_track={"B": -16.0})
    v = np.array([-20.0, -15.5, -10.0, np.nan])
    assert np.array_equal(labels.water(v, spec)[:3], [1, 1, 0])
    assert np.isnan(labels.water(v, spec)[3])
    assert labels.water(v, spec, "B")[1] == 0


def test_modis_label():
    spec = labels.LabelSpec(source="modis_flood", modis_min_fraction=0.5)
    w = labels.water(np.array([0.0, 0.5, 1.0, np.nan]), spec)
    assert list(w[:3]) == [0, 1, 1] and np.isnan(w[3])


def test_otsu_bimodal():
    rng = np.random.default_rng(0)
    x = np.concatenate([rng.normal(-21, 1, 5000), rng.normal(-8, 1, 5000)])
    assert -18 < labels.otsu(x) < -11


def test_choose_source():
    assert labels.choose_source("auto", ["modis_flood", "s1_vv"]) == "s1_vv"
    assert labels.choose_source("auto", ["modis_flood"]) == "modis_flood"
    assert labels.choose_source("auto", []) is None


# --------------------------------------------------------------------------- land mask

def test_edge_connected_keeps_inland_lakes():
    m = np.zeros((30, 30), bool)
    m[:, :5] = True          # sea on the edge
    m[12:18, 12:18] = True   # inland lake
    sea = landmask.edge_connected(m, 0.01)
    assert sea[:, :5].all() and not sea[12:18, 12:18].any()


def test_edge_dark_fallback_removes_speckled_sea():
    rng = np.random.default_rng(1)
    g = AnalysisGrid((40, 40), (0, 1, 0, 0, 0, -1), "EPSG:3857", 1)
    freq = np.zeros((40, 40))
    freq[:, :10] = 0.85 + rng.normal(0, 0.08, (40, 10)).clip(-0.3, 0.15)   # speckled sea
    freq[15:22, 20:27] = 1.0                                                  # inland lake
    lm = landmask.build(g, water_freq=freq, valid_any=np.ones((40, 40), bool))
    assert lm.method == "edge_dark"
    assert (~lm.land[:, :8]).mean() > 0.95
    assert lm.land[15:22, 20:27].all()


# --------------------------------------------------------------------------- metrics and statistics

def test_regression_metrics():
    y = np.array([1.0, 2, 3, 4])
    m = metrics.regression(y, y + 1, y_persistence=y + 2)
    assert m["MAE"] == pytest.approx(1)
    assert m["RMSE"] == pytest.approx(1)
    assert m["Skill_MAE"] == pytest.approx(0.5)
    assert m["Bias"] == pytest.approx(1)


def test_classification_metrics():
    y = np.array([0, 0, 1, 1, 1, 0])
    p = np.array([0.1, 0.2, 0.8, 0.7, 0.4, 0.6])
    m = metrics.classification(y, p, 0.5)
    assert m["F1"] == pytest.approx(2 * 2 / (2 * 2 + 1 + 1))
    assert 0 < m["PR_AUC"] <= 1
    thr, f1 = metrics.best_f1_threshold(y, p)
    assert f1 >= m["F1"] - 1e-9


def test_diebold_mariano_detects_better_model():
    rng = np.random.default_rng(0)
    e_good = rng.normal(0, 1, 200)
    e_bad = rng.normal(0, 2, 200)
    stat, p = stats.diebold_mariano(e_bad, e_good)
    assert stat > 0 and p < 0.01
    stat, p = stats.diebold_mariano(e_good, e_good + rng.normal(0, 1e-3, 200))
    assert p > 0.05


def test_block_bootstrap_ci_contains_estimate():
    rng = np.random.default_rng(0)
    e = rng.normal(0, 1, 120)
    est = np.mean(np.abs(e))
    lo, hi = stats.block_bootstrap(e, lambda x: np.mean(np.abs(x)), B=300)
    assert lo <= est <= hi


def test_fit_verdict_words():
    assert "over" in stats.fit_verdict(0.95, 0.6, 0.58).lower()


# --------------------------------------------------------------------------- splits

def test_chrono_split_order_and_refusal():
    tr, va, te = split.chrono_split(range(20), 0.7, 0.15)
    assert list(tr) + list(va) + list(te) == list(range(20))
    assert max(tr) < min(va) <= max(va) < min(te)
    with pytest.raises(ValueError, match="longer date range"):
        split.chrono_split(range(3), 0.7, 0.15)


# --------------------------------------------------------------------------- tracks

def test_track_assignment():
    df = pd.DataFrame({
        "acq_utc": pd.to_datetime(["2023-01-01 10:18", "2023-01-07 21:50", "2023-01-13 10:19", None], utc=True),
        "satellite": ["S1A", "S1A", "S1A", None],
        "abs_orbit": [46000, 46090, 46175, np.nan],
    })
    out = tracks.assign_tracks(df, lon=120.0)
    assert out.loc[0, "track"] == out.loc[2, "track"] != out.loc[1, "track"]
    assert out.loc[3, "track"] == "unknown"
    # 10:18 UTC at 120 E is 18:18 local: ascending (evening) pass
    assert out.loc[0, "direction"] == "ascending" and out.loc[1, "direction"] == "descending"


# --------------------------------------------------------------------------- shipped files

def test_example_config_lists_every_setting():
    import tomllib
    ex = tomllib.loads((KIT_ROOT / "orbitkit.example.toml").read_text("utf-8"))
    for section, values in config.DEFAULTS.items():
        assert section in ex, section
        assert set(values) == set(ex[section]), section


def test_notebooks_are_built_from_sources():
    import json
    import sys
    sys.path.insert(0, str(KIT_ROOT / "tools"))
    import nbbuild
    for src in sorted((KIT_ROOT / "notebooks_src").glob("*.py")):
        built = KIT_ROOT / "notebooks" / f"{src.stem}.ipynb"
        assert built.exists(), f"run python tools/nbbuild.py ({built.name} missing)"
        want = nbbuild.to_notebook(src.read_text("utf-8"))
        have = json.loads(built.read_text("utf-8"))
        assert [c["source"] for c in have["cells"]] == [c["source"] for c in want["cells"]], \
            f"{built.name} is out of date: run python tools/nbbuild.py"


def test_manifest_notebooks_have_sources():
    m = load_manifest()
    for cid, c in m["components"].items():
        for f in c["files"]:
            if f.startswith("notebooks/"):
                stem = f.split("/")[-1].removesuffix(".ipynb")
                assert (KIT_ROOT / "notebooks_src" / f"{stem}.py").exists() or cid not in ("core", "eda"), f


def test_meta_handles_numpy_and_nan(tmp_path):
    from orbitkit.export import write_meta
    p = write_meta(tmp_path, "test", "Persistence", {"MAE": np.float64(1.5), "R2": float("nan")})
    text = p.read_text("utf-8")
    import json
    meta = json.loads(text)
    assert meta["metrics"]["MAE"] == 1.5 and meta["metrics"]["R2"] is None
    assert meta["kit_version"]


def test_track_calibration_recovers_offset():
    """Track B is 1 dB brighter than A: its threshold should be about 1 dB higher.
    Rows are a filtered slice (stack index != row position)."""
    from types import SimpleNamespace
    rng = np.random.default_rng(0)
    H = W = 40
    n = 24
    frames = []
    rows = []
    for k in range(n):
        tr = "A" if k % 2 == 0 else "B"
        wet = np.zeros((H, W), bool)
        wet[:, : 8 + (k // 2) % 5] = True
        db = np.where(wet, -21.0, -8.0) + rng.normal(0, 3.0, (H, W)) + (1.0 if tr == "B" else 0.0)
        frames.append(db.astype(np.float32))
        day = pd.Timestamp("2023-01-01") + pd.Timedelta(days=(k // 2) * 12 + (k % 2))
        rows.append({"date": day, "track": tr})
    junk = np.full((H, W), -30.0, np.float32)          # unrelated scene at stack index 0
    stack = SimpleNamespace(get=lambda name, t: ([junk] + frames)[t])
    table = pd.DataFrame(rows, index=np.arange(1, n + 1))
    thr, diag = labels.calibrate_tracks(stack, "vv_db", table, np.ones((H, W), bool), np.ones((H, W)), -15.0, "A",
                                        pd.Timestamp("2030-01-01"))
    assert thr["A"] == -15.0
    assert -14.6 <= thr["B"] <= -13.4
    assert diag.loc[0, "pairs"] == n // 2


def test_choose_source_auto_counts_label_ready_observations():
    # Sentinel-1 VV wins ties and whenever it has the S1_MIN_OBS the EDA needs
    assert labels.choose_source("auto", ["s1_vv", "modis_flood"], {"s1_vv": 5, "modis_flood": 5}) == "s1_vv"
    assert labels.choose_source("auto", ["s1_vv", "modis_flood"],
                                {"s1_vv": labels.S1_MIN_OBS, "modis_flood": 100}) == "s1_vv"
    # one Sentinel-1 date against three clear MODIS days (real two-week download): MODIS
    src, why = labels.choose_source_why("auto", ["s1_vv", "s1_vh", "modis_flood"],
                                        {"s1_vv": 1, "s1_vh": 1, "modis_flood": 3})
    assert src == "modis_flood"
    assert "MODIS FLOOD 3" in why and "Sentinel-1 VV 1" in why
    # an explicit choice is kept, auto without counts keeps the old order
    assert labels.choose_source("s1_vv", ["s1_vv", "modis_flood"], {"s1_vv": 1, "modis_flood": 3}) == "s1_vv"
    assert labels.choose_source("auto", ["modis_flood", "s1_vv"], None) == "s1_vv"


def _series(n_obs, gaps=None, span=13):
    from types import SimpleNamespace
    return SimpleNamespace(n_obs=n_obs, label_gap_days=gaps or {}, span_days=span)


def test_longer_range_hint_uses_label_ready_spacing():
    from orbitkit.rules import longer_range_hint
    # one Sentinel-1 observation: no measured gap, the 12-day repeat cycle is assumed
    h = longer_range_hint(_series({"s1_vv": 1}, {"s1_vv": None}), "s1_vv", 1)
    assert "roughly 12 more days" in h and "~1 days" not in h and "repeat cycle" in h
    # three MODIS observations 6 days apart (median): 27 missing -> 162 days
    h = longer_range_hint(_series({"modis_flood": 3}, {"modis_flood": 6.0}), "modis_flood", 27)
    assert "roughly 162 more days" in h and "every 6 days" in h
    # one MODIS observation in a 14-day download: density, one every 14 days
    h = longer_range_hint(_series({"modis_flood": 1}, {"modis_flood": None}), "modis_flood", 1)
    assert "roughly 14 more days" in h and "1 label-ready MODIS FLOOD observation(s) in 14 days" in h
    # daily observations are described as such, never as "~1 days"
    h = longer_range_hint(_series({"modis_flood": 10}, {"modis_flood": 1.0}), "modis_flood", 20)
    assert "about one per day" in h and "~1 days" not in h


def test_ts_quality_warnings():
    from orbitkit.ts.evaluate import quality_warnings
    bad = pd.DataFrame({"model": ["Persistence", "RF"], "kind": ["baseline", "model"],
                        "R2": [-0.5, -0.2], "Skill_MAE": [0.0, -0.1]})
    w = " ".join(quality_warnings(bad))
    assert "every model has R2 < 0" in w and "skill" in w and "RF (-0.10)" in w
    good = pd.DataFrame({"model": ["Persistence", "RF"], "kind": ["baseline", "model"],
                         "R2": [0.3, 0.6], "Skill_MAE": [0.0, 0.2]})
    assert quality_warnings(good) == []


def test_px_quality_warnings():
    from orbitkit.px.evaluate import quality_warnings
    main = pd.DataFrame({"PR_AUC": [0.116, 0.6], "PR_AUC_dynamic": [np.nan, np.nan], "ROC_AUC": [0.27, 0.8]},
                        index=pd.Index(["Random Forest", "Persistence"], name="model"))
    sub = pd.DataFrame({"subset": ["all pixels", "all pixels"], "model": ["Random Forest", "Persistence"],
                        "prevalence": [0.174, 0.174]})
    w = " ".join(quality_warnings(main, sub))
    assert "Random Forest (0.116)" in w and "0.174" in w and "random" in w
    assert "ROC-AUC <= 0.5" in w and "Persistence" not in w
    main.loc["Random Forest"] = [0.5, np.nan, 0.9]
    assert quality_warnings(main, sub) == []


def test_ts_warnings_climatology_constant_and_wetter_test():
    from orbitkit.ts.evaluate import quality_warnings
    table = pd.DataFrame({"model": ["Monthly climatology", "1D-CNN"], "kind": ["baseline", "model"],
                          "MAE": [15.0, 15.4], "R2": [0.1, 0.1], "Skill_MAE": [0.0, 0.2]})
    pos = np.arange(6)
    y = np.array([0.0, 3.0, 19.0, 0.4, 87.0, 71.0])

    def pred(p):
        return {"pred": pd.DataFrame({"pos": pos, "split": "test", "date": pos, "track": "x", "y_true": y,
                                      "y_pred": p}), "info": {}}
    R = {"Monthly climatology": pred(np.full(6, 0.3)), "1D-CNN": pred(np.zeros(6))}
    w = " ".join(quality_warnings(table, R, np.r_[np.zeros(50), 0.5, 1.0]))
    assert "monthly climatology" in w and "1D-CNN (15.40)" in w
    assert "almost constant" in w and "1D-CNN" in w
    assert "much wetter" in w and "data limit" in w
    table.loc[1, "MAE"] = 9.0
    R["1D-CNN"] = pred(y * 0.8)
    assert quality_warnings(table, R, y) == []


def test_fit_scenes_prefer_scenes_with_water():
    from orbitkit.px.data import PXData

    class Stub:
        train_k = [0, 1, 2, 3, 4, 5]

        def target(self, k):
            yv = np.zeros(10, bool)
            if k in (3, 5):
                yv[:2] = True
            return yv, np.ones(10, bool)
    assert PXData.fit_scenes(Stub(), 2) == [3, 5]
    Stub.target = lambda self, k: (np.zeros(10, bool), np.ones(10, bool))
    assert len(PXData.fit_scenes(Stub(), 2)) == 2          # all dry: fall back to spread scenes
    assert "no water" in stats.fit_verdict(float("nan"), 0.4, 0.3)


# --------------------------------------------------------------------------- data quality (uji pengguna)

def test_suspicious_scenes_flags_all_water_outliers():
    from orbitkit import qc
    share = np.array([0.02, 0.05, 1.00, 0.03, 0.93, 0.04, np.nan])
    nvalid = np.array([5000, 5200, 529, 4800, 1403, 5100, 0])
    flag = qc.suspicious(share, nvalid)
    assert flag.tolist() == [False, False, True, False, True, False, False]
    # an AOI that is mostly lake: high shares are normal, nothing flagged
    assert not qc.suspicious(np.array([0.85, 0.9, 0.95, 0.88]), np.ones(4) * 100).any()
    assert "100% water" in qc.describe(["2026-10-29"], [1.0], [0.07])
    assert "drop" in qc.action_text("warn")


def test_landmask_separates_sea_from_never_observed(tmp_path):
    import rasterio
    from affine import Affine
    g = AnalysisGrid(ref_shape=(10, 10), ref_transform=(0.01, 0, 106.0, 0, -0.01, -6.0), crs="EPSG:4326", step=1)
    d = np.full((10, 10), 500.0, np.float32)
    d[:, :2] = -100.0                       # two columns of sea
    p = tmp_path / "land_distance.tif"
    with rasterio.open(p, "w", driver="GTiff", height=10, width=10, count=1, dtype="float32", crs="EPSG:4326",
                       transform=Affine(0.01, 0, 106.0, 0, -0.01, -6.0), nodata=-32768) as dst:
        dst.write(d, 1)
    valid = np.zeros((10, 10), bool)
    valid[:5] = True                        # only the top half was ever observed
    lm = landmask.build(g, str(p), valid_any=valid)
    assert lm.sea[:, :2].all() and not lm.sea[:, 2:].any()
    assert lm.unobserved.sum() == 5 * 8     # land never observed is not sea
    assert lm.land.sum() == 5 * 8
    assert "80.0% of the grid is land" in lm.note and "never observed" in lm.note
    fb = landmask.build(g, None, valid_any=valid, fallback="none")
    assert not fb.sea.any() and fb.unobserved.sum() == 50 and "never observed" in fb.note


def test_conclusions_qualify_persistence_win_when_models_are_useless():
    from orbitkit.ts import evaluate as ev
    table = pd.DataFrame({"model": ["Persistence", "Monthly climatology", "RF"],
                          "kind": ["baseline", "baseline", "trained"],
                          "MAE": [2.0, 1.0, 1.5], "R2": [-0.5, -0.1, -0.2], "Skill_MAE": [0.0, np.nan, 0.25]})
    val = pd.DataFrame({"model": ["RF"], "MAE": [1.0]})
    out = ev.conclusions(table, None, val)
    assert any(x.startswith("WARNING") for x in out)
    assert not any(x.startswith("Better than persistence") for x in out)
    assert any("read this with the warnings above" in x for x in out)
    good = table.assign(R2=[0.1, 0.2, 0.6], MAE=[2.0, 1.8, 1.0])
    assert any(x.startswith("Better than persistence on test: RF") for x in ev.conclusions(good, None, val))
