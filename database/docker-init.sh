#!/bin/sh
# database/docker-init.sh
#
# Dijalankan SEKALI oleh image Postgres saat volume datanya masih kosong
# (/docker-entrypoint-initdb.d). Menyusun skema lengkap dengan urutan yang sama
# seperti "Database Setup" di DOCS/README.md:
#
#   schema.sql -> migrations/*.sql (urut nama) -> indexes.sql -> seed_data.sql
#
# Sebelumnya docker-compose hanya memasang schema.sql, seed_data.sql dan
# indexes.sql, sehingga container baru tidak punya tabel dari migrasi
# (live_areas, fusion grid, dst.) dan API gagal di fitur-fitur itu.
#
# Entrypoint men-*source* skrip ini bila tidak executable (umum bila repo
# di-clone di Windows), jadi sengaja tidak memakai `set -eu` -- opsi itu akan
# ikut berlaku untuk entrypoint-nya. Kegagalan ditangani eksplisit: satu berkas
# gagal = inisialisasi berhenti, bukan database setengah jadi yang tampak sehat.

DATALAB_SQL_DIR=/docker-entrypoint-initdb.d/sql

datalab_run_sql() {
    echo "[init-db] $1"
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -q -f "$1" \
        || { echo "[init-db] GAGAL pada $1" >&2; exit 1; }
}

datalab_run_sql "$DATALAB_SQL_DIR/schema.sql"
for datalab_f in "$DATALAB_SQL_DIR"/migrations/*.sql; do
    datalab_run_sql "$datalab_f"
done
datalab_run_sql "$DATALAB_SQL_DIR/indexes.sql"
datalab_run_sql "$DATALAB_SQL_DIR/seed_data.sql"

echo "[init-db] selesai"
