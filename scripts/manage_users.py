#!/usr/bin/env python
"""Kelola akun login web UI (DOCS/DECISIONS.md D33).

Tidak ada registrasi publik: akun dibuat admin lewat skrip ini, memakai
kredensial database dari .env (sama dengan API dan ETL).

Pakai:
    python scripts/manage_users.py create budi --name "Budi Santoso"            # role user
    python scripts/manage_users.py create admin --name "Admin Lab" --role admin
    python scripts/manage_users.py list
    python scripts/manage_users.py passwd budi          # ganti password, cabut semua sesi
    python scripts/manage_users.py role budi admin
    python scripts/manage_users.py disable budi         # tolak login + cabut semua sesi
    python scripts/manage_users.py enable budi

Password ditanyakan secara interaktif (tidak tampil di layar dan tidak masuk
riwayat shell). Untuk otomasi, kirim lewat stdin dengan --password-stdin:
    echo "rahasia-panjang" | python scripts/manage_users.py create budi --password-stdin

Prasyarat: migrasi database/migrations/027_users_and_dataset_owner.sql sudah
dijalankan.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from sqlalchemy import select  # noqa: E402

from api import auth  # noqa: E402
from etl.database_client import DatabaseClient, User  # noqa: E402


def _read_password(args, confirm: bool = True) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    pw = getpass.getpass("Password: ")
    if confirm and pw != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return pw


def _get_user(sess, username: str) -> User:
    user = sess.scalar(select(User).where(User.username == auth.normalize_username(username)))
    if user is None:
        sys.exit(f"User {username!r} not found.")
    return user


def cmd_create(db, args) -> None:
    password = _read_password(args)
    try:
        uid = auth.create_user(db, args.username, password, display_name=args.name, role=args.role)
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"Created user #{uid} {auth.normalize_username(args.username)!r} (role={args.role}).")


def cmd_list(db, args) -> None:
    with db.session() as sess:
        users = sess.scalars(select(User).order_by(User.user_id)).all()
        if not users:
            print("No users yet. Create one with: python scripts/manage_users.py create <username> --role admin")
            return
        print(f"{'ID':>4}  {'USERNAME':<20} {'NAME':<28} {'ROLE':<6} {'ACTIVE':<6} LAST LOGIN")
        for u in users:
            last = u.last_login_at.strftime("%Y-%m-%d %H:%M") if u.last_login_at else "-"
            print(f"{u.user_id:>4}  {u.username:<20} {u.display_name[:28]:<28} {u.role:<6} "
                  f"{'yes' if u.is_active else 'no':<6} {last}")


def cmd_passwd(db, args) -> None:
    password = _read_password(args)
    try:
        auth.validate_new_credentials(auth.normalize_username(args.username), password)
    except ValueError as exc:
        sys.exit(str(exc))
    with db.session() as sess:
        user = _get_user(sess, args.username)
        user.password_hash = auth.hash_password(password)
        user.token_version += 1
    print(f"Password changed for {args.username!r}; existing sessions signed out.")


def cmd_role(db, args) -> None:
    with db.session() as sess:
        user = _get_user(sess, args.username)
        user.role = args.role
        user.token_version += 1
    print(f"{args.username!r} is now {args.role}; existing sessions signed out.")


def _set_active(db, username: str, active: bool) -> None:
    with db.session() as sess:
        user = _get_user(sess, username)
        user.is_active = active
        if not active:
            user.token_version += 1
    print(f"{username!r} {'enabled' if active else 'disabled (sessions signed out)'}.")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Manage Orbit-U DataLab user accounts.")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create", help="create an account")
    c.add_argument("username")
    c.add_argument("--name", help="display name shown in the Dataset Catalog (default: username)")
    c.add_argument("--role", choices=auth.ROLES, default="user")
    c.add_argument("--password-stdin", action="store_true")

    sub.add_parser("list", help="list accounts")

    pw = sub.add_parser("passwd", help="set a new password (signs out all sessions)")
    pw.add_argument("username")
    pw.add_argument("--password-stdin", action="store_true")

    r = sub.add_parser("role", help="change role")
    r.add_argument("username")
    r.add_argument("role", choices=auth.ROLES)

    for name in ("disable", "enable"):
        d = sub.add_parser(name, help=f"{name} an account")
        d.add_argument("username")

    args = p.parse_args(argv)
    db = DatabaseClient.from_env()
    try:
        if args.cmd == "create":
            cmd_create(db, args)
        elif args.cmd == "list":
            cmd_list(db, args)
        elif args.cmd == "passwd":
            cmd_passwd(db, args)
        elif args.cmd == "role":
            cmd_role(db, args)
        else:
            _set_active(db, args.username, args.cmd == "enable")
    finally:
        db.dispose()


if __name__ == "__main__":
    main()
