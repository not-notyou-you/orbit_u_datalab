-- 027_users_and_dataset_owner.sql
--
-- Akun per pengguna (DOCS/DECISIONS.md D33, menggantikan access key bersama
-- D29 untuk browser) dan pemilik dataset.
--
-- - users: akun dibuat admin lewat scripts/manage_users.py, tidak ada
--   registrasi publik. role 'admin' boleh menghapus dataset siapa pun dan
--   mengatur Live Monitoring; role 'user' membuat, mengunduh, dan mengelola
--   dataset miliknya sendiri.
-- - token_version: dinaikkan saat password diganti / akun dinonaktifkan,
--   membatalkan semua cookie sesi lama akun itu (token membawa versinya).
-- - datasets.created_by: NULL untuk dataset lama (sebelum migrasi ini) dan
--   dataset LIVE_AREA; dataset tanpa pemilik hanya bisa dikelola admin.
--   ON DELETE SET NULL: menghapus akun tidak menghapus datanya.
--
-- ADITIF dan idempoten: aman dijalankan ulang.

BEGIN;

CREATE TABLE IF NOT EXISTS users (
    user_id        SERIAL       PRIMARY KEY,
    username       VARCHAR(64)  NOT NULL,
    display_name   VARCHAR(128) NOT NULL,
    password_hash  TEXT         NOT NULL,
    role           VARCHAR(10)  NOT NULL DEFAULT 'user',
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    token_version  INTEGER      NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    last_login_at  TIMESTAMPTZ,
    CONSTRAINT chk_users_role CHECK (role IN ('admin', 'user')),
    CONSTRAINT chk_users_username CHECK (username ~ '^[a-z0-9][a-z0-9._+@-]{1,63}$')
);

-- Username selalu disimpan huruf kecil (dinormalkan aplikasi; CHECK di atas
-- menolak huruf besar), jadi indeks unik biasa sudah cukup.
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_username ON users (username);

COMMENT ON TABLE users IS 'Akun login web UI. Dibuat admin via scripts/manage_users.py (D33).';
COMMENT ON COLUMN users.token_version IS 'Bagian dari tanda tangan cookie sesi; dinaikkan untuk mencabut semua sesi akun ini.';

ALTER TABLE datasets
    ADD COLUMN IF NOT EXISTS created_by INTEGER
        REFERENCES users (user_id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_datasets_created_by ON datasets (created_by);

COMMENT ON COLUMN datasets.created_by IS 'Pembuat dataset (users.user_id). NULL = dataset lama / LIVE_AREA; hanya admin yang boleh mengelolanya.';

COMMIT;
