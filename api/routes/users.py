"""Manajemen akun untuk admin (halaman web/accounts.html, DOCS/DECISIONS.md D33).

Seluruh /api/users dijaga access_guard sebagai ADMIN (api/auth.py). Akun tidak
dihapus, hanya dinonaktifkan, supaya nama pembuat di Dataset Catalog tetap ada.
Pengaman: admin aktif terakhir tidak bisa diturunkan/dinonaktifkan, dan admin
tidak bisa menurunkan atau menonaktifkan akunnya sendiri.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from api import auth
from api.deps import get_db

router = APIRouter()


class UserCreate(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    display_name: str | None = Field(None, max_length=128)
    password: str = Field(..., min_length=1, max_length=512)
    role: Literal["admin", "user"] = "user"


class UserUpdate(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=128)
    role: Literal["admin", "user"] | None = None
    is_active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(..., min_length=1, max_length=512)


def _iso(dt):
    return dt.isoformat() if dt else None


def _serialize(user, dataset_count: int = 0) -> dict:
    return {
        "user_id": user.user_id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": _iso(user.created_at),
        "last_login_at": _iso(user.last_login_at),
        "dataset_count": int(dataset_count or 0),
    }


def _count_datasets(sess, user_id: int) -> int:
    from etl.database_client import Dataset
    return sess.scalar(select(func.count()).select_from(Dataset)
                       .where(Dataset.created_by == user_id)) or 0


def _get(sess, user_id: int):
    from etl.database_client import User
    user = sess.get(User, user_id)
    if user is None:
        raise HTTPException(404, f"User {user_id} not found")
    return user


@router.get("", summary="List accounts (admin)")
def list_users(db=Depends(get_db)) -> dict:
    from etl.database_client import Dataset, User
    with db.session() as sess:
        counts = dict(sess.execute(
            select(Dataset.created_by, func.count())
            .where(Dataset.created_by.is_not(None))
            .group_by(Dataset.created_by)
        ).all())
        users = sess.scalars(select(User).order_by(User.user_id)).all()
        return {"users": [_serialize(u, counts.get(u.user_id, 0)) for u in users]}


@router.post("", status_code=201, summary="Create an account (admin)")
def create_account(req: UserCreate, db=Depends(get_db)) -> dict:
    try:
        uid = auth.create_user(db, req.username, req.password,
                               display_name=req.display_name, role=req.role)
    except ValueError as exc:
        status = 409 if "already exists" in str(exc) else 422
        raise HTTPException(status, str(exc))
    with db.session() as sess:
        return _serialize(_get(sess, uid))


@router.patch("/{user_id}", summary="Change name, role or active state (admin)")
def update_account(user_id: int, req: UserUpdate, db=Depends(get_db),
                   principal: auth.Principal | None = Depends(auth.current_principal)) -> dict:
    from etl.database_client import User
    with db.session() as sess:
        user = _get(sess, user_id)
        demoting = req.role == "user" and user.role == "admin"
        disabling = req.is_active is False and user.is_active
        if (demoting or disabling) and principal is not None and principal.user_id == user_id:
            raise HTTPException(409, "You cannot demote or disable your own account")
        if (demoting or disabling) and user.role == "admin" and user.is_active:
            admins = sess.scalar(select(func.count()).select_from(User)
                                 .where(User.role == "admin", User.is_active.is_(True)))
            if admins <= 1:
                raise HTTPException(409, "At least one active administrator must remain")
        revoke = False
        if req.display_name is not None:
            user.display_name = req.display_name.strip()[:128]
        if req.role is not None and req.role != user.role:
            user.role = req.role
            revoke = True
        if req.is_active is not None and req.is_active != user.is_active:
            user.is_active = req.is_active
            revoke = revoke or not req.is_active
        if revoke:
            user.token_version += 1
        user.updated_at = func.now()
        sess.flush()
        sess.refresh(user)
        return _serialize(user, _count_datasets(sess, user_id))


@router.post("/{user_id}/password", summary="Set a new password; signs the account out everywhere (admin)")
def reset_password(user_id: int, req: PasswordReset, db=Depends(get_db)) -> dict:
    with db.session() as sess:
        user = _get(sess, user_id)
        try:
            auth.validate_new_credentials(user.username, req.password)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        user.password_hash = auth.hash_password(req.password)
        user.token_version += 1
        user.updated_at = func.now()
    return {"ok": True}
