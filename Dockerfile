# Dockerfile — Orbit-U DataLab API + web UI
#
# Dua tahap:
#   builder  meng-compile wheel yang tidak punya wheel Linux siap pakai
#            (pyhdf 0.11.7 hanya tersedia sebagai source, butuh header HDF4).
#   runtime  hanya memasang wheel jadi + library runtime HDF4; tanpa compiler.
#
# Jalankan lewat docker-compose.yml (DB + API). Lihat DOCS/ARCHITECTURE.md
# "Docker".

# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS builder

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential libhdf4-dev libjpeg-dev zlib1g-dev \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.txt .
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt

# ---------------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MPLCONFIGDIR=/tmp/matplotlib

# libhdf4-0: dipakai pyhdf (granule MODIS HDF4-EOS). curl: healthcheck.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libhdf4-0 libjpeg62-turbo zlib1g curl \
 && rm -rf /var/lib/apt/lists/*

COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/* && rm -rf /wheels

# Proses berjalan sebagai user biasa, bukan root.
RUN useradd --create-home --uid 1000 datalab
WORKDIR /app
COPY --chown=datalab:datalab api/ api/
COPY --chown=datalab:datalab etl/ etl/
COPY --chown=datalab:datalab config/ config/
COPY --chown=datalab:datalab database/ database/
COPY --chown=datalab:datalab web/ web/

# Folder tulis runtime. data/ dan logs*/ dipasang sebagai volume di compose
# supaya hasil olahan tidak hilang saat container dibuat ulang.
# /app sendiri juga milik datalab: beberapa modul membuat folder kerja relatif
# (mis. recovered_temp/ di etl/module1_download.py).
RUN mkdir -p data logs logs_pipeline checkpoints_pipeline analytics recovered_temp \
 && chown datalab:datalab /app \
 && chown -R datalab:datalab data logs logs_pipeline checkpoints_pipeline analytics recovered_temp
USER datalab

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

# Satu worker, sengaja: LiveScheduler dan antrean job (MAX_ACTIVE_JOBS) hidup
# di dalam proses API, jadi worker kedua = scheduler kedua (DECISIONS.md D6).
# --proxy-headers: IP klien asli dibaca dari X-Forwarded-For hanya bila
# reverse proxy-nya ada di FORWARDED_ALLOW_IPS (default 127.0.0.1).
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
