# api/auth.py
"""Autentikasi dan otorisasi: akun per pengguna + sesi cookie.

Menggantikan access key bersama D29 untuk browser; lihat DOCS/DECISIONS.md D33.

Model akses
-----------
Tiga tingkat, diputuskan per (method, path) oleh :func:`required_level`:

- ``public``  : siapa pun, tanpa login. Semua GET bersifat publik (catalog,
  detail, preview, laporan, Live Monitoring), KECUALI yang terdaftar di
  ``_GET_RULES``.
- ``user``    : wajib login. Unduh ZIP dataset, membuat dataset, menambah
  lokasi, menjalankan merge -- dan secara bawaan semua POST/PUT/PATCH/DELETE.
- ``admin``   : wajib role admin. Seluruh konfigurasi Live Monitoring,
  storage cleanup, dan menghapus hasil merge.

Kepemilikan dataset (hapus/pause/resume/cancel/retry hanya oleh pembuatnya
atau admin) tidak bisa diputuskan dari path saja, jadi ditegakkan di route
lewat :func:`require_dataset_manager`.

Akun
----
Dibuat admin lewat ``scripts/manage_users.py``; tidak ada registrasi publik.
Password di-hash dengan scrypt (stdlib, tanpa dependensi baru).

Sesi
----
Browser login (POST /api/auth/login) dan menerima cookie HttpOnly
``SameSite=Strict``. Cookie dipakai, bukan header, karena unduhan ZIP dimuat
lewat ``<a href>`` yang tidak bisa membawa header.

Token = ``<user_id>.<token_version>.<kedaluwarsa_unix>.<HMAC-SHA256>``,
ditandatangani dengan ``SESSION_SECRET`` (atau, bila kosong, turunan
``API_KEY``; bila keduanya kosong, secret acak per proses yang membuat semua
sesi hilang saat server restart). Tiap permintaan yang butuh login membaca baris
``users`` untuk memastikan akun masih aktif dan ``token_version`` masih sama;
menaikkan ``token_version`` (ganti password / nonaktifkan) mencabut semua sesi
akun itu.

Klien non-browser
-----------------
``API_KEY`` (opsional) tetap diterima lewat header ``X-API-Key`` atau
``Authorization: Bearer <key>`` dan diperlakukan sebagai akun layanan ber-role
admin (tanpa user_id: dataset yang dibuatnya tidak punya pemilik).

CSRF
----
Cookie ``SameSite=Strict``, dan permintaan yang mengubah data yang hanya
diautentikasi cookie wajib membawa header ``X-Requested-With: DataLab``.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from api.deps import get_db

logger = logging.getLogger(__name__)
router = APIRouter()

COOKIE_NAME = "datalab_session"
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "DataLab"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

PUBLIC, USER, ADMIN = "public", "user", "admin"
ROLES = ("admin", "user")

# Di luar /api/ tapi membuka seluruh skema API: wajib login.
DOCS_PATHS = frozenset({"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"})

# GET yang TIDAK publik. Pola dicocokkan dengan re.fullmatch pada path.
_GET_RULES: tuple[tuple[str, str], ...] = (
    (r"/api/datasets/\d+/download", USER),   # unduh ZIP dataset
    (r"/api/datasets/last-config", USER),    # config terakhir milik user ini
    (r"/api/regions/geocode", USER),         # proxy Nominatim, hanya dipakai saat Create
    (r"/api/storage(/.*)?", ADMIN),          # isi disk server; tidak dipakai UI publik
    (r"/api/users(/.*)?", ADMIN),            # manajemen akun (web/accounts.html)
)
# POST/PUT/PATCH/DELETE yang butuh lebih dari sekadar login.
_WRITE_RULES: tuple[tuple[str, str], ...] = (
    (r"/api/auth/(login|logout)", PUBLIC),
    (r"/api/live(/.*)?", ADMIN),             # konfigurasi Live Monitoring
    (r"/api/storage(/.*)?", ADMIN),          # cleanup storage
    (r"/api/merge/result/.*", ADMIN),        # hasil merge dipakai bersama
    (r"/api/users(/.*)?", ADMIN),            # manajemen akun
)

# Batas tebak password: maksimal sekian login gagal per IP dalam jendela waktu.
LOGIN_MAX_FAILURES = 10
LOGIN_WINDOW_S = 15 * 60
MIN_KEY_LENGTH = 16
MIN_PASSWORD_LENGTH = 8
# Username boleh berupa email (mis. admin@datalab.test) atau nama biasa.
USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._+@-]{1,63}")

_DEFAULT_TTL_HOURS = 12.0


# ---------------------------------------------------------------------------
# Konfigurasi (dibaca per permintaan supaya test bisa mengubah env)
# ---------------------------------------------------------------------------

def configured_key() -> str | None:
    key = os.getenv("API_KEY", "").strip()
    return key or None


_ephemeral_secret = secrets.token_bytes(32)


def _secret_source() -> str:
    if os.getenv("SESSION_SECRET", "").strip():
        return "SESSION_SECRET"
    if configured_key():
        return "API_KEY"
    return "ephemeral"


def _signing_secret() -> bytes:
    explicit = os.getenv("SESSION_SECRET", "").strip()
    if explicit:
        return hashlib.sha256(b"datalab-session-v2:" + explicit.encode("utf-8")).digest()
    key = configured_key()
    if key:
        return hashlib.sha256(b"datalab-session-v2:apikey:" + key.encode("utf-8")).digest()
    return _ephemeral_secret


def session_ttl_s() -> int:
    try:
        hours = float(os.getenv("SESSION_TTL_HOURS", _DEFAULT_TTL_HOURS))
    except ValueError:
        hours = _DEFAULT_TTL_HOURS
    return int(min(max(hours, 0.25), 24 * 30) * 3600)


def _cookie_secure(request: Request) -> bool:
    """Cookie hanya lewat HTTPS bila situs memang diakses via HTTPS.

    ``COOKIE_SECURE=true`` memaksanya, untuk deployment di balik proxy TLS yang
    meneruskan ke uvicorn lewat HTTP polos.
    """
    if os.getenv("COOKIE_SECURE", "").lower() in ("1", "true", "yes"):
        return True
    return request.url.scheme == "https"


def log_startup_state() -> None:
    src = _secret_source()
    if src == "ephemeral":
        logger.warning(
            "[AUTH] SESSION_SECRET tidak diisi: sesi login hilang setiap server "
            "restart. Isi SESSION_SECRET di .env (mis. `python -c \"import secrets; "
            "print(secrets.token_urlsafe(32))\"`)."
        )
    key = configured_key()
    if key is not None and len(key) < MIN_KEY_LENGTH:
        logger.warning(
            "[AUTH] API_KEY hanya %d karakter; gunakan minimal %d karakter acak.",
            len(key), MIN_KEY_LENGTH,
        )
    logger.info("[AUTH] akun pengguna aktif (secret sesi: %s, API key layanan: %s)",
                src, "aktif" if key else "tidak ada")


# ---------------------------------------------------------------------------
# Password (scrypt, stdlib)
# ---------------------------------------------------------------------------

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2 ** 14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt,
                            n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    try:
        algo, n, r, p, salt_hex, digest_hex = (stored or "").split("$")
        if algo != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
                                n=int(n), r=int(r), p=int(p), dklen=len(digest_hex) // 2)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


# Dipakai saat username tidak dikenal, supaya waktu respons tidak membocorkan
# apakah sebuah username ada.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def normalize_username(username: str) -> str:
    return (username or "").strip().lower()


def validate_new_credentials(username: str, password: str) -> None:
    if not USERNAME_RE.fullmatch(username):
        raise ValueError("Username must be 2-64 chars: lowercase letters, digits, '.', '_', '-', '+' or '@', "
                         "starting with a letter or digit.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")


# ---------------------------------------------------------------------------
# Token sesi
# ---------------------------------------------------------------------------

def _sign(payload: str) -> str:
    return hmac.new(_signing_secret(), payload.encode("ascii"), hashlib.sha256).hexdigest()


def make_session_token(user_id: int, token_version: int,
                       now: float | None = None) -> tuple[str, int]:
    expires = int((now if now is not None else time.time()) + session_ttl_s())
    payload = f"{int(user_id)}.{int(token_version)}.{expires}"
    return f"{payload}.{_sign(payload)}", expires


def parse_session_token(token: str | None, now: float | None = None) -> tuple[int, int] | None:
    """(user_id, token_version) bila tanda tangan sah dan belum kedaluwarsa."""
    if not token:
        return None
    parts = token.split(".")
    if len(parts) != 4 or not all(p.isdigit() for p in parts[:3]):
        return None
    payload = ".".join(parts[:3])
    if not hmac.compare_digest(parts[3], _sign(payload)):
        return None
    if int(parts[2]) <= (now if now is not None else time.time()):
        return None
    return int(parts[0]), int(parts[1])


def key_matches(candidate: str | None, key: str) -> bool:
    if not candidate:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), key.encode("utf-8"))


# ---------------------------------------------------------------------------
# Principal: siapa yang sedang meminta
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Principal:
    user_id: int | None        # None = akun layanan API key
    username: str
    display_name: str
    role: str
    via: str                   # "cookie" | "key"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def public_dict(self) -> dict:
        return {"user_id": self.user_id, "username": self.username,
                "display_name": self.display_name, "role": self.role}


_SERVICE = Principal(None, "api-key", "API key", "admin", "key")
_UNSET = object()


def _presented_key(request: Request) -> str | None:
    key = request.headers.get("x-api-key")
    if key:
        return key
    auth = request.headers.get("authorization", "")
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip()
    return None


def _load_user(db, user_id: int):
    from etl.database_client import User
    with db.session() as sess:
        user = sess.get(User, user_id)
        if user is not None:
            sess.expunge(user)
        return user


def resolve_principal(request: Request, db) -> Principal | None:
    """Principal untuk permintaan ini, di-cache di request.state.

    Kredensial yang salah/kedaluwarsa = None (anonim), bukan error: GET publik
    tetap dilayani walau browser masih membawa cookie lama.
    """
    cached = getattr(request.state, "principal", _UNSET)
    if cached is not _UNSET:
        return cached
    principal = None
    key = configured_key()
    if key and key_matches(_presented_key(request), key):
        principal = _SERVICE
    else:
        parsed = parse_session_token(request.cookies.get(COOKIE_NAME))
        if parsed is not None:
            user = _load_user(db, parsed[0])
            if user is not None and user.is_active and user.token_version == parsed[1]:
                principal = Principal(user.user_id, user.username, user.display_name,
                                      user.role, "cookie")
    request.state.principal = principal
    return principal


def _db_for(request: Request):
    """get_db yang menghormati app.dependency_overrides (dipakai test)."""
    provider = request.app.dependency_overrides.get(get_db, get_db)
    return provider()


# ---------------------------------------------------------------------------
# Keputusan per permintaan
# ---------------------------------------------------------------------------

def required_level(method: str, path: str) -> str:
    if path in DOCS_PATHS:
        return USER
    if not path.startswith("/api/") and path != "/api":
        return PUBLIC
    if method in UNSAFE_METHODS:
        for pattern, level in _WRITE_RULES:
            if re.fullmatch(pattern, path):
                return level
        return USER
    for pattern, level in _GET_RULES:
        if re.fullmatch(pattern, path):
            return level
    return PUBLIC


def _deny(status: int, detail: str) -> HTTPException:
    headers = {"WWW-Authenticate": 'Bearer realm="datalab"'} if status == 401 else None
    return HTTPException(status, detail, headers=headers)


def check_access(request: Request, db) -> Principal | None:
    """Tegakkan required_level; kembalikan principal (None bila anonim & publik)."""
    level = required_level(request.method, request.url.path)
    if level == PUBLIC:
        return None
    principal = resolve_principal(request, db)
    if principal is None:
        raise _deny(401, "Authentication required")
    if (principal.via == "cookie" and request.method in UNSAFE_METHODS
            and request.headers.get(CSRF_HEADER) != CSRF_VALUE):
        raise _deny(403, f"Missing {CSRF_HEADER} header")
    if level == ADMIN and not principal.is_admin:
        raise _deny(403, "Administrator access required")
    return principal


def access_guard(request: Request) -> None:
    """Dependency global (api/main.py): berjalan sebelum setiap handler /api.

    Sinkron (`def`) supaya pembacaan baris users jalan di threadpool, bukan di
    event loop (D30) -- itu sebabnya ini dependency, bukan middleware.
    """
    if request.method == "OPTIONS":
        return
    # Path publik tidak menyentuh database sama sekali (mis. /api/health
    # tetap menjawab saat DB mati).
    if required_level(request.method, request.url.path) == PUBLIC:
        return
    check_access(request, _db_for(request))


def docs_guard(request: Request) -> Response | None:
    """Untuk middleware: /docs dkk. bukan APIRoute, jadi tidak melewati
    access_guard. Cek tanda tangan saja (tanpa DB, aman di event loop)."""
    if request.url.path not in DOCS_PATHS:
        return None
    key = configured_key()
    if key and key_matches(_presented_key(request), key):
        return None
    if parse_session_token(request.cookies.get(COOKIE_NAME)) is not None:
        return None
    return JSONResponse(status_code=401, content={"detail": "Authentication required"},
                        headers={"WWW-Authenticate": 'Bearer realm="datalab"'})


def current_principal(request: Request, db=Depends(get_db)) -> Principal | None:
    """Dependency route: principal atau None (anonim)."""
    return resolve_principal(request, db)


def require_user(request: Request, db=Depends(get_db)) -> Principal:
    principal = resolve_principal(request, db)
    if principal is None:
        raise _deny(401, "Authentication required")
    return principal


def can_manage_dataset(principal: Principal | None, created_by: int | None,
                       dataset_kind: str | None = "STANDARD") -> bool:
    if principal is None:
        return False
    if principal.is_admin:
        return True
    return (created_by is not None and created_by == principal.user_id
            and dataset_kind != "LIVE_AREA")


def require_dataset_manager(db, principal: Principal | None, dataset_id: int) -> None:
    """403 kecuali principal pembuat dataset ini atau admin. 404 bila tidak ada.

    Dataset tanpa pemilik (sebelum migrasi 027) dan dataset LIVE_AREA hanya
    bisa dikelola admin.
    """
    from etl.database_client import Dataset
    if principal is None:
        raise _deny(401, "Authentication required")
    with db.session() as sess:
        row = sess.execute(
            select(Dataset.created_by, Dataset.dataset_kind)
            .where(Dataset.dataset_id == dataset_id)
        ).first()
    if row is None:
        raise HTTPException(404, f"Dataset {dataset_id} not found")
    if not can_manage_dataset(principal, row[0], row[1]):
        raise _deny(403, "Only the dataset's creator or an administrator can do this")


# ---------------------------------------------------------------------------
# Pembatas percobaan login
# ---------------------------------------------------------------------------

_fail_lock = threading.Lock()
_failures: dict[str, deque[float]] = {}


def _client_id(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _recent_failures(client: str, now: float) -> deque[float]:
    q = _failures.setdefault(client, deque())
    while q and now - q[0] > LOGIN_WINDOW_S:
        q.popleft()
    return q


def _check_rate_limit(client: str) -> None:
    now = time.time()
    with _fail_lock:
        q = _recent_failures(client, now)
        if len(q) >= LOGIN_MAX_FAILURES:
            retry = int(LOGIN_WINDOW_S - (now - q[0])) + 1
            raise HTTPException(
                429, "Too many failed sign-in attempts. Try again later.",
                headers={"Retry-After": str(retry)},
            )


def _record_failure(client: str) -> None:
    now = time.time()
    with _fail_lock:
        _recent_failures(client, now).append(now)
        if len(_failures) > 10_000:
            for c in [c for c, q in _failures.items() if not q or now - q[-1] > LOGIN_WINDOW_S]:
                del _failures[c]


def reset_rate_limit() -> None:
    """Untuk test."""
    with _fail_lock:
        _failures.clear()


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=512)


@router.get("/status", summary="Who is signed in on this browser")
def auth_status(principal: Principal | None = Depends(current_principal)) -> dict:
    return {
        "authenticated": principal is not None,
        "user": principal.public_dict() if principal else None,
    }


@router.post("/login", summary="Sign in with username and password (sets a session cookie)")
def login(req: LoginRequest, request: Request, response: Response, db=Depends(get_db)) -> dict:
    from etl.database_client import User

    client = _client_id(request)
    _check_rate_limit(client)
    username = normalize_username(req.username)
    with db.session() as sess:
        user = sess.scalar(select(User).where(User.username == username))
        ok = verify_password(req.password, user.password_hash if user else _DUMMY_HASH)
        if user is None or not ok or not user.is_active:
            _record_failure(client)
            logger.warning("[AUTH] login gagal dari %s (username=%r)", client, username)
            raise HTTPException(401, "Invalid username or password")
        user.last_login_at = datetime.now(timezone.utc)
        principal = Principal(user.user_id, user.username, user.display_name, user.role, "cookie")
        token, expires = make_session_token(user.user_id, user.token_version)

    response.set_cookie(
        COOKIE_NAME, token,
        max_age=session_ttl_s(), path="/",
        httponly=True, samesite="strict", secure=_cookie_secure(request),
    )
    logger.info("[AUTH] login berhasil: %s dari %s", username, client)
    return {"authenticated": True, "expires_at": expires, "user": principal.public_dict()}


@router.post("/logout", summary="Sign out (clears the session cookie)")
def logout(request: Request, response: Response) -> dict:
    response.delete_cookie(
        COOKIE_NAME, path="/", httponly=True, samesite="strict",
        secure=_cookie_secure(request),
    )
    return {"authenticated": False}


# ---------------------------------------------------------------------------
# Manajemen akun (dipakai scripts/manage_users.py dan test)
# ---------------------------------------------------------------------------

def create_user(db, username: str, password: str, display_name: str | None = None,
                role: str = "user") -> int:
    from etl.database_client import User
    username = normalize_username(username)
    validate_new_credentials(username, password)
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    with db.session() as sess:
        exists = sess.scalar(select(func.count()).select_from(User).where(User.username == username))
        if exists:
            raise ValueError(f"Username {username!r} already exists")
        user = User(username=username, display_name=(display_name or username).strip()[:128],
                    password_hash=hash_password(password), role=role)
        sess.add(user)
        sess.flush()
        return user.user_id
