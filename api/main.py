# api/main.py
from __future__ import annotations
from dotenv import load_dotenv
load_dotenv()
import logging
import mimetypes
import os
import time

mimetypes.add_type("image/webp", ".webp")
# Salinan notebook di web/models/ (halaman Models) diunduh, bukan ditampilkan sebagai teks.
mimetypes.add_type("application/x-ipynb+json", ".ipynb")
from contextlib import asynccontextmanager
from typing import AsyncGenerator
from fastapi import Depends, FastAPI, Request, Response, Security
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from etl.database_client import DatabaseClient
# get_db di-re-export supaya `from api.main import get_db` tetap jalan; objeknya
# sama persis dengan api.deps.get_db, jadi dependency_overrides lewat jalur mana
# pun mengenai callable yang sama.
from api.deps import get_db, set_db
from api import auth
from api.routes import datasets, health, lineage, live, merge, orbits, pipeline, products, public, quality, regions, report, scenes, storage, users

logger = logging.getLogger(__name__)
_db_client: DatabaseClient | None = None
_live_scheduler = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    global _db_client, _live_scheduler
    auth.log_startup_state()
    try:
        from etl import folder_manager as fm
        removed = fm.cleanup_tmp_downloads()
        if removed:
            logger.info("[API] %d sisa ZIP unduhan sementara dihapus", removed)
    except Exception:
        logger.exception("[API] gagal membersihkan sisa ZIP unduhan sementara")
    logger.info("[API] startup: initializing DatabaseClient")
    _db_client = DatabaseClient.from_env()
    set_db(_db_client)
    health_info = _db_client.check_health()
    if not health_info.get("connected"):
        logger.error("[API] DB health check FAILED: %s", health_info)
    else:
        logger.info("[API] DB connected. Pool: %s", health_info)
        if os.getenv("AUTO_RESUME_JOBS", "true").lower() in ("1", "true", "yes"):
            try:
                from etl.dataset_manager import DatasetManager
                resumed = DatasetManager(_db_client).recover_interrupted_jobs()
                if resumed:
                    logger.warning("[API] %d job terputus dilanjutkan: %s", len(resumed), resumed)
            except Exception:
                logger.exception("[API] gagal memulihkan job yang terputus")

    try:
        from etl.live_scheduler import LiveScheduler
        _live_scheduler = LiveScheduler(_db_client)
        _live_scheduler.start()
        logger.info("[API] LiveScheduler started")
    except Exception:
        logger.exception(
            "[API] LiveScheduler gagal dimulai (cek instalasi rasterio/apscheduler). "
            "API tetap jalan, tapi live dataset tidak akan auto-check harian."
        )
        _live_scheduler = None

    yield

    logger.info("[API] shutdown: stopping LiveScheduler")
    if _live_scheduler:
        _live_scheduler.shutdown()

    logger.info("[API] shutdown: disposing DatabaseClient")
    set_db(None)
    if _db_client:
        _db_client.dispose()


app = FastAPI(
    title="Sentinel-1 Flood Detection Data Pipeline API",
    description=(
        "REST API for querying Sentinel-1 SAR scenes, data products, "
        "quality metrics, transformation lineage, dataset management, "
        "and live monitoring for flood detection research."
    ),
    version="1.2.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
    dependencies=[
        # Hanya dokumentasi: memunculkan tombol "Authorize" di /docs supaya
        # Swagger bisa mengirim X-API-Key.
        Security(APIKeyHeader(name="X-API-Key", auto_error=False)),
        # Penegakan akses per (method, path): publik / user / admin
        # (api/auth.py, DOCS/DECISIONS.md D33). Dependency, bukan middleware,
        # supaya pembacaan baris users berjalan di threadpool (D30).
        Depends(auth.access_guard),
    ],
)

# Urutan middleware: yang didaftarkan TERAKHIR menjadi lapisan TERLUAR.
# require_auth paling dalam, lalu log_requests, security_headers, dan CORS
# paling luar -- sehingga penolakan 401/403 tetap tercatat di log, tetap
# membawa security header, dan tetap membawa header CORS bila origin diizinkan.
@app.middleware("http")
async def require_auth(request: Request, call_next) -> Response:
    # /docs, /redoc, /openapi.json bukan APIRoute sehingga tidak melewati
    # access_guard; route /api/* ditegakkan oleh access_guard.
    denied = auth.docs_guard(request)
    if denied is not None:
        return denied
    return await call_next(request)


@app.middleware("http")
async def log_requests(request: Request, call_next) -> Response:
    start = time.perf_counter()
    response: Response = await call_next(request)
    elapsed_ms = int((time.perf_counter() - start) * 1000)
    logger.info("%s %s -> %d (%dms)", request.method, request.url.path, response.status_code, elapsed_ms)
    return response


# Baseline security headers for every response (UI and API). No CSP: the app
# page pulls map tiles and fonts from several origins, and a wrong CSP would
# silently break it; these four are safe everywhere.
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


@app.middleware("http")
async def security_headers(request: Request, call_next) -> Response:
    response: Response = await call_next(request)
    for k, v in _SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    # Vendored libraries and images under web/vendor and web/assets change only
    # with a new filename/query, so browsers may keep them for a week.
    if request.url.path.startswith(("/vendor/", "/assets/")):
        response.headers.setdefault("Cache-Control", "public, max-age=604800")
    return response


# CORS: UI dilayani dari origin yang sama dengan API, jadi bawaannya tidak ada
# origin lain yang diizinkan. Dulu `allow_origins=["*"]` + allow_credentials,
# artinya situs mana pun boleh memanggil API ini dari browser pengunjung.
# Isi CORS_ORIGINS (dipisah koma, mis. "https://dashboard.contoh.ac.id") hanya
# bila memang ada front-end lain di origin berbeda.
_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization", "X-API-Key", auth.CSRF_HEADER],
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Ratakan error validasi Pydantic jadi satu kalimat.

    Bentuk bawaan FastAPI (`detail` berisi list of dict) tidak bisa ditampilkan
    langsung di UI; front-end di web/app.js membaca `detail` sebagai teks.
    """
    messages = []
    for err in exc.errors():
        msg = str(err.get("msg", "")).removeprefix("Value error, ").strip()
        loc = [str(p) for p in err.get("loc", []) if p not in ("body", "query", "path")]
        messages.append(f"{'.'.join(loc)}: {msg}" if loc else msg)
    detail = " | ".join(dict.fromkeys(m for m in messages if m)) or "Invalid request"
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled exception on %s: %s", request.url.path, exc, exc_info=True)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "path": str(request.url.path)},
    )


# Info API. Dulu ada di "/", lalu tergeser waktu web UI di-mount di "/" (commit
# 76bdcc3). Sekarang tinggal di "/api" bersama route lainnya, sedangkan "/"
# memang milik UI.
@app.get("/api", include_in_schema=False)
async def api_info() -> dict:
    return {"message": app.title, "docs": app.docs_url, "version": app.version}


app.include_router(auth.router, prefix="/api/auth", tags=["Auth"])
app.include_router(public.router, prefix="/api/public", tags=["Public"])
app.include_router(health.router, prefix="/api", tags=["Health"])
app.include_router(scenes.router, prefix="/api/scenes", tags=["Scenes"])
app.include_router(products.router, prefix="/api/products", tags=["Products"])
app.include_router(quality.router, prefix="/api/quality", tags=["Quality"])
app.include_router(lineage.router, prefix="/api/metadata", tags=["Lineage"])
# /api/preview/* (thumbnail on-the-fly dari COG) sudah dipensiunkan: galeri
# membaca PNG tier PREVIEW lewat /api/datasets/{id}/preview, dan dua jalur
# render dengan stretch/NoData berbeda berarti dua definisi "preview".
app.include_router(storage.router, prefix="/api/storage", tags=["Storage"])
app.include_router(pipeline.router, prefix="/api/pipeline", tags=["Pipeline"])
app.include_router(datasets.router, prefix="/api/datasets", tags=["Datasets"])
app.include_router(report.router, prefix="/api/datasets", tags=["Report"])
app.include_router(live.router, prefix="/api/live", tags=["Live"])
app.include_router(regions.router, prefix="/api/regions", tags=["Regions"])
app.include_router(merge.router, prefix="/api/merge", tags=["Merge"])
app.include_router(orbits.router, prefix="/api/orbits", tags=["Orbits"])
app.include_router(users.router, prefix="/api/users", tags=["Users"])
# "/" milik landing page (web/index.html); aplikasi kerjanya ada di "/app".
@app.get("/app", include_in_schema=False)
async def web_app() -> FileResponse:
    return FileResponse("web/app.html")


app.mount("/", StaticFiles(directory="web", html=True), name="web")