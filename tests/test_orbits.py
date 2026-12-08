# tests/test_orbits.py
"""GET /api/orbits must never fail: live CelesTrak -> stale cache -> bundled file."""

from __future__ import annotations

import pytest

from api.routes import orbits


@pytest.fixture(autouse=True)
def _reset_cache(monkeypatch):
    monkeypatch.setattr(orbits, "_cache", None)
    monkeypatch.setattr(orbits, "_cache_at", 0.0)
    monkeypatch.setattr(orbits, "_last_fail_at", 0.0)


def test_fallback_file_is_valid():
    data = orbits._load_fallback()
    assert data["source"] == "fallback"
    groups = {s["group"] for s in data["satellites"]}
    assert groups == {"s1", "modis", "gpm"}
    for s in data["satellites"]:
        assert s["tle1"].startswith("1 ") and s["tle2"].startswith("2 ")
        assert len(s["tle1"]) == 69 and len(s["tle2"]) == 69


def test_live_fetch_is_cached(monkeypatch):
    calls = []

    def fake_fetch(norad):
        calls.append(norad)
        return "1 live", "2 live"

    monkeypatch.setattr(orbits, "_fetch_one", fake_fetch)
    first = orbits.get_orbits()
    assert first["source"] == "celestrak"
    n = len(calls)
    assert orbits.get_orbits() is first  # served from cache, no new requests
    assert len(calls) == n


def test_network_failure_serves_fallback_then_backs_off(monkeypatch):
    calls = []

    def boom(norad):
        calls.append(norad)
        raise ConnectionError("offline")

    monkeypatch.setattr(orbits, "_fetch_one", boom)
    assert orbits.get_orbits()["source"] == "fallback"
    n = len(calls)
    assert orbits.get_orbits()["source"] == "fallback"
    assert len(calls) == n  # second call inside the back-off window does not retry


def test_failure_after_success_serves_stale_cache(monkeypatch):
    monkeypatch.setattr(orbits, "_fetch_one", lambda n: ("1 live", "2 live"))
    live = orbits.get_orbits()
    monkeypatch.setattr(orbits, "_cache_at", 0.0)  # expire
    monkeypatch.setattr(orbits, "_fetch_one", lambda n: (_ for _ in ()).throw(TimeoutError()))
    assert orbits.get_orbits() is live
