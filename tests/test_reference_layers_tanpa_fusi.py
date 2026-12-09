"""D39: dataset tanpa fusi (RAW-only, MODIS+GPM saja) juga mendapat masks/.

Dulu ensure_reference_layers hanya dipanggil sesudah fusion, dan butuh
fusion_grid yang hanya dipaku fusion; dataset 7 tidak pernah punya masks/.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

from etl import module5_orchestrator as orch
from etl import module9_fusion as m9


def _jc(configured_s1: bool):
    plan = SimpleNamespace(is_configured=lambda s: configured_s1 and s == "SENTINEL1")
    return SimpleNamespace(db=object(), dataset_id=7, dataset_name="d7",
                           bbox_tuple=(106.0, -7.0, 106.5, -6.5), plan=plan,
                           cancel_event=threading.Event())


def test_tanpa_s1_memaku_grid_modis(monkeypatch):
    calls = []
    monkeypatch.setattr(m9, "_load_pinned_grid", lambda db, i: None)
    monkeypatch.setattr(m9, "_dataset_fusion_grid",
                        lambda db, i, tier, bbox, family: calls.append((tier, family)))
    orch._pin_reference_grid(_jc(False))
    assert calls == [(None, m9.GRID_FAMILY_MODIS)]


def test_grid_sudah_dipaku_tidak_disentuh(monkeypatch):
    calls = []
    monkeypatch.setattr(m9, "_load_pinned_grid", lambda db, i: ("t", "c", (1, 1)))
    monkeypatch.setattr(m9, "_dataset_fusion_grid", lambda *a, **k: calls.append(a))
    orch._pin_reference_grid(_jc(False))
    assert calls == []


def test_s1_tanpa_raster_tidak_dipaku(monkeypatch):
    calls = []
    monkeypatch.setattr(m9, "_load_pinned_grid", lambda db, i: None)
    monkeypatch.setattr(m9, "_dataset_s1_reference_grid", lambda db, i, t: None)
    monkeypatch.setattr(m9, "_dataset_fusion_grid", lambda *a, **k: calls.append(a))
    orch._pin_reference_grid(_jc(True))
    assert calls == []


def test_s1_dengan_raster_memaku_grid_s1(monkeypatch):
    calls = []
    monkeypatch.setattr(m9, "_load_pinned_grid", lambda db, i: None)
    monkeypatch.setattr(m9, "_dataset_s1_reference_grid",
                        lambda db, i, t: ("x",) if t == "INDICES" else None)
    monkeypatch.setattr(m9, "_dataset_fusion_grid",
                        lambda db, i, tier, bbox, family: calls.append((tier, family)))
    orch._pin_reference_grid(_jc(True))
    assert calls == [("INDICES", m9.GRID_FAMILY_S1)]


def test_ensure_reference_layers_pin_grid_dipanggil_dan_tidak_melempar(monkeypatch):
    seen = []
    monkeypatch.setattr(orch, "_pin_reference_grid", lambda jc: seen.append("pin"))
    import etl.reference_layers as rl
    monkeypatch.setattr(rl, "ensure_reference_layers",
                        lambda *a, **k: seen.append("ensure") or {"land_distance": "written"})
    orch._ensure_reference_layers(_jc(False), pin_grid=True)
    assert seen == ["pin", "ensure"]

    def boom(jc):
        raise RuntimeError("tabel kosong")
    monkeypatch.setattr(orch, "_pin_reference_grid", boom)
    orch._ensure_reference_layers(_jc(False), pin_grid=True)  # ditelan
