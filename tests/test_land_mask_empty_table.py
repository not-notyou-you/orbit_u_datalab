"""land_distance tidak boleh ditulis "100% laut" saat tidak ada poligon daratan.

Regresi: tabel reference_land_polygons kosong (atau AOI di luar cakupan yang
dimuat) menghasilkan nol poligon, rasterize_land mengembalikan seluruh grid
False, dan land_distance.tif ditulis dengan seluruh AOI sebagai laut tanpa
satu pun peringatan. Sekarang layer dilewati dengan status "skipped: ..." dan
logger.warning yang menyebut cara mengisi tabelnya.
"""
from __future__ import annotations

import logging

import pytest
from rasterio.transform import Affine
from sqlalchemy import text

from etl import land_mask as lm
from etl.reference_layers import _ensure_land

BBOX = (106.70, -6.45, 106.90, -6.30)
TRANSFORM = Affine(0.001, 0.0, BBOX[0], 0.0, -0.001, BBOX[3])
SHAPE = (150, 200)


def _run(tmp_path, monkeypatch, *, has_rows):
    monkeypatch.setattr(lm, "fetch_land_geometries", lambda bbox, url: [])
    monkeypatch.setattr(lm, "land_table_has_rows", lambda url: has_rows)
    masks = tmp_path / "masks"
    status = _ensure_land(masks, BBOX, TRANSFORM, SHAPE, "postgresql://x", False)
    return masks, status


def test_tabel_kosong_dilewati_dengan_peringatan(tmp_path, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        masks, status = _run(tmp_path, monkeypatch, has_rows=False)
    assert status.startswith("skipped:")
    assert "kosong" in status and "ogr2ogr" in status
    assert not (masks / f"{lm.LAND_DISTANCE_STEM}.tif").exists()
    assert any("023_reference_land_polygons.sql" in r.getMessage()
               for r in caplog.records if r.levelno == logging.WARNING)


def test_tabel_berisi_tapi_aoi_tanpa_daratan_juga_dilewati(tmp_path, monkeypatch, caplog):
    with caplog.at_level(logging.WARNING):
        masks, status = _run(tmp_path, monkeypatch, has_rows=True)
    assert status.startswith("skipped:")
    assert "tidak ada poligon daratan" in status
    assert not (masks / f"{lm.LAND_DISTANCE_STEM}.tif").exists()
    assert not (masks / f"{lm.LAND_DISTANCE_STEM}.png").exists()
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_land_table_has_rows_membedakan_kosong_dan_berisi(db_client, monkeypatch):
    url = db_client._engine.url.render_as_string(hide_password=False)
    table = "uji_land_polygons_kosong"
    monkeypatch.setattr(lm, "LAND_TABLE", table)
    with db_client._engine.begin() as con:
        con.execute(text(f"DROP TABLE IF EXISTS {table}"))
    try:
        assert lm.land_table_has_rows(url) is False  # tabel belum ada
        with db_client._engine.begin() as con:
            con.execute(text(
                f"CREATE TABLE {table} (gid SERIAL PRIMARY KEY, "
                "geom GEOMETRY(MultiPolygon, 4326))"
            ))
        assert lm.land_table_has_rows(url) is False  # ada tapi kosong
        with db_client._engine.begin() as con:
            con.execute(text(
                f"INSERT INTO {table} (geom) VALUES (ST_Multi("
                "ST_MakeEnvelope(106.7, -6.45, 106.9, -6.3, 4326)))"
            ))
        assert lm.land_table_has_rows(url) is True
    finally:
        with db_client._engine.begin() as con:
            con.execute(text(f"DROP TABLE IF EXISTS {table}"))
