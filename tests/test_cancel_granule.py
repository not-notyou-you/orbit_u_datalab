# tests/test_cancel_granule.py
"""
Pembatalan job harus terbaca di tengah unduhan granule MODIS/GPM.

Dulu cancel cuma dicek orkestrator per HARI, setelah semua granule hari itu
selesai diunduh -- terukur sampai ~10 menit. Semua tes di sini memakai
requests palsu; tidak ada unduhan nyata.
"""
from __future__ import annotations

import queue
import threading
from types import SimpleNamespace

import pytest

import etl.download_guard as dg


class _FakeResponse:
    """Respons streaming palsu. `on_chunk(i)` dipanggil sebelum chunk ke-i."""

    def __init__(self, chunks: int, on_chunk=None):
        self.status_code = 200
        self.headers = {"Content-Length": str(chunks * 4)}
        self._chunks = chunks
        self._on_chunk = on_chunk
        self.served = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=None):
        for i in range(self._chunks):
            if self._on_chunk:
                self._on_chunk(i)
            self.served += 1
            yield b"abcd"


@pytest.fixture
def cancel_ev():
    ev = threading.Event()
    dg.set_cancel_event(ev)
    yield ev
    dg.set_cancel_event(None)


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("NASA_EARTHDATA_TOKEN", "x")
    monkeypatch.setattr(dg, "reuse_granule", lambda *a, **k: False)


def _module(name):
    if name == "modis":
        import etl.module7_modis_download as m
    else:
        import etl.module8_gpm_download as m
    return m


@pytest.mark.parametrize("source", ["modis", "gpm"])
def test_cancel_di_tengah_chunk_menghentikan_unduhan(source, cancel_ev, monkeypatch, tmp_path):
    import requests

    m = _module(source)
    resp = _FakeResponse(1000, on_chunk=lambda i: cancel_ev.set() if i == 3 else None)
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return resp

    monkeypatch.setattr(requests, "get", fake_get)
    out = tmp_path / "granule.hdf"
    with pytest.raises(dg.DownloadCancelled):
        m._download_with_retry("http://x/granule", out, item_label="tile")
    # Berhenti setelah beberapa chunk, tidak menghabiskan 1000 chunk, dan
    # tidak mencoba ulang (cancel bukan kegagalan jaringan).
    assert resp.served <= 5
    assert len(calls) == 1
    assert not out.exists()
    assert list(tmp_path.glob("*.part")) == []


@pytest.mark.parametrize("source", ["modis", "gpm"])
def test_cancel_sebelum_attempt_tidak_membuka_koneksi(source, cancel_ev, monkeypatch, tmp_path):
    import requests

    m = _module(source)
    cancel_ev.set()
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("tidak boleh request"))
    with pytest.raises(dg.DownloadCancelled):
        m._download_with_retry("http://x/g", tmp_path / "g.nc4", item_label="g")


@pytest.mark.parametrize("source", ["modis", "gpm"])
def test_tanpa_cancel_unduhan_tetap_jalan(source, monkeypatch, tmp_path):
    import requests

    m = _module(source)
    dg.set_cancel_event(None)
    monkeypatch.setattr(requests, "get", lambda *a, **k: _FakeResponse(3))
    out = tmp_path / "ok.hdf"
    m._download_with_retry("http://x/ok", out, item_label="ok")
    assert out.read_bytes() == b"abcd" * 3


def test_jeda_retry_memakai_event_thread(cancel_ev):
    """backoff_wait tanpa cancel_event eksplisit tetap bangun saat dibatalkan."""
    cancel_ev.set()
    with pytest.raises(dg.DownloadCancelled):
        dg.backoff_wait(dg.LAADS, 1, "uji", retry_after="300")


def test_cancel_tidak_tertelan_except_exception():
    """Lapisan per-tile/per-band module7 menelan `Exception`; pembatalan tidak
    boleh ikut tertelan."""
    assert not issubclass(dg.DownloadCancelled, Exception)
    with pytest.raises(dg.DownloadCancelled):
        try:
            raise dg.DownloadCancelled("x")
        except Exception:  # noqa: BLE001 - justru ini yang diuji
            pytest.fail("tertelan")


def _jc(**kw):
    base = dict(
        job_id=1, dataset_id=1, dataset_name="t", region_id=1, bbox_tuple=(0, 0, 1, 1),
        db=None, plan=None, low_priority=False, log_path=None,
        pause_event=threading.Event(), cancel_event=threading.Event(),
        dsmgr=SimpleNamespace(increment_job_counters=lambda *a, **k: None),
        plog=SimpleNamespace(completed_aux_dates=lambda *a, **k: set(),
                             log_event=lambda *a, **k: None),
        meta=SimpleNamespace(fail_open_jobs=lambda *a, **k: None),
    )
    base["pause_event"].set()
    base.update(kw)
    return SimpleNamespace(**base)


def test_ingest_aux_berhenti_di_hari_yang_dibatalkan(monkeypatch):
    from datetime import date, timedelta

    import etl.module5_orchestrator as m5

    jc = _jc()
    seen = []

    def fake_ensure(db, did, name, rid, bbox, day, **kw):
        seen.append(day)
        jc.cancel_event.set()
        raise dg.DownloadCancelled("granule")

    monkeypatch.setattr(m5, "ensure_aux_inputs_for_date", fake_ensure)
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(5)]
    ok, failed = m5._ingest_aux_days(jc, days)
    assert seen == days[:1]
    assert (ok, failed) == (0, 0)


def test_pipeline_worker_dibatalkan_menguras_antrean(monkeypatch):
    """Cancel di tengah aux satu scene: worker tidak mati diam-diam, antrean
    unduhan dikuras sampai sentinel (supaya _download_worker tidak tertahan di
    put), dan cleanup tetap menerima sentinel-nya."""
    import etl.module5_orchestrator as m5

    jc = _jc()

    def fake_process(jc_, meta, dl):
        jc_.cancel_event.set()
        raise dg.DownloadCancelled("aux")

    monkeypatch.setattr(m5, "_process_scene", fake_process)
    dq: queue.Queue = queue.Queue(maxsize=3)
    cq: queue.Queue = queue.Queue()
    t = threading.Thread(target=m5._pipeline_worker, args=(jc, dq, cq), daemon=True)
    t.start()
    for i in range(4):  # lebih dari maxsize: put akan macet kalau tidak dikuras
        dq.put(({"product_identifier": f"P{i}"}, None), timeout=5)
    dq.put(None, timeout=5)
    t.join(timeout=5)
    assert not t.is_alive()
    assert cq.get(timeout=1) is None
    assert dg.current_cancel_event() is None  # thread-local tidak bocor ke thread tes
