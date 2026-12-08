# api/routes/public.py
"""GET /api/public/stats — angka agregat untuk strip statistik landing page.

Landing page dibuka pengunjung anonim. Dulu web/landing.js membaca
/api/datasets, /api/scenes dan /api/live/areas langsung, yang ikut membuka
nama dataset, lokasi, dan konfigurasi ke siapa pun. Sejak API dilindungi
(api/auth.py) ketiganya butuh login, jadi landing page mendapat endpoint
publik sendiri yang hanya berisi hitungan -- tanpa nama, koordinat, atau id.

Hasilnya di-cache singkat supaya lalu lintas anonim tidak menjadi beban DB.
"""

from __future__ import annotations

import logging
import threading
import time

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from api.deps import get_db
from etl.database_client import DatabaseClient, SatelliteScene

logger = logging.getLogger(__name__)
router = APIRouter()

CACHE_TTL_S = 60
# Sama dengan yang dulu dijumlah landing page: halaman terbaru 200 dataset.
_VOLUME_SAMPLE = 200

_lock = threading.Lock()
_cache: dict | None = None
_cache_at = 0.0


def _compute(db: DatabaseClient) -> dict:
    from etl.dataset_manager import DatasetManager
    from etl.live_monitor import LiveMonitor

    listing = DatasetManager(db).list_datasets(
        limit=_VOLUME_SAMPLE, offset=0, dataset_kind="STANDARD",
    )
    volume = sum(int(d.get("total_size_bytes") or 0) for d in listing["items"])

    with db.session() as sess:
        scenes = sess.scalar(
            select(func.count()).select_from(SatelliteScene)
            .where(SatelliteScene.is_available.is_(True))
        ) or 0

    try:
        areas = len(LiveMonitor(db).list_areas())
    except Exception:  # Live Monitoring opsional (rasterio/apscheduler)
        logger.exception("[public] gagal menghitung Live Area")
        areas = None

    return {
        "datasets": int(listing["total"]),
        "volume_bytes": volume,
        "scenes": int(scenes),
        "live_areas": areas,
    }


@router.get("/stats", summary="Aggregate counts for the public landing page")
def public_stats(db: DatabaseClient = Depends(get_db)) -> dict:
    global _cache, _cache_at
    now = time.time()
    with _lock:
        if _cache is not None and now - _cache_at < CACHE_TTL_S:
            return _cache
        _cache, _cache_at = _compute(db), now
        return _cache
