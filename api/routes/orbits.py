# api/routes/orbits.py
"""GET /api/orbits — current TLEs of the satellites this platform ingests.

Feeds the orbit globe on the landing page (web/landing.js). The browser could
call CelesTrak directly, but going through here (1) caches the answer so every
visitor does not hit CelesTrak, which rate-limits aggressive clients, and
(2) degrades gracefully: a failed fetch serves the previous cache, then the
bundled web/assets/tle-fallback.json, never an error.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from fastapi import APIRouter

logger = logging.getLogger(__name__)
router = APIRouter()

CELESTRAK_URL = "https://celestrak.org/NORAD/elements/gp.php"
CACHE_TTL_S = 6 * 3600          # CelesTrak updates GP data a few times a day.
RETRY_AFTER_FAIL_S = 15 * 60    # do not retry on every request while CelesTrak is down
FALLBACK_FILE = Path(__file__).resolve().parents[2] / "web" / "assets" / "tle-fallback.json"

_lock = threading.Lock()
_cache: dict | None = None
_cache_at: float = 0.0
_last_fail_at: float = 0.0


def _load_fallback() -> dict:
    data = json.loads(FALLBACK_FILE.read_text(encoding="utf-8"))
    return {"source": "fallback", "fetched_at": data.get("fetched_at"), "satellites": data["satellites"]}


def _fetch_one(norad: int) -> tuple[str, str]:
    resp = requests.get(CELESTRAK_URL, params={"CATNR": norad, "FORMAT": "TLE"}, timeout=8)
    resp.raise_for_status()
    lines = [ln.strip() for ln in resp.text.strip().splitlines() if ln.strip()]
    if len(lines) < 3 or not lines[1].startswith("1 ") or not lines[2].startswith("2 "):
        raise ValueError(f"unexpected TLE response for {norad}: {resp.text[:80]!r}")
    return lines[1], lines[2]


def _fetch_live(catalog: list[dict]) -> dict:
    # Parallel: six sequential CelesTrak round-trips took ~7 s on a cold cache.
    with ThreadPoolExecutor(max_workers=len(catalog)) as pool:
        tles = list(pool.map(lambda sat: _fetch_one(sat["norad"]), catalog))
    sats = [{**sat, "tle1": t1, "tle2": t2} for sat, (t1, t2) in zip(catalog, tles)]
    return {
        "source": "celestrak",
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "satellites": sats,
    }


def get_orbits() -> dict:
    global _cache, _cache_at, _last_fail_at
    now = time.time()
    with _lock:
        if _cache and now - _cache_at < CACHE_TTL_S:
            return _cache
        fallback = _load_fallback()
        if now - _last_fail_at < RETRY_AFTER_FAIL_S:
            return _cache or fallback
        # The fallback file doubles as the catalog (which NORAD IDs to show).
        catalog = [{k: s[k] for k in ("norad", "name", "group")} for s in fallback["satellites"]]
        try:
            _cache, _cache_at = _fetch_live(catalog), now
            return _cache
        except Exception as exc:  # network down, CelesTrak 403/5xx, malformed body
            _last_fail_at = now
            logger.warning("[orbits] CelesTrak fetch failed, serving %s: %s",
                           "stale cache" if _cache else "bundled fallback", exc)
            return _cache or fallback


# Plain `def`: FastAPI runs it in the threadpool, so the blocking HTTP calls
# never stall the event loop.
@router.get("", summary="TLEs of ingested satellites (landing-page globe)")
def orbits() -> dict:
    return get_orbits()
