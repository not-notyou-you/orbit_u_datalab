"""The data profile across DataLab output variations."""

from __future__ import annotations

import zipfile
from datetime import date

import numpy as np
import pytest

from fixtures import make_dataset, make_gold
from orbitkit.profile import build_profile
from orbitkit.rules import evaluate, load_manifest
from orbitkit.scan import UNZIP_DIRNAME, scan

SMALL = (24, 32)
M = load_manifest()


def _profile(root, **kw):
    prof, obs, df = build_profile(root, manifest=M, **kw)
    return prof, obs, df


@pytest.mark.parametrize("strategy,layout,suffix", [
    ("HYBRID", "strategy", "hybrid"),
    ("CO_OCCURRENCE", "strategy", "cooccurrence"),
    ("HYBRID", "legacy", None),
])
def test_strategies_and_layouts(tmp_path, strategy, layout, suffix):
    make_dataset(tmp_path, strategy=strategy, layout=layout, shape=SMALL, n_dates=6)
    prof, obs, df = _profile(tmp_path)
    assert prof.chosen_series == f"{strategy}/PROCESSED"
    s = prof.series_by_id()
    assert s.layouts == [layout]
    assert s.n_files == 6
    assert "s1_vv" in s.label_sources and "modis_flood" in s.label_sources
    assert {o.layout for o in obs} == {layout}
    if suffix:
        assert all(o.strategy == strategy for o in obs)


def test_full_coverage_borrowed_s1(tmp_path):
    make_dataset(tmp_path, strategy="FULL_COVERAGE", shape=SMALL, n_dates=6)
    prof, _, df = _profile(tmp_path)
    s = prof.series_by_id()
    assert s.strategy == "FULL_COVERAGE"
    # daily files, but only same-day Sentinel-1 counts as a label
    assert s.n_files > s.n_obs["s1_vv"]
    assert s.n_obs["s1_vv"] == 6
    assert any(i.code == "full_coverage" for i in prof.issues)


def test_modis_gpm_only(tmp_path):
    make_dataset(tmp_path, strategy="FULL_COVERAGE", sources=("MODIS", "GPM"), shape=SMALL, n_dates=6,
                 land_distance=False)
    prof, _, _ = _profile(tmp_path)
    s = prof.series_by_id()
    assert s.label_sources == ["modis_flood"]
    assert "sentinel1/VV" not in s.layers
    assert any(i.code == "modis_labels" for i in prof.issues)
    assert not any(i.code == "full_coverage" for i in prof.issues)
    assert any(i.code == "no_land_distance" for i in prof.issues)


def test_s1_only_single_source_flat(tmp_path):
    make_dataset(tmp_path, strategy=None, sources=("SENTINEL1",), shape=SMALL, n_dates=6)
    prof, _, _ = _profile(tmp_path)
    s = prof.series_by_id()
    assert s.id == "SINGLE_SOURCE/PROCESSED"
    assert s.layouts == ["flat"]
    assert s.label_sources[0] == "s1_vv" and "modis_flood" not in s.label_sources
    assert not any(l.startswith("gpm/") for l in s.layers)


def test_raw_and_processed_both_present(tmp_path):
    make_dataset(tmp_path, levels=("RAW", "PROCESSED"), shape=SMALL, n_dates=5)
    prof, _, _ = _profile(tmp_path)
    ids = sorted(s.id for s in prof.series)
    assert ids == ["HYBRID/PROCESSED", "HYBRID/RAW"]
    assert prof.chosen_series == "HYBRID/PROCESSED"
    raw = prof.series_by_id("HYBRID/RAW")
    assert "gpm/rainfall_daily" in raw.layers
    assert "gpm/rainfall_7d" in prof.series_by_id().layers
    assert any(i.code == "several_series" for i in prof.issues)
    prof2, _, _ = _profile(tmp_path, series="HYBRID/RAW")
    assert prof2.chosen_series == "HYBRID/RAW"


def test_missing_series_is_reported(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=4)
    prof, _, _ = _profile(tmp_path, series="CO_OCCURRENCE/RAW")
    assert any(i.code == "series_missing" for i in prof.issues)


def test_tracks_detected(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=12, third_track=True)
    prof, _, _ = _profile(tmp_path)
    tracks = {t["track"]: t for t in prof.series_by_id().tracks}
    assert len(tracks) == 3
    dirs = {t["direction"] for t in tracks.values()}
    assert dirs == {"ascending", "descending"}
    assert {t["rel_orbit"] for t in tracks.values()} >= {112, 134, 61}
    partial = [t for t in tracks.values() if t["median_coverage"] < 0.8]
    assert len(partial) == 1


def test_grid_variants_flagged(tmp_path):
    make_dataset(tmp_path, layout="legacy", shape=SMALL, n_dates=5, grid_variants=True, land_distance=False)
    prof, _, _ = _profile(tmp_path)
    g = prof.series_by_id().grid
    assert g["n_variants"] > 1 and not g["consistent"]
    assert any(i.code == "grid_variants" for i in prof.issues)


def test_reference_rasters(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=4, land_distance=True, water_occurrence=True)
    prof, _, _ = _profile(tmp_path)
    assert prof.reference.get("land_distance", "").endswith("land_distance.tif")
    assert prof.reference.get("water_occurrence", "").endswith("water_occurrence.tif")


def test_gold_cogs(tmp_path):
    make_gold(tmp_path, shape=SMALL, n_dates=5)
    prof, _, _ = _profile(tmp_path)
    s = prof.series_by_id()
    assert s.strategy == "GOLD"
    assert "s1_vv" in s.label_sources
    assert s.n_obs["s1_vv"] == 5


def test_empty_folder(tmp_path):
    (tmp_path / "nothing").mkdir()
    prof, _, df = _profile(tmp_path / "nothing")
    assert prof.series == [] and prof.chosen_series is None
    assert prof.issues[0].code == "no_data"
    data_comps = [c for c in prof.components if M["components"][c]["task"] in ("eda", "timeseries", "pixelmap")]
    assert data_comps and not any(prof.components[c]["ok"] for c in data_comps)


def test_zip_extracted_once_and_raw_ignored(tmp_path):
    z = make_dataset(tmp_path, strategy=None, sources=("SENTINEL1",), shape=SMALL, n_dates=4, zip_as="s1.zip")
    # a Sentinel-1 SAFE archive and a raw/ folder must never be opened
    raw = tmp_path / "raw"
    raw.mkdir()
    with zipfile.ZipFile(raw / "inner.zip", "w") as zf:
        zf.writestr("fusion/fusion_20230101_processed.h5", b"not read")
    with zipfile.ZipFile(tmp_path / "S1A_IW_GRDH_1SDV_20230101T000000_20230101T000025_046000_000000_0000.SAFE.zip", "w") as zf:
        zf.writestr("x/fusion_20230102_processed.h5", b"not read")
    res = scan(tmp_path)
    assert [p.name for p in res.zips] == ["s1.zip"]
    assert len(res.fusion) == 4
    assert (z.parent / UNZIP_DIRNAME / "s1").is_dir()
    assert not (raw / UNZIP_DIRNAME).exists()
    stamp = z.parent / UNZIP_DIRNAME / "s1" / ".orbitkit_zip.json"
    m0 = stamp.stat().st_mtime_ns
    scan(tmp_path)
    assert stamp.stat().st_mtime_ns == m0           # not re-extracted


def test_zip_and_extracted_copy_not_double_counted(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=4)
    ds = tmp_path / "dataset"
    zp = tmp_path / "copy.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        for f in ds.rglob("*.h5"):
            zf.write(f, f.relative_to(ds).as_posix())
    prof, _, _ = _profile(tmp_path)
    assert prof.series_by_id().n_files == 4


def test_partial_files_ignored(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=4)
    (tmp_path / "dataset" / "fusion_20990101_processed.h5.partial").write_bytes(b"x")
    prof, _, _ = _profile(tmp_path)
    assert prof.series_by_id().n_files == 4
    assert any(i.code == "partial_files" for i in prof.issues)


def test_truncated_file_reported(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=4)
    (tmp_path / "dataset" / "fusion_20990101_processed.h5").write_bytes(b"truncated")
    prof, _, _ = _profile(tmp_path)
    assert prof.series_by_id().n_files == 4
    assert any(i.code == "file_unreadable" for i in prof.issues)


# --------------------------------------------------------------------------- component rules

def test_refusals_explain_and_hint(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=6)
    prof, _, _ = _profile(tmp_path)
    c = prof.components
    assert c["eda"]["ok"]
    assert not c["timeseries"]["ok"]
    assert "30" in c["timeseries"]["reasons"][0] and "6" in c["timeseries"]["reasons"][0]
    assert any("longer date range" in h for h in c["timeseries"]["hints"])
    # models inherit the task's refusal
    assert not c["ts-rf"]["ok"]
    assert c["pixelmap"]["ok"] is False          # 6 < 8


def test_patch_models_need_a_big_enough_grid(tmp_path):
    make_dataset(tmp_path, shape=(20, 20), n_dates=12)
    prof, _, _ = _profile(tmp_path)
    v = evaluate(M, "px-contextcnn", prof, grid_hw=(12, 20))
    assert not v.ok
    assert any("pixels" in r for r in v.reasons)
    assert evaluate(M, "px-contextcnn", prof, grid_hw=(20, 20)).ok     # 16 px patches fit
    rf = evaluate(M, "px-rf", prof, grid_hw=(12, 20))
    assert not any("pixels" in r for r in rf.reasons)   # pixel RF has no patch-size need


def test_profile_cache_outside_data_folder(tmp_path):
    make_dataset(tmp_path, shape=SMALL, n_dates=4)
    _profile(tmp_path)
    leftovers = [p for p in tmp_path.rglob(".orbitkit*")]
    assert leftovers == []
    assert list((tmp_path / "_kitcache" / "profile").glob("*.json"))


# --------------------------------------------------------------------------- D15 level folders

def _touch(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def test_d15_raw_level_folders_are_read(tmp_path):
    ds = tmp_path / "7_Depok"
    _touch(ds / "modis" / "RAW" / "modis_20260801_flood.tif")
    _touch(ds / "modis" / "PROCESSED" / "modis_20260801_ndvi.tif")
    _touch(ds / "gpm-imerg" / "RAW" / "gpm_rain_24h_20260801.tif")
    _touch(ds / "sentinel-1" / "RAW" / "S1D_IW_GRDH_1SDV_20261203T111409_20_calibrated_VV_crop.tif")
    # raw downloads stay skipped: granule cache, the older {date}/raw/ tier, previews
    _touch(ds / "_granule_cache" / "modis" / "modis_20260802_flood.tif")
    _touch(ds / "20260803" / "raw" / "sentinel1" / "x.SAFE" /
           "S1A_IW_GRDH_1SDV_20260803T111409_20_calibrated_VV.tif")
    _touch(ds / "preview" / "RAW" / "modis_20260804_flood.tif")
    res = scan(tmp_path, extract=False)
    got = {(g.path.name, g.level) for g in res.gold}
    assert got == {("modis_20260801_flood.tif", "RAW"), ("modis_20260801_ndvi.tif", "PROCESSED"),
                   ("gpm_rain_24h_20260801.tif", "RAW"),
                   ("S1D_IW_GRDH_1SDV_20261203T111409_20_calibrated_VV_crop.tif", "RAW")}


def test_d15_raw_level_folders_extracted_from_zip(tmp_path):
    from orbitkit.scan import _wanted_member
    assert _wanted_member("modis/RAW/modis_20260801_flood.tif")
    assert _wanted_member("gpm-imerg\\RAW\\gpm_rain_7d_20260801.tif")
    assert _wanted_member("sentinel-1/RAW/S1A_IW_GRDH_1SDV_20260801T111409_20_calibrated_VH_crop.tif")
    assert not _wanted_member("_granule_cache/modis/modis_20260801_flood.tif")
    assert not _wanted_member("20260801/raw/sentinel1/x.SAFE/S1A_IW_GRDH_1SDV_20260801T111409_20_calibrated_VV.tif")
    assert not _wanted_member("RAW/modis_20260801_flood.tif")        # a raw/ folder not under a source
    with zipfile.ZipFile(tmp_path / "ds_raw.zip", "w") as zf:
        zf.writestr("modis/RAW/modis_20260801_flood.tif", b"x")
        zf.writestr("_granule_cache/modis/MCDWD_L3_NRT.A2026328.h28v09.061.hdf", b"x")
    res = scan(tmp_path)
    assert [g.level for g in res.gold] == ["RAW"]
    assert not list(tmp_path.rglob("*.hdf"))


def test_d15_raw_gold_profile_has_observations(tmp_path):
    """A GOLD download moved into the D15 layout ({source}/RAW/) gives a RAW series with labels."""
    import shutil
    src = make_gold(tmp_path / "src", shape=SMALL, n_dates=4)
    ds = tmp_path / "ds"
    for f in src.rglob("*.tif"):
        if f.name.startswith("S1"):
            dest = ds / "sentinel-1" / "RAW" / f.name.replace("_lee.tif", "_crop.tif")
        elif f.name.startswith("gpm"):
            dest = ds / "gpm-imerg" / "RAW" / f.name
        else:
            dest = ds / "modis" / "RAW" / f.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, dest)
    prof, _, _ = _profile(ds)
    s = prof.series_by_id()
    assert s is not None and s.level == "RAW"
    assert s.n_obs.get("s1_vv", 0) == 4 and s.n_obs.get("modis_flood", 0) >= 1
    assert prof.components["eda"]["ok"]


def test_gold_grid_ignores_coarse_rain_grid(tmp_path):
    """IMERG files on a ~10 km grid must not become the analysis grid (it was 2 x 2)."""
    import rasterio
    from affine import Affine
    root = make_gold(tmp_path, shape=(40, 48), n_dates=10)
    for f in root.rglob("gpm_rain_*.tif"):
        with rasterio.open(f) as src:
            t = src.transform
        f.unlink()
        with rasterio.open(f, "w", driver="GTiff", height=2, width=2, count=1, dtype="float32", crs="EPSG:4326",
                           transform=Affine(t.a * 24, 0, t.c, 0, t.e * 20, t.f), nodata=np.nan) as dst:
            dst.write(np.ones((2, 2), np.float32), 1)
    prof, _, _ = _profile(tmp_path)
    s = prof.series_by_id()
    assert tuple(s.grid["shape"]) == (40, 48)
    assert evaluate(M, "px-contextcnn", prof).ok == evaluate(M, "px-contextcnn", prof, grid_hw=(40, 48)).ok


def test_suspicious_modis_scene_and_observed_share(tmp_path, monkeypatch):
    """A MODIS FLOOD scene whose few valid pixels are all flood is reported, and
    the share of the grid ever observed is in the profile (no pandas FutureWarning)."""
    import warnings
    import rasterio
    monkeypatch.setenv("ORBITKIT_CACHE", str(tmp_path / "cache"))
    root = make_gold(tmp_path / "d", shape=SMALL, n_dates=6)
    files = sorted(root.rglob("modis_*_flood.tif"))
    with rasterio.open(files[2], "r+") as dst:
        f = np.full(SMALL, 255, np.uint8)
        f[:4, :6] = 3                      # 24 valid pixels, all flood
        f[:, 20:] = 255
        dst.write(f, 1)
    for p in files:                        # the right part of the grid is never observed
        with rasterio.open(p, "r+") as dst:
            a = dst.read(1)
            a[:, 28:] = 255
            dst.write(a, 1)
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        prof, _, _ = _profile(root)
    s = prof.series_by_id()
    assert [x["date"].replace("-", "") for x in s.suspicious] == [files[2].name.split("_")[1]]
    assert s.suspicious[0]["water_share"] == 1.0
    assert s.observed_share is not None and s.observed_share < 0.9
    codes = {i.code for i in prof.issues}
    assert {"suspicious_scenes", "partly_observed"} <= codes
