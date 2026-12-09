"""ZIP unduhan dibangun di data/_tmp_downloads/, bukan di temp sistem.

Regresi: GET /api/datasets/{id}/download membangun ZIP lewat
tempfile.NamedTemporaryFile di temp sistem (drive C: yang nyaris penuh), dan
berkasnya tertinggal bila pembuatan ZIP gagal — dua sisa 2,6 GB dan 1,6 GB
ditemukan. Sekarang ZIP dibangun di samping data/datasets/, dihapus saat gagal,
dihapus setelah respons terkirim, dan sisa lama dibersihkan saat startup.
"""
from __future__ import annotations

import zipfile

import pytest

from etl import folder_manager as fm


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    root = tmp_path / "datasets"
    monkeypatch.setattr(fm, "DATA_ROOT", root)
    return root


def _dataset_root(db_client, dataset_id):
    from etl.database_client import Dataset

    with db_client.session() as sess:
        name = sess.get(Dataset, dataset_id).name
    root = fm.get_dataset_root(dataset_id, name)
    (root / "2024-01-01").mkdir(parents=True)
    (root / "2024-01-01" / "a.txt").write_text("isi")
    return root


def test_zip_dibangun_di_tmp_downloads_dan_dihapus_setelah_terkirim(
    api_client, db_client, sample_dataset, data_root, monkeypatch,
):
    seen = []
    real_zip = zipfile.ZipFile

    def spy(path, *a, **kw):
        seen.append(str(path))
        return real_zip(path, *a, **kw)

    monkeypatch.setattr("api.routes.datasets.zipfile.ZipFile", spy)
    _dataset_root(db_client, sample_dataset)

    resp = api_client.get(f"/api/datasets/{sample_dataset}/download")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"

    tmp_dir = data_root.parent / fm.TMP_DOWNLOADS_DIRNAME
    assert len(seen) == 1
    assert seen[0].startswith(str(tmp_dir))
    # BackgroundTask sudah berjalan setelah TestClient mengembalikan respons.
    assert list(tmp_dir.glob("*.zip")) == []


def test_zip_gagal_tidak_meninggalkan_berkas(
    api_client, db_client, sample_dataset, data_root, monkeypatch,
):
    class Boom(zipfile.ZipFile):
        def write(self, *a, **kw):
            raise OSError("disk penuh (simulasi)")

    monkeypatch.setattr("api.routes.datasets.zipfile.ZipFile", Boom)
    _dataset_root(db_client, sample_dataset)

    from fastapi.testclient import TestClient
    from api.main import app

    client = TestClient(app, headers=dict(api_client.headers),
                        raise_server_exceptions=False)
    resp = client.get(f"/api/datasets/{sample_dataset}/download")
    assert resp.status_code == 500
    tmp_dir = data_root.parent / fm.TMP_DOWNLOADS_DIRNAME
    assert list(tmp_dir.glob("*")) == []


def test_cleanup_tmp_downloads_hanya_menghapus_zip_unduhan(data_root):
    d = fm.get_tmp_downloads_dir()
    (d / f"{fm.TMP_DOWNLOAD_PREFIX}sisa1.zip").write_bytes(b"x")
    (d / f"{fm.TMP_DOWNLOAD_PREFIX}sisa2.zip").write_bytes(b"x")
    (d / "lain.txt").write_text("biarkan")
    assert fm.cleanup_tmp_downloads() == 2
    assert [p.name for p in d.iterdir()] == ["lain.txt"]


def test_cleanup_tanpa_folder_tidak_error(data_root):
    assert fm.cleanup_tmp_downloads() == 0


def test_zip_tidak_memuat_cache_granule_dan_folder_kerja(
    api_client, db_client, sample_dataset, data_root,
):
    """D39: _granule_cache, _work, _tmp* dan .part tidak ikut ZIP mana pun."""
    import io

    root = _dataset_root(db_client, sample_dataset)
    for rel in ("_granule_cache/modis/g.hdf", "_work/x.tif", "_tmp_abc/y.tif",
                "2024-01-01/z.tif.part"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"cache")
    (root / "masks").mkdir()
    (root / "masks" / "land_distance.tif").write_bytes(b"m")

    resp = api_client.get(f"/api/datasets/{sample_dataset}/download")
    assert resp.status_code == 200
    names = sorted(zipfile.ZipFile(io.BytesIO(resp.content)).namelist())
    assert names == ["2024-01-01/a.txt", "masks/land_distance.tif"]


def test_is_internal_path():
    from pathlib import Path

    assert fm.is_internal_path(Path("_granule_cache/gpm/a.nc4"))
    assert fm.is_internal_path(Path("modis/_tmp1/a.tif"))
    assert fm.is_internal_path(Path("a.tif.part"))
    assert not fm.is_internal_path(Path("masks/land_distance.tif"))
    assert not fm.is_internal_path(Path("_tmp_name_file.tif"))
