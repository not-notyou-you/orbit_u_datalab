-- database/migrations/002_add_timescaledb.sql
-- Migration 002: Convert time-series tables to TimescaleDB hypertables.
-- Run AFTER 001_initial_schema.sql.
--
-- TimescaleDB opsional (DOCS/README.md): bila ekstensinya tidak tersedia di
-- server, migrasi ini hanya mencatat dirinya dan tabel tetap tabel PostgreSQL
-- biasa -- sama seperti blok hypertable kondisional di schema.sql. Sebelumnya
-- CREATE EXTENSION di sini wajib, sehingga instalasi PostgreSQL biasa gagal.
--
-- Author : Julius Marselinus (BRONTO) - NIM 00000111989

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb') THEN
        RAISE NOTICE 'TimescaleDB not available - skipping hypertables';
        RETURN;
    END IF;

    CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

    PERFORM create_hypertable(
        'satellite_scenes', 'acquisition_datetime',
        chunk_time_interval => INTERVAL '1 month',
        if_not_exists => TRUE
    );

    PERFORM create_hypertable(
        'api_access_logs', 'request_timestamp',
        chunk_time_interval => INTERVAL '7 days',
        if_not_exists => TRUE
    );

    PERFORM create_hypertable(
        'alert_events', 'triggered_at',
        chunk_time_interval => INTERVAL '1 month',
        if_not_exists => TRUE
    );
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('002', 'TimescaleDB hypertables: satellite_scenes, api_access_logs, alert_events')
ON CONFLICT (version) DO NOTHING;
