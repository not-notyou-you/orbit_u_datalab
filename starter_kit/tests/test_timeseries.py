"""Time-series task on synthetic downloads."""

from __future__ import annotations

import json

import matplotlib.pyplot as plt
import numpy as np
import pytest

from conftest import write_config
from fixtures import make_dataset
from orbitkit import nb, ts
from orbitkit.ts import baselines, conventional as C, evaluate as E

SMALL = (30, 40)
FAST = {"seeds": [1], "seeds_tuning": [1], "n_iter_search": 2, "n_configs_dl": 1, "max_epochs": 5, "patience": 2,
        "max_search_samples": 500, "bootstrap": 50, "rf_trees": [20]}


@pytest.fixture(autouse=True)
def _no_show(monkeypatch):
    monkeypatch.setattr(plt, "show", lambda *a, **k: plt.close("all"))


def _session(tmp_path, component="timeseries", **extra):
    write_config(tmp_path, tmp_path, **extra)
    return nb.session(component, config=tmp_path / "orbitkit.toml", quiet=True)


@pytest.fixture(scope="module")
def long_data(tmp_path_factory):
    root = tmp_path_factory.mktemp("ts_long")
    make_dataset(root, shape=SMALL, n_dates=70, third_track=True)
    return root


def _copy_session(tmp_path, long_data, component="timeseries", **extra):
    write_config(tmp_path, long_data, **extra)
    return nb.session(component, config=tmp_path / "orbitkit.toml", quiet=True)


def test_prepare_split_tracks_and_blocks(tmp_path, long_data):
    S = _copy_session(tmp_path, long_data)
    T = ts.get(S, verbose=False)
    n = len(T.obs)
    # chronological, disjoint, history first
    assert T.idx_train.max() < T.idx_val.min() <= T.idx_val.max() < T.idx_test.min()
    assert T.tpos.min() >= T.Lmax
    assert T.obs["date"].is_monotonic_increasing
    # the partial third track was dropped, the other two calibrated
    assert T.obs["track"].nunique() == 2
    assert set(T.thresholds) == set(T.obs["track"])
    assert T.strategy in ("aoi", "block")
    ds = T.dataset("aoi", T.lookbacks[0])
    assert ds["xs"].shape[1] == T.lookbacks[0]
    assert ds["m_tr"].sum() == len(T.idx_train)
    # standardised with training statistics only
    assert abs(float(ds["xs"][ds["m_tr"]].mean())) < 0.2
    # totals of the true fractions give back the observed areas
    tot = T.totals(ds["y"][ds["m_te"]], ds, ds["m_te"])
    assert np.allclose(tot.values, T.y_total[tot.index], rtol=1e-4)
    if "block" in T.Y:
        db = T.dataset("block", T.lookbacks[0])
        tb = T.totals(db["y"][db["m_te"]], db, db["m_te"])
        assert np.allclose(tb.values, T.y_total[tb.index], rtol=1e-3)
    assert n == len(T.obs)


def test_cache_is_reused_and_invalidated(tmp_path, long_data):
    S = _copy_session(tmp_path, long_data)
    T1 = ts.get(S, verbose=False)
    T2 = ts.get(_copy_session(tmp_path, long_data), verbose=False)
    assert T1.key == T2.key and T2.strategy == T1.strategy
    S3 = _copy_session(tmp_path, long_data, ts={"lookbacks": [3]})
    T3 = ts.get(S3, verbose=False)
    assert T3.lookbacks == [3]


def test_baselines_and_models_end_to_end(tmp_path, long_data, monkeypatch):
    S = _copy_session(tmp_path, long_data, models={"ts": FAST})
    T = ts.get(S, verbose=False)
    for name, (v, t, info) in baselines.all_baselines(T).items():
        ts.save_result(S, T, name, "baseline", v, t, info)
    p = T.obs["same_track_pos"].values
    assert all(T.obs["track"].iat[p[i]] == T.obs["track"].iat[i] for i in T.idx_test if p[i] != i - 1)
    from orbitkit.runtime import preset
    pr = preset(S.cfg, "ts")
    assert pr["max_epochs"] == 5
    best = C.search(T, "Random Forest", C.rf_estimator(0), dict(C.RF_SPACE, n_estimators=[20]), 2, 500, 0,
                    verbose=False)
    imp = E.permutation_importance(T, best["ds"], C.tab_predictor(best), best["ds"]["m_te"], n_repeats=2)
    assert "flood history" in set(imp["group"])
    ts.save_model(S, "Random Forest", best["model"])
    ts.save_result(S, T, "Random Forest", "conventional", best["val"], best["test"],
                   {"L": best["L"], "parameters": C.n_parameters(best["model"])}, importance=imp)
    pytest.importorskip("torch")
    from orbitkit.ts import deep as D
    cfg = {"hidden": 8, "layers": 1, "dropout": 0.1, "lr": 1e-3, "wd": 1e-4, "L": T.lookbacks[0]}
    r = D.train_seeds(T, "LSTM", cfg, pr, "cpu", verbose=False)
    ts.save_model(S, "LSTM", r["runs"][0]["model"], seed=1)
    ts.save_result(S, T, "LSTM", "deep learning", r["val"], r["test"], {"L": cfg["L"], "parameters": r["parameters"]},
                   curves=r["curves"], seeds=r["seeds"])
    c, tab = D.tune(T, "1D-CNN", pr, "cpu", 0, verbose=False)
    assert len(tab) == 1 and c["L"] in T.lookbacks

    R = ts.load_results(S)
    assert list(R)[:2] == ["Monthly climatology", "Persistence"]
    table = E.metrics_table(R)
    assert set(table["model"]) >= {"Persistence", "Random Forest", "LSTM"}
    assert table.loc[table["model"] == "Persistence", "Skill_MAE"].iloc[0] == pytest.approx(0)
    dm = E.dm_tests(R, B=50)
    assert len(dm) == len(R) * (len(R) - 1) // 2
    ci = E.bootstrap(R, B=50)
    assert (ci["MAE 95% low"] <= ci["MAE"] + 1e-9).all()
    E.status_table(T, R, S.cfg)
    E.residuals(T, R, [1, 2])
    E.plot_metrics(table)
    E.plot_predictions(T, R)
    E.plot_importance(R)
    E.plot_curves(R)
    assert E.conclusions(table, dm, E.metrics_table(R, "val"))

    meta_p = ts.export(S, T, R)
    meta = json.loads(meta_p.read_text("utf-8"))
    assert meta["task"] == "timeseries" and meta["chosen_on"] == "val"
    assert meta["best_model"] == E.metrics_table(R, "val").sort_values("MAE").iloc[0]["model"]
    assert str(tmp_path) not in meta_p.read_text("utf-8")
    assert (meta_p.parent / "predictions.csv").exists()


def test_modis_only_uses_aoi(tmp_path):
    make_dataset(tmp_path, strategy="FULL_COVERAGE", sources=("MODIS", "GPM"), shape=SMALL, n_dates=8,
                 land_distance=False)
    S = _session(tmp_path)
    T = ts.get(S, verbose=False)
    assert T.scaled and T.strategies == ["aoi"] and T.strategy == "aoi"
    assert not T.thresholds


def test_too_short_series_stops_with_reason(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=12)
    with pytest.raises(nb.KitStop) as e:
        _session(tmp_path)
    assert "30" in e.value.text()


def test_model_component_session_uses_task_folder(tmp_path, long_data):
    write_config(tmp_path, long_data)
    S = nb.session("ts-lstm", config=tmp_path / "orbitkit.toml", quiet=True)
    assert S.component == "ts-lstm" and S.out.name == "timeseries"


@pytest.mark.skipif(__import__("os").environ.get("ORBITKIT_E2E") != "1", reason="set ORBITKIT_E2E=1 to execute the notebooks")
def test_timeseries_notebooks(tmp_path, monkeypatch):
    from test_session import _run_notebooks
    monkeypatch.delenv("ORBITKIT_CACHE", raising=False)
    names = ["ts_02_prepare", "ts_10_baselines", "ts_11_random_forest", "ts_12_svr", "ts_20_lstm", "ts_21_cnn1d",
             "ts_90_evaluate", "ts_99_export"]
    kit = _run_notebooks(tmp_path, names, dict(n_dates=60, third_track=True), models={"ts": FAST})
    out = kit / "results" / "timeseries"
    assert len(list((out / "predictions").glob("*.csv"))) == 7
    assert (out / "export" / "meta.json").exists()
    assert (out / "tables" / "ts_metrics_test.csv").exists()
