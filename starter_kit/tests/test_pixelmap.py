"""Pixel-map task on synthetic downloads."""

from __future__ import annotations

import json
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest

from conftest import write_config
from fixtures import make_dataset
from orbitkit import nb, px
from orbitkit.px import baselines as B, evaluate as E, tabular as RF

SMALL = (32, 40)
FAST = {"samples_per_scene": 400, "val_samples": 2000, "rf_n_iter": 1, "rf_tune_n": 1500, "rf_cv_max": 2,
        "epochs": 2, "steps_per_epoch": 3, "val_every": 1, "batch": 4, "bootstrap": 30, "fit_train_scenes": 2,
        "norm_scenes": 2, "norm_samples": 2000, "cnn_ch": 8, "cnn_dilations": [1, 2], "tt_dim": 16, "tt_heads": 2,
        "tt_depth": 1, "tile": 32, "tile_overlap": 4}


@pytest.fixture(autouse=True)
def _no_show(monkeypatch):
    monkeypatch.setattr(plt, "show", lambda *a, **k: plt.close("all"))


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    root = tmp_path_factory.mktemp("px_data")
    make_dataset(root, shape=SMALL, n_dates=30)   # 30: the test scenes have water outside permanent water
    return root


def _session(tmp_path, folder, component="pixelmap", **extra):
    write_config(tmp_path, folder, models={"px": FAST}, **extra)
    return nb.session(component, config=tmp_path / "orbitkit.toml", quiet=True)


# --------------------------------------------------------------------------- helpers

def test_auto_patch_and_nan_uniform():
    assert px.auto_patch((300, 500)) == 64
    assert px.auto_patch((40, 50)) == 32
    assert px.auto_patch((24, 100)) == 16
    a = np.full((5, 5), np.nan, np.float32)
    a[1, 1], a[3, 3] = 1.0, 3.0
    m = px.nan_uniform(a, 3)
    assert m[2, 2] == pytest.approx(2.0)          # NaN neighbours are ignored, not counted as 0
    assert np.isnan(m[0, 4])                      # no valid neighbour at all


# --------------------------------------------------------------------------- preparation

def test_prepare_split_permanent_and_no_leak(tmp_path, data):
    S = _session(tmp_path, data)
    P = px.get(S, verbose=False)
    # chronological, disjoint, every target has a previous scene
    assert min(P.train_k) >= 1
    assert max(P.train_k) < min(P.val_k) <= max(P.val_k) < min(P.test_k)
    assert max(P.test_k) == P.N - 1
    # permanent water and history use training scenes only
    k0 = P.train_k[-1] + 1
    w = P.water[:k0].astype(np.float32)
    freq = np.nansum(w, 0) / np.maximum(np.isfinite(w).sum(0), 1)
    assert np.allclose(np.nan_to_num(P.hist[k0].astype(np.float32)), freq, atol=2e-3)
    assert not (P.permanent & ~P.land).any()
    # the SAR of the target scene is never an input
    x = P.seq(P.test_k[0]).astype(np.float32)
    for c in ("water", "water_valid", "sig"):
        if c in P.channels:
            assert not x[-1, P.channels.index(c)].any()
    assert x[-2, P.channels.index("water")].any()
    X, y, idx = P.table(P.test_k[0])
    prev = P.prev_filled(P.test_k[0]).ravel()[idx]
    assert np.allclose(X[:, P.features.index("prev_water")], prev)
    # one shared validation pool
    assert len(P.y_val) == len(P.val_pool) <= FAST["val_samples"]
    assert np.array_equal(P.val_probs(P.persistence), P.val_probs(P.persistence))


def test_modis_only_has_no_sar_inputs(tmp_path):
    make_dataset(tmp_path, strategy="FULL_COVERAGE", sources=("MODIS", "GPM"), shape=SMALL, n_dates=14,
                 land_distance=False)
    S = _session(tmp_path, tmp_path)
    P = px.get(S, verbose=False)
    assert not P.is_sar
    assert "prev_sig" not in P.features and "sig" not in P.channels
    assert "land_dist" not in P.features


def test_too_few_scenes_stop_with_reason(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=4)
    with pytest.raises(nb.KitStop):
        _session(tmp_path, tmp_path)


def test_model_component_uses_pixelmap_folder(tmp_path, data):
    S = _session(tmp_path, data, component="px-rf")
    assert S.out.name == "pixelmap"


# --------------------------------------------------------------------------- evaluation helpers

def _fake_results(P, models):
    R = {}
    for name, (kind, fn, params) in models.items():
        R[name] = {"info": {"name": name, "kind": kind, "threshold": 0.5, "parameters": params, "val_PR_AUC": 0.5,
                            "train_PR_AUC": 0.9, "val_F1": 0.5, "train_F1": 0.9},
                   "maps": {k: fn(k) for k in P.test_k}, "curves": None}
    return R


def test_decision_rule_prefers_simpler_equivalent_model(tmp_path, data):
    P = px.get(_session(tmp_path, data), verbose=False)
    rng = np.random.default_rng(0)

    def good(k):
        y = P.target(k)[0].astype(np.float32)
        return np.clip(0.7 * y + 0.3 * rng.random(y.shape), 0, 1)
    maps = {k: good(k) for k in P.test_k}
    R = _fake_results(P, {"Persistence": ("baseline", P.persistence, 0),
                          "Big": ("deep learning", lambda k: maps[k], 10_000),
                          "Small": ("conventional", lambda k: maps[k], 10)})
    pool = E.test_pool(P, R)
    main, sub = E.metrics_tables(P, R, pool)
    assert {"all pixels", "dynamic (not permanent water)", "new flood (dry before)"} == set(sub["subset"])
    assert main.loc["Big", "PR_AUC"] == pytest.approx(main.loc["Small", "PR_AUC"])
    ci, boot = E.bootstrap(pool, R, B=30)
    c = ci.dropna()
    assert len(c) and (c["low"] <= c["high"] + 1e-12).all()
    rec, diffs, notes = E.decide(main, boot)
    assert rec == "Small"
    assert diffs.set_index("other").loc["Small", "verdict"] == "equivalent"
    # no water outside permanent water in the test scenes: fall back to PR-AUC on all pixels
    rec2, _, notes2 = E.decide(main.assign(PR_AUC_dynamic=np.nan), boot)
    assert rec2 == "Small" and "undefined" in notes2[0]
    # the bootstrap pool is thinned but keeps working
    ci2, _ = E.bootstrap(pool, R, B=10, max_px=500)
    assert len(ci2) == len(ci)


def test_new_flood_subset(tmp_path, data):
    P = px.get(_session(tmp_path, data), verbose=False)
    R = _fake_results(P, {"Persistence": ("baseline", P.persistence, 0)})
    pool = E.test_pool(P, R)
    assert not (pool["new"] & ~pool["dry_before"]).any()
    assert (pool["y"][pool["new"]] == 1).all()
    main, _ = E.metrics_tables(P, R, pool)
    # persistence cannot see a pixel turn to water (filled gaps aside)
    if pool["new"].any():
        assert main.loc["Persistence", "Recall_new"] == pytest.approx(0, abs=0.05)


# --------------------------------------------------------------------------- end to end

def test_pixelmap_end_to_end(tmp_path, data):
    S = _session(tmp_path, data)
    P = px.get(S, verbose=False)
    from orbitkit.runtime import preset
    pr = preset(S.cfg, "px")
    assert pr["epochs"] == 2
    rec = px.save_result(S, P, "Persistence", "baseline", B.persistence(P), {"parameters": 0}, fixed_threshold=0.5)
    assert rec["threshold"] == 0.5
    r = RF.train(P, pr, 0, verbose=False)
    assert set(r["importance"]["feature"]) == set(P.features)
    px.save_model(S, "Random Forest", r["model"])
    px.save_result(S, P, "Random Forest", "conventional", RF.prob_fn(P, r["model"]), {"parameters": r["parameters"]})
    pytest.importorskip("torch")
    from orbitkit import dl
    from orbitkit.px import deep as D
    for name in ("ContextCNN", "Transformer"):
        m, h, secs = D.train(name, P, pr, "cpu", 0, verbose=False)
        assert len(h) == 2 and h["val_PR_AUC"].notna().all()
        p = D.prob_fn(P, m, "cpu", pr)(P.test_k[0])
        assert p.shape == (P.H, P.W) and np.isfinite(p).all() and 0 <= p.min() and p.max() <= 1
        px.save_model(S, name, m)
        px.save_result(S, P, name, "deep learning", D.prob_fn(P, m, "cpu", pr), {"parameters": dl.n_parameters(m)},
                       history=h)

    R = px.load_results(S, P)
    assert list(R) == ["Persistence", "Random Forest", "ContextCNN", "Transformer"]
    pool = E.test_pool(P, R)
    main, sub = E.metrics_tables(P, R, pool)
    assert main["PR_AUC_dynamic"].notna().all()
    assert len(E.per_scene(P, R)) == len(P.test_k) * len(R)
    ci, boot = E.bootstrap(pool, R, B=20)
    best, diffs, notes = E.decide(main, boot)
    assert best in R and best != "Persistence"
    fit = E.fit_table(R, main)
    assert fit.set_index("model").loc["Persistence", "diagnosis"].startswith("baseline")
    area, per, cells = E.area_tables(P, R)
    assert set(area["scale"].str.split().str[0]) == {"scene", "cell"}
    assert np.allclose(per["observed km2"], [float(P.px_area[(P.target(k)[0] == 1) & P.target(k)[1]].sum())
                                             for k in P.test_k])
    E.plot_metrics(main, ci)
    E.plot_pr_curves(pool, R)
    E.plot_fit(fit)
    E.plot_maps(P, R)
    E.plot_errors(P, R, best)
    E.plot_area(cells, R)
    E.plot_curves(R)
    lines = E.conclusions(main, fit, area, best, notes, n_test=1)
    assert lines[0].startswith("Only 1 test scene")

    meta_p = px.export(S, P, R)
    text = meta_p.read_text("utf-8")
    meta = json.loads(text)
    assert meta["task"] == "pixelmap" and meta["chosen_on"] == "val"
    assert meta["best_model"] == max(R, key=lambda n: R[n]["info"]["val_PR_AUC"])
    assert str(tmp_path) not in text and str(data) not in text
    assert list(meta_p.parent.glob("probability_*.tif"))
    # results of another run (other test scenes) are skipped, not mixed in
    info = json.loads((px.out_dir(S, "predictions") / "persistence.json").read_text("utf-8"))
    info["test_scenes"] = [0]
    (px.out_dir(S, "predictions") / "persistence.json").write_text(json.dumps(info), "utf-8")
    assert "Persistence" not in px.load_results(S, P)


@pytest.mark.skipif(os.environ.get("ORBITKIT_E2E") != "1", reason="set ORBITKIT_E2E=1 to execute the notebooks")
def test_pixelmap_notebooks(tmp_path, monkeypatch):
    from test_session import _run_notebooks
    monkeypatch.delenv("ORBITKIT_CACHE", raising=False)
    names = ["px_02_prepare", "px_10_persistence", "px_11_random_forest", "px_20_contextcnn", "px_21_transformer",
             "px_90_evaluate", "px_99_export"]
    kit = _run_notebooks(tmp_path, names, dict(n_dates=30), models={"px": FAST})
    out = kit / "results" / "pixelmap"
    assert len(list((out / "predictions").glob("*.npz"))) == 4
    assert (out / "export" / "meta.json").exists()
    assert (out / "tables" / "px_metrics_test.csv").exists()
    assert pd.read_csv(out / "tables" / "px_metrics_test.csv").shape[0] == 4
