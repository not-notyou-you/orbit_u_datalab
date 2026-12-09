# tests/test_grid_alignment.py
"""
Opsi wizard "sejajarkan grid dengan dataset X" (align_grid_with_dataset_id).

Yang dijaga: grid turunan harus SEJAJAR PIKSEL dengan grid acuan (crs, ukuran
piksel, fase origin sama -- syarat dataset_merge.GridSignature) dan mencakup
AOI baru. Grid yang cuma "mirip" akan lolos dibuat tapi ditolak saat merge.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from etl.dataset_merge import GridSignature
from etl.module9_fusion import aligned_fusion_grid

RES = 9.093969995413719e-05
REF = {
    "crs": "EPSG:4326",
    "width": 1045,
    "height": 1760,
    "transform": [RES, 0.0, 106.71, 0.0, -RES, -6.32],
}


def _sig(grid: dict) -> GridSignature:
    t = grid["transform"]
    return GridSignature(
        crs=grid["crs"], res_x=abs(t[0]), res_y=abs(t[4]),
        phase_x=t[2] % abs(t[0]), phase_y=t[5] % abs(t[4]),
    )


class TestAlignedFusionGrid:

    def test_sejajar_piksel_dan_mencakup_aoi(self):
        aoi = (106.8234, -6.4111, 106.9517, -6.2876)
        g = aligned_fusion_grid(REF, aoi, 5)
        t = g["transform"]
        west, north = t[2], t[5]
        east = west + g["width"] * RES
        south = north - g["height"] * RES
        assert west <= aoi[0] and north >= aoi[3]
        assert east >= aoi[2] and south <= aoi[1]
        # Tidak lebih dari satu piksel berlebih di tiap sisi.
        assert aoi[0] - west < RES and north - aoi[3] < RES
        assert east - aoi[2] < RES and aoi[1] - south < RES
        # Offset terhadap acuan kelipatan bulat piksel.
        col = (west - 106.71) / RES
        row = (-6.32 - north) / RES
        assert abs(col - round(col)) < 1e-6 and abs(row - round(row)) < 1e-6
        assert _sig(g).compatible_with(_sig(REF))
        assert g["aligned_with_dataset_id"] == 5
        assert g["origin"] == "aligned_to_dataset:5"

    def test_aoi_tepat_di_garis_kisi_tidak_bergeser(self):
        """Strip yang batasnya sudah di garis kisi (Depok Timur) tidak boleh
        melebar satu piksel karena galat float."""
        west = 106.71 + 1045 * RES
        aoi = (west, -6.32 - 1760 * RES, west + 1045 * RES, -6.32)
        g = aligned_fusion_grid(REF, aoi, 5)
        assert g["width"] == 1045 and g["height"] == 1760
        assert g["transform"][2] == pytest.approx(west, abs=RES * 1e-6)

    @pytest.mark.parametrize("bad", [
        {"transform": [RES, 0, 1, 0, -RES, 2], "crs": "EPSG:32748"},
        {"transform": "rusak", "crs": "EPSG:4326"},
        {"crs": "EPSG:4326"},
        {"transform": [RES, 0.1, 1, 0, -RES, 2], "crs": "EPSG:4326"},
    ])
    def test_grid_acuan_tidak_sah_ditolak(self, bad):
        with pytest.raises(ValueError):
            aligned_fusion_grid(bad, (106.7, -6.4, 106.8, -6.3), 1)


@pytest.fixture(autouse=True)
def no_job_runner(monkeypatch):
    from etl.dataset_manager import DatasetManager

    monkeypatch.setattr(DatasetManager, "_spawn_job_runner", lambda self, job_id: None)


def _payload(region_id, **overrides) -> dict:
    body = {
        "region_id": region_id,
        "date_start": "2024-01-01",
        "date_end": "2024-01-31",
        "name": "Grid align test",
        "sources": {
            "sentinel1": {"processing": ["PROCESSED"]},
            "gpm": {"processing": ["PROCESSED"]},
        },
        "fusion_strategy": "CO_OCCURRENCE",
    }
    body.update(overrides)
    return body


@pytest.fixture
def reference_dataset(api_client, sample_region, db_client):
    """Dataset acuan COMPLETED dengan grid yang dipaku."""
    resp = api_client.post("/api/datasets", json=_payload(sample_region, name="Grid ref"))
    assert resp.status_code == 201, resp.text
    ref_id = resp.json()["dataset_id"]
    with db_client.session() as sess:
        sess.execute(
            text("UPDATE datasets SET status = 'COMPLETED', fusion_grid = CAST(:g AS JSONB) "
                 "WHERE dataset_id = :id"),
            {"g": json.dumps(REF), "id": ref_id},
        )
    return ref_id


class TestCreateAligned:

    def test_grid_dipaku_saat_dibuat(self, api_client, sample_region, db_client, reference_dataset):
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, align_grid_with_dataset_id=reference_dataset,
        ))
        assert resp.status_code == 201, resp.text
        new_id = resp.json()["dataset_id"]
        with db_client.session() as sess:
            grid = sess.scalar(
                text("SELECT fusion_grid FROM datasets WHERE dataset_id = :id"), {"id": new_id}
            )
        assert grid["aligned_with_dataset_id"] == reference_dataset
        assert _sig(grid).compatible_with(_sig(REF))
        # Mencakup AOI region uji (106.4..107.2, -6.7..-5.9).
        t = grid["transform"]
        assert t[2] <= 106.4 and t[2] + grid["width"] * RES >= 107.2
        assert t[5] >= -5.9 and t[5] - grid["height"] * RES <= -6.7

        detail = api_client.get(f"/api/datasets/{new_id}").json()
        assert detail["grid_aligned_with"] == reference_dataset
        assert detail["has_fusion_grid"] is True
        ref_detail = api_client.get(f"/api/datasets/{reference_dataset}").json()
        assert ref_detail["has_fusion_grid"] is True
        assert ref_detail["grid_aligned_with"] is None

    def test_tanpa_fusi_ditolak(self, api_client, sample_region, reference_dataset):
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, sources={"gpm": {"processing": ["PROCESSED"]}},
            fusion_strategy=None, align_grid_with_dataset_id=reference_dataset,
        ))
        assert resp.status_code == 422, resp.text
        assert "align_grid_with_dataset_id needs a fusion dataset" in resp.text

    def test_acuan_tanpa_grid_ditolak(self, api_client, sample_region, db_client, reference_dataset):
        with db_client.session() as sess:
            sess.execute(text("UPDATE datasets SET fusion_grid = NULL WHERE dataset_id = :id"),
                         {"id": reference_dataset})
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, align_grid_with_dataset_id=reference_dataset,
        ))
        assert resp.status_code == 400, resp.text
        assert "no fusion grid" in resp.text

    def test_acuan_belum_selesai_ditolak(self, api_client, sample_region, db_client, reference_dataset):
        with db_client.session() as sess:
            sess.execute(text("UPDATE datasets SET status = 'PROCESSING' WHERE dataset_id = :id"),
                         {"id": reference_dataset})
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, align_grid_with_dataset_id=reference_dataset,
        ))
        assert resp.status_code == 400, resp.text
        assert "COMPLETED" in resp.text

    def test_acuan_tidak_ada_ditolak(self, api_client, sample_region):
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, align_grid_with_dataset_id=99999999,
        ))
        assert resp.status_code == 400, resp.text
        assert "does not exist" in resp.text


# ---------------------------------------------------------------------------
# Keluarga grid (D37): kisi S1 vs kisi MODIS 500 m tidak boleh disejajarkan
# ---------------------------------------------------------------------------
MODIS_RES = 1.0 / 240.0
MODIS_REF = {
    "crs": "EPSG:4326",
    "width": 192,
    "height": 192,
    "transform": [MODIS_RES, 0.0, 106.4, 0.0, -MODIS_RES, -5.9],
    "origin": "modis",
    "family": "modis",
}
MODIS_SOURCES = {"modis": {"processing": ["PROCESSED"]}, "gpm": {"processing": ["PROCESSED"]}}


class TestGridFamily:

    def test_modis_grid_snaps_to_modis_lattice(self):
        from etl.module9_fusion import _modis_grid

        aoi = (106.8234, -6.4111, 106.9517, -6.2876)
        transform, crs, (h, w) = _modis_grid(aoi)
        assert transform.a == pytest.approx(MODIS_RES)
        for v in (transform.c, transform.f):
            assert abs(v / MODIS_RES - round(v / MODIS_RES)) < 1e-6
        assert transform.c <= aoi[0] and transform.f >= aoi[3]
        assert transform.c + w * MODIS_RES >= aoi[2]
        assert transform.f - h * MODIS_RES <= aoi[1]
        assert str(crs) == "EPSG:4326"

    def test_family_of_legacy_and_new_grids(self):
        from etl.fusion_strategies import grid_family

        assert grid_family(None) is None
        assert grid_family(REF) == "s1"  # grid lama tanpa kunci family
        assert grid_family({"origin": "aoi_constant"}) == "s1"
        assert grid_family({"origin": "modis"}) == "modis"
        assert grid_family(MODIS_REF) == "modis"
        assert aligned_fusion_grid(MODIS_REF, (106.5, -6.5, 106.6, -6.4), 3)["family"] == "modis"
        assert aligned_fusion_grid(REF, (106.8, -6.4, 106.9, -6.3), 3)["family"] == "s1"


@pytest.fixture
def modis_reference(api_client, sample_region, db_client):
    resp = api_client.post("/api/datasets", json=_payload(
        sample_region, name="MODIS grid ref", sources=MODIS_SOURCES,
        fusion_strategy="FULL_COVERAGE",
    ))
    assert resp.status_code == 201, resp.text
    ref_id = resp.json()["dataset_id"]
    with db_client.session() as sess:
        sess.execute(
            text("UPDATE datasets SET status = 'COMPLETED', fusion_grid = CAST(:g AS JSONB) "
                 "WHERE dataset_id = :id"),
            {"g": json.dumps(MODIS_REF), "id": ref_id},
        )
    return ref_id


class TestCreateAlignedFamily:

    def test_modis_dataset_aligns_to_modis_reference(
        self, api_client, sample_region, db_client, modis_reference
    ):
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, sources=MODIS_SOURCES, fusion_strategy="FULL_COVERAGE",
            align_grid_with_dataset_id=modis_reference,
        ))
        assert resp.status_code == 201, resp.text
        new_id = resp.json()["dataset_id"]
        with db_client.session() as sess:
            grid = sess.scalar(
                text("SELECT fusion_grid FROM datasets WHERE dataset_id = :id"), {"id": new_id}
            )
        assert grid["family"] == "modis"
        assert grid["transform"][0] == pytest.approx(MODIS_RES)
        detail = api_client.get(f"/api/datasets/{modis_reference}").json()
        assert detail["fusion_grid_family"] == "modis"

    def test_s1_dataset_cannot_align_to_modis_reference(
        self, api_client, sample_region, modis_reference
    ):
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, align_grid_with_dataset_id=modis_reference,
        ))
        assert resp.status_code == 400, resp.text
        assert "cannot be aligned" in resp.text

    def test_modis_dataset_cannot_align_to_s1_reference(
        self, api_client, sample_region, reference_dataset
    ):
        resp = api_client.post("/api/datasets", json=_payload(
            sample_region, sources=MODIS_SOURCES, fusion_strategy="FULL_COVERAGE",
            align_grid_with_dataset_id=reference_dataset,
        ))
        assert resp.status_code == 400, resp.text
        assert "MODIS 500 m grid" in resp.text
        assert "cannot be aligned" in resp.text
