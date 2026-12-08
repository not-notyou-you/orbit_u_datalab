"""Notebook session and EDA on synthetic downloads; optional end-to-end notebook runs."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pytest

from conftest import KIT, write_config
from fixtures import make_dataset, make_gold
from orbitkit import eda, nb

SMALL = (24, 32)
EDA_STEPS = ["land_mask", "composition", "coverage_maps", "area_series", "descriptive", "distribution",
             "trend_anomalies", "seasonality", "decomposition", "stationarity", "autocorrelation",
             "rain_relation", "feature_correlation", "tracks", "frequency", "extreme_maps", "scene_grid",
             "scene_detail", "change_detection", "gaps", "class_balance", "s1_vs_modis", "case_study", "summary"]


@pytest.fixture(autouse=True)
def _no_show(monkeypatch):
    monkeypatch.setattr(plt, "show", lambda *a, **k: plt.close("all"))


def _session(tmp_path, component="eda", **cfg_extra):
    write_config(tmp_path, tmp_path, **cfg_extra)
    return nb.session(component, config=tmp_path / "orbitkit.toml", quiet=True)


CASES = {
    "hybrid_s1_tracks": dict(strategy="HYBRID", n_dates=16, third_track=True),
    "modis_gpm_full_coverage": dict(strategy="FULL_COVERAGE", sources=("MODIS", "GPM"), n_dates=6,
                                    land_distance=False),
    "legacy_grid_variants": dict(layout="legacy", n_dates=6, grid_variants=True, land_distance=False),
    "s1_only_zip": dict(strategy=None, sources=("SENTINEL1",), n_dates=6, zip_as="s1.zip"),
}


@pytest.mark.parametrize("case", list(CASES))
def test_eda_runs_or_skips_on_every_variation(tmp_path, case, capsys):
    make_dataset(tmp_path, shape=SMALL, **CASES[case])
    S = _session(tmp_path)
    assert S.table["use"].sum() >= 2
    assert S.land.land.any()
    eda.prepare(S)
    for step in EDA_STEPS:
        getattr(eda, step)(S)
    out = capsys.readouterr().out
    assert (S.out / "tables" / "eda_summary.csv").exists()
    assert len(list((S.out / "figures").glob("*.png"))) >= 8
    if not any(S.stack.has(c) for c in eda.RAIN_COLS):
        assert "[skipped] rain" in out


def test_session_meta_records_no_private_paths(tmp_path):
    from orbitkit.export import write_meta
    make_dataset(tmp_path, shape=SMALL, n_dates=5)
    S = _session(tmp_path)
    text = write_meta(tmp_path / "out", "eda", "-", S=S).read_text("utf-8")
    assert str(tmp_path.as_posix()) not in text.replace("\\\\", "/") and str(tmp_path) not in text
    assert '"series": "HYBRID/PROCESSED"' in text


def test_gold_session(tmp_path):
    make_gold(tmp_path, shape=SMALL, n_dates=5)
    S = _session(tmp_path)
    assert S.series.strategy == "GOLD"
    assert S.label.source == "s1_vv"


def test_partial_track_is_dropped(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=16, third_track=True)
    S = _session(tmp_path)
    dropped = S.cfg.get("filter.drop_tracks")
    assert len(dropped) == 1
    assert not S.table.loc[S.table["track"].isin(dropped), "use"].any()


def test_full_coverage_uses_same_day_s1_only(tmp_path):
    make_dataset(tmp_path, strategy="FULL_COVERAGE", shape=SMALL, n_dates=5)
    S = _session(tmp_path)
    used = S.table[S.table["use"]]
    assert len(used) == 5
    assert (used["s1_offset_days"].fillna(0) == 0).all()


def test_label_overrides(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=6)
    S = _session(tmp_path, label={"source": "modis_flood"})
    assert S.label.source == "modis_flood" and S.label.layer == "flood_water"


def test_kitstop_when_component_cannot_run(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=5)
    with pytest.raises(nb.KitStop) as e:
        _session(tmp_path, component="timeseries")
    text = e.value.text()
    assert "cannot run" in text and "What to do" in text
    assert e.value._render_traceback_()[1].startswith("ORBIT-U")


def test_kitstop_without_config(tmp_path):
    with pytest.raises(nb.KitStop, match="orbitkit.toml"):
        nb.session("eda")


def test_kitstop_bad_folder(tmp_path):
    write_config(tmp_path, tmp_path / "missing")
    with pytest.raises(nb.KitStop, match="not found"):
        nb.session("eda", config=tmp_path / "orbitkit.toml")


def test_cache_reused(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=5)
    S1 = _session(tmp_path)
    p = Path(S1.stack.path)
    m0 = max(f.stat().st_mtime_ns for f in p.glob("*.npy"))
    S2 = _session(tmp_path)
    assert Path(S2.stack.path) == p
    assert max(f.stat().st_mtime_ns for f in p.glob("*.npy")) == m0
    assert np.allclose(np.nan_to_num(S1.water(0)), np.nan_to_num(S2.water(0)))


def test_check_and_init_helpers(tmp_path, capsys):
    make_dataset(tmp_path / "data", shape=SMALL, n_dates=5)
    prof, table = nb.check(tmp_path / "data")
    assert prof.chosen_series == "HYBRID/PROCESSED" and len(table) == 5
    assert "Components" in capsys.readouterr().out
    with pytest.raises(nb.KitStop):
        nb.check(None)


def test_cli_check_and_init(tmp_path, capsys):
    from orbitkit.__main__ import main
    make_dataset(tmp_path / "data", shape=SMALL, n_dates=5)
    assert main(["check", str(tmp_path / "data")]) == 0
    out = capsys.readouterr().out
    assert "HYBRID/PROCESSED" in out and "Why some components cannot run" in out
    target = tmp_path / "orbitkit.toml"
    assert main(["init", str(tmp_path / "data"), "--output", str(target)]) == 0
    from orbitkit import config
    cfg = config.load(target)
    assert cfg.data_folder() == (tmp_path / "data").resolve()
    assert main(["init", str(tmp_path / "data"), "--output", str(target)]) == 1   # no overwrite
    assert main(["check", str(tmp_path / "nope")]) == 2


# --------------------------------------------------------------------------- notebooks end to end

E2E = os.environ.get("ORBITKIT_E2E") == "1"


def _run_notebooks(tmp_path, names, data_kwargs, **cfg_extra):
    import sys
    import nbformat
    from nbclient import NotebookClient
    sys.path.insert(0, str(KIT / "tools"))
    import nbbuild
    kit = tmp_path / "kit"
    shutil.copytree(KIT, kit, ignore=shutil.ignore_patterns("cache", "results", "__pycache__", "tests",
                                                            "notebooks", "orbitkit.toml"))
    nbbuild.build_all(kit / "notebooks")
    make_dataset(tmp_path / "data", shape=SMALL, **data_kwargs)
    write_config(kit, tmp_path / "data", **cfg_extra)
    for n in names:
        book = nbformat.read(kit / "notebooks" / f"{n}.ipynb", 4)
        NotebookClient(book, timeout=900, kernel_name="python3",
                       resources={"metadata": {"path": str(kit / "notebooks")}}).execute()
    return kit


@pytest.mark.skipif(not E2E, reason="set ORBITKIT_E2E=1 to execute the notebooks")
@pytest.mark.parametrize("case", ["hybrid_s1_tracks", "modis_gpm_full_coverage"])
def test_notebooks_00_01(tmp_path, monkeypatch, case):
    monkeypatch.delenv("ORBITKIT_CACHE", raising=False)
    kit = _run_notebooks(tmp_path, ["00_check_data", "01_eda"], CASES[case])
    assert (kit / "results" / "eda" / "tables" / "eda_summary.csv").exists()
