#!/usr/bin/env python
"""Buat akun dummy untuk PENGUJIAN LOKAL (password sengaja lemah).

    python scripts/seed_dummy_users.py

    admin@datalab.test / admin123   (admin)
    user1@datalab.test / user1234   (user)
    user2@datalab.test / user1234   (user)

Aman dijalankan ulang: akun yang sudah ada dilewati, tidak ditimpa.
Menolak berjalan bila DATALAB_ENV=production. Jangan dipakai di server publik;
di sana buat akun lewat scripts/manage_users.py atau halaman Accounts.
Prasyarat: migrasi 027 dan 028 sudah dijalankan.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from api import auth  # noqa: E402
from etl.database_client import DatabaseClient  # noqa: E402

DUMMY = (
    ("admin@datalab.test", "admin123", "Admin Lab", "admin"),
    ("user1@datalab.test", "user1234", "User Satu", "user"),
    ("user2@datalab.test", "user1234", "User Dua", "user"),
)


def main() -> None:
    if os.getenv("DATALAB_ENV", "").lower() == "production":
        sys.exit("Refusing to create weak dummy accounts: DATALAB_ENV=production.")
    db = DatabaseClient.from_env()
    try:
        for username, password, name, role in DUMMY:
            try:
                uid = auth.create_user(db, username, password, display_name=name, role=role)
                print(f"created  #{uid:<4} {username:<22} {password:<10} {role}")
            except ValueError as exc:
                if "already exists" in str(exc):
                    print(f"exists         {username:<22} (skipped)")
                else:
                    raise
    finally:
        db.dispose()


if __name__ == "__main__":
    main()
