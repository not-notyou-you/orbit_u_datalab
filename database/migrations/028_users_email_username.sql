-- 028_users_email_username.sql
--
-- Username boleh berupa email (mis. admin@datalab.test): CHECK pada
-- users.username kini juga menerima '@' dan '+'. Untuk database yang sudah
-- menjalankan migrasi 027 versi lama. Idempoten: aman dijalankan ulang.

BEGIN;

ALTER TABLE users DROP CONSTRAINT IF EXISTS chk_users_username;
ALTER TABLE users ADD CONSTRAINT chk_users_username
    CHECK (username ~ '^[a-z0-9][a-z0-9._+@-]{1,63}$');

COMMIT;
