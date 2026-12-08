"""
tests/test_auth.py
Akun per pengguna + otorisasi (api/auth.py, DOCS/DECISIONS.md D33), endpoint
publik landing page, dan jaminan bahwa handler route tidak memblokir event loop.

Bagian atas tidak butuh database (get_db di-override). Kelas yang memakai
fixture `db_client` menguji alur login dan kepemilikan dataset pada database
uji sungguhan.
"""

from __future__ import annotations

import inspect
import os
import threading
import time
import uuid
from datetime import date

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import delete

from api import auth
from api.deps import get_db
from api.main import app
from api.routes import public
from etl.keyed_lock import KeyedLocks

KEY = os.environ["API_KEY"]
CSRF = {auth.CSRF_HEADER: auth.CSRF_VALUE}
CLEANUP_BODY = {"tier": "partial", "dry_run": True}
PASSWORD = "correct-horse-battery"


@pytest.fixture
def client():
    """Tanpa database: hanya untuk jalur yang tidak membaca tabel users."""
    auth.reset_rate_limit()
    app.dependency_overrides[get_db] = lambda: object()
    c = TestClient(app)  # tanpa `with`: lifespan tidak dijalankan
    yield c
    app.dependency_overrides.clear()
    auth.reset_rate_limit()


# ---------------------------------------------------------------------------
# Matriks akses per (method, path)
# ---------------------------------------------------------------------------

class TestRequiredLevel:
    @pytest.mark.parametrize("method,path,level", [
        # Melihat: publik
        ("GET", "/api/datasets", auth.PUBLIC),
        ("GET", "/api/datasets/7", auth.PUBLIC),
        ("GET", "/api/datasets/7/preview", auth.PUBLIC),
        ("GET", "/api/datasets/7/report", auth.PUBLIC),
        ("GET", "/api/live/areas", auth.PUBLIC),
        ("GET", "/api/regions", auth.PUBLIC),
        ("GET", "/api/products/3/download", auth.PUBLIC),
        ("GET", "/", auth.PUBLIC),
        ("GET", "/app.html", auth.PUBLIC),
        # Unduh ZIP dataset & alat Create: wajib login
        ("GET", "/api/datasets/7/download", auth.USER),
        ("GET", "/api/datasets/last-config", auth.USER),
        ("GET", "/api/regions/geocode", auth.USER),
        ("POST", "/api/datasets", auth.USER),
        ("DELETE", "/api/datasets/7", auth.USER),
        ("POST", "/api/regions", auth.USER),
        ("POST", "/api/merge/run", auth.USER),
        # Admin
        ("POST", "/api/live/areas", auth.ADMIN),
        ("PATCH", "/api/live/areas/2", auth.ADMIN),
        ("DELETE", "/api/live/areas/2", auth.ADMIN),
        ("POST", "/api/live/toggle", auth.ADMIN),
        ("POST", "/api/storage/cleanup", auth.ADMIN),
        ("GET", "/api/storage/summary", auth.ADMIN),
        ("DELETE", "/api/merge/result/20250101", auth.ADMIN),
        # Login/logout sendiri publik
        ("POST", "/api/auth/login", auth.PUBLIC),
        ("POST", "/api/auth/logout", auth.PUBLIC),
        # Dokumentasi API
        ("GET", "/docs", auth.USER),
        ("GET", "/openapi.json", auth.USER),
    ])
    def test_matrix(self, method, path, level):
        assert auth.required_level(method, path) == level


# ---------------------------------------------------------------------------
# Tanpa login
# ---------------------------------------------------------------------------

class TestAnonymous:
    @pytest.mark.parametrize("path", ["/", "/app", "/api", "/api/auth/status"])
    def test_open_without_credentials(self, client, path):
        assert client.get(path).status_code == 200

    def test_status_reports_not_signed_in(self, client):
        assert client.get("/api/auth/status").json() == {"authenticated": False, "user": None}

    @pytest.mark.parametrize("method,path", [
        ("GET", "/api/datasets/1/download"),
        ("GET", "/api/datasets/last-config"),
        ("GET", "/api/storage/summary"),
        ("GET", "/docs"),
        ("GET", "/openapi.json"),
        ("POST", "/api/datasets"),
        ("DELETE", "/api/datasets/1"),
        ("POST", "/api/live/areas"),
        ("POST", "/api/storage/cleanup"),
    ])
    def test_rejected(self, client, method, path):
        r = client.request(method, path, json={})
        assert r.status_code == 401
        assert r.json()["detail"] == "Authentication required"

    def test_rejection_still_carries_security_headers(self, client):
        assert client.get("/api/datasets/1/download").headers["X-Content-Type-Options"] == "nosniff"

    def test_stale_cookie_does_not_break_public_pages(self, client):
        client.cookies.set(auth.COOKIE_NAME, "1.0.1.deadbeef")
        assert client.get("/api/auth/status").json()["authenticated"] is False

    def test_public_stats_needs_no_login_and_is_cached(self, client, monkeypatch):
        calls = []

        def fake_compute(db):
            calls.append(1)
            return {"datasets": 3, "volume_bytes": 10, "scenes": 7, "live_areas": 1}

        monkeypatch.setattr(public, "_compute", fake_compute)
        monkeypatch.setattr(public, "_cache", None)
        r1 = client.get("/api/public/stats")
        r2 = client.get("/api/public/stats")
        assert r1.status_code == 200
        assert r2.json() == r1.json()
        assert len(calls) == 1, "second request must be served from cache"


# ---------------------------------------------------------------------------
# API key layanan (klien non-browser)
# ---------------------------------------------------------------------------

class TestServiceKey:
    def test_x_api_key_is_admin(self, client):
        assert client.get("/api/storage/summary", headers={"X-API-Key": KEY}).status_code == 200

    def test_bearer_header(self, client):
        r = client.get("/api/storage/summary", headers={"Authorization": f"Bearer {KEY}"})
        assert r.status_code == 200

    def test_wrong_key(self, client):
        assert client.get("/api/storage/summary", headers={"X-API-Key": KEY + "x"}).status_code == 401

    def test_header_auth_needs_no_csrf_header(self, client):
        r = client.post("/api/storage/cleanup", json=CLEANUP_BODY, headers={"X-API-Key": KEY})
        assert r.status_code == 200
        assert r.json()["dry_run"] is True

    def test_docs_with_key(self, client):
        assert client.get("/openapi.json", headers={"X-API-Key": KEY}).status_code == 200


# ---------------------------------------------------------------------------
# Password dan token (unit)
# ---------------------------------------------------------------------------

class TestPasswordHash:
    def test_roundtrip(self):
        stored = auth.hash_password(PASSWORD)
        assert stored.startswith("scrypt$")
        assert auth.verify_password(PASSWORD, stored)
        assert not auth.verify_password(PASSWORD + "x", stored)

    def test_salted(self):
        assert auth.hash_password(PASSWORD) != auth.hash_password(PASSWORD)

    @pytest.mark.parametrize("stored", [None, "", "plain", "bcrypt$1$2$3$aa$bb", "scrypt$x$8$1$aa$bb"])
    def test_garbage_hash(self, stored):
        assert not auth.verify_password(PASSWORD, stored)

    @pytest.mark.parametrize("username,password", [
        ("A", PASSWORD), ("Budi", PASSWORD), ("-budi", PASSWORD), ("budi santoso", PASSWORD),
        ("budi", "short"),
    ])
    def test_rejects_bad_credentials(self, username, password):
        with pytest.raises(ValueError):
            auth.validate_new_credentials(username, password)


class TestSessionToken:
    def test_valid_token(self):
        token, _ = auth.make_session_token(5, 2)
        assert auth.parse_session_token(token) == (5, 2)

    def test_expired_token(self):
        token, expires = auth.make_session_token(5, 0, now=time.time() - 40 * 24 * 3600)
        assert expires < time.time()
        assert auth.parse_session_token(token) is None

    def test_tampered_user_id_is_rejected(self):
        token, _ = auth.make_session_token(5, 0)
        forged = "1" + token[1:]
        assert auth.parse_session_token(forged) is None

    def test_rotating_secret_invalidates_sessions(self, monkeypatch):
        token, _ = auth.make_session_token(5, 0)
        monkeypatch.setenv("SESSION_SECRET", "a-brand-new-secret-value")
        assert auth.parse_session_token(token) is None

    @pytest.mark.parametrize("token", [None, "", "abc", "1.2.3", "1.2.x.sig", "a.b.c.d"])
    def test_garbage(self, token):
        assert auth.parse_session_token(token) is None


class TestCanManage:
    owner = auth.Principal(5, "budi", "Budi", "user", "cookie")
    other = auth.Principal(6, "sari", "Sari", "user", "cookie")
    admin = auth.Principal(1, "root", "Root", "admin", "cookie")

    def test_owner(self):
        assert auth.can_manage_dataset(self.owner, 5)

    def test_other_user(self):
        assert not auth.can_manage_dataset(self.other, 5)

    def test_admin_any(self):
        assert auth.can_manage_dataset(self.admin, 5)
        assert auth.can_manage_dataset(self.admin, None)

    def test_unowned_legacy_dataset_admin_only(self):
        assert not auth.can_manage_dataset(self.owner, None)

    def test_live_area_admin_only(self):
        assert not auth.can_manage_dataset(self.owner, 5, "LIVE_AREA")

    def test_anonymous(self):
        assert not auth.can_manage_dataset(None, 5)


# ---------------------------------------------------------------------------
# Login dan kepemilikan pada database uji
# ---------------------------------------------------------------------------

@pytest.fixture
def db_api(db_client):
    """TestClient dengan database uji, TANPA API key: tiap test login sendiri."""
    auth.reset_rate_limit()
    app.dependency_overrides[get_db] = lambda: db_client
    c = TestClient(app)
    yield c
    app.dependency_overrides.clear()
    auth.reset_rate_limit()


@pytest.fixture
def make_user(db_client):
    from etl.database_client import Dataset, User
    created: list[int] = []

    def _make(role: str = "user", name: str | None = None) -> tuple[str, int]:
        username = f"t{uuid.uuid4().hex[:10]}"
        uid = auth.create_user(db_client, username, PASSWORD, display_name=name or username, role=role)
        created.append(uid)
        return username, uid

    yield _make
    with db_client.session() as sess:
        sess.execute(delete(Dataset).where(Dataset.created_by.in_(created)))
        sess.execute(delete(User).where(User.user_id.in_(created)))


def _login(c, username, password=PASSWORD):
    return c.post("/api/auth/login", json={"username": username, "password": password})


def _dataset(db_client, created_by) -> int:
    from etl.database_client import Dataset
    with db_client.session() as sess:
        ds = Dataset(
            name=f"AUTH_TEST_{uuid.uuid4().hex[:6]}",
            bbox="SRID=4326;POLYGON((106 -7, 107 -7, 107 -6, 106 -6, 106 -7))",
            bbox_wkt="POLYGON((106 -7, 107 -7, 107 -6, 106 -6, 106 -7))",
            date_start=date(2024, 1, 1), date_end=date(2024, 1, 31),
            required_tiers=["RAW"], dataset_kind="STANDARD", status="DRAFT",
            created_by=created_by,
        )
        sess.add(ds)
        sess.flush()
        return ds.dataset_id


class TestLogin:
    def test_wrong_password_is_401_and_sets_no_cookie(self, db_api, make_user):
        username, _ = make_user()
        r = _login(db_api, username, "salah-sekali")
        assert r.status_code == 401
        assert auth.COOKIE_NAME not in r.cookies

    def test_unknown_user_same_error(self, db_api):
        r = _login(db_api, "tidakada")
        assert r.status_code == 401
        assert r.json()["detail"] == "Invalid username or password"

    def test_login_sets_hardened_cookie_and_returns_user(self, db_api, make_user):
        username, uid = make_user(name="Budi Santoso")
        r = _login(db_api, username.upper())  # username tidak peka huruf besar
        assert r.status_code == 200
        assert r.json()["user"] == {"user_id": uid, "username": username,
                                    "display_name": "Budi Santoso", "role": "user"}
        set_cookie = r.headers["set-cookie"].lower()
        assert "httponly" in set_cookie and "samesite=strict" in set_cookie

    def test_status_after_login(self, db_api, make_user):
        username, uid = make_user()
        _login(db_api, username)
        st = db_api.get("/api/auth/status").json()
        assert st["authenticated"] is True and st["user"]["user_id"] == uid

    def test_cookie_post_without_csrf_header_is_403(self, db_api, make_user):
        username, _ = make_user()
        _login(db_api, username)
        r = db_api.post("/api/regions", json={})
        assert r.status_code == 403
        assert auth.CSRF_HEADER in r.json()["detail"]

    def test_logout_ends_session(self, db_api, make_user):
        username, _ = make_user()
        _login(db_api, username)
        assert db_api.post("/api/auth/logout").status_code == 200
        assert db_api.get("/api/datasets/last-config").status_code == 401

    def test_disabled_user_cannot_login_and_loses_session(self, db_api, make_user, db_client):
        from etl.database_client import User
        username, uid = make_user()
        _login(db_api, username)
        with db_client.session() as sess:
            u = sess.get(User, uid)
            u.is_active = False
            u.token_version += 1
        assert db_api.get("/api/auth/status").json()["authenticated"] is False
        assert _login(db_api, username).status_code == 401

    def test_repeated_failures_are_rate_limited(self, db_api, make_user):
        username, _ = make_user()
        for _ in range(auth.LOGIN_MAX_FAILURES):
            assert _login(db_api, username, "salah").status_code == 401
        r = _login(db_api, username)  # password benar pun ditahan selama jendela berlaku
        assert r.status_code == 429
        assert int(r.headers["Retry-After"]) > 0

    def test_duplicate_username_rejected(self, db_client, make_user):
        username, _ = make_user()
        with pytest.raises(ValueError):
            auth.create_user(db_client, username, PASSWORD)


class TestRoles:
    def test_user_cannot_configure_live(self, db_api, make_user):
        username, _ = make_user()
        _login(db_api, username)
        r = db_api.post("/api/live/areas", json={}, headers=CSRF)
        assert r.status_code == 403

    def test_user_cannot_cleanup_storage(self, db_api, make_user):
        username, _ = make_user()
        _login(db_api, username)
        assert db_api.post("/api/storage/cleanup", json=CLEANUP_BODY, headers=CSRF).status_code == 403

    def test_admin_can_cleanup_storage(self, db_api, make_user):
        username, _ = make_user(role="admin")
        _login(db_api, username)
        assert db_api.post("/api/storage/cleanup", json=CLEANUP_BODY, headers=CSRF).status_code == 200

    def test_user_cannot_overwrite_merge(self, db_api, make_user):
        username, _ = make_user()
        _login(db_api, username)
        r = db_api.post("/api/merge/run", headers=CSRF,
                        json={"date": "20250101", "dataset_ids": [1, 2], "overwrite": True})
        assert r.status_code == 403


class TestDatasetOwnership:
    def test_catalog_shows_creator_name(self, db_api, db_client, make_user):
        _, uid = make_user(name="Sari Dewi")
        ds_id = _dataset(db_client, uid)
        item = db_api.get(f"/api/datasets/{ds_id}").json()  # publik
        assert item["created_by_id"] == uid
        assert item["created_by_name"] == "Sari Dewi"
        assert "username" not in item

    def test_other_user_cannot_delete(self, db_api, db_client, make_user):
        _, owner = make_user()
        other, _ = make_user()
        ds_id = _dataset(db_client, owner)
        _login(db_api, other)
        assert db_api.delete(f"/api/datasets/{ds_id}", headers=CSRF).status_code == 403
        assert db_api.post(f"/api/datasets/{ds_id}/pause", json={}, headers=CSRF).status_code == 403

    def test_owner_passes_ownership_check(self, db_api, db_client, make_user):
        owner, uid = make_user()
        ds_id = _dataset(db_client, uid)
        _login(db_api, owner)
        # DRAFT tidak bisa di-pause (400 dari DatasetManager) -- yang diuji
        # hanyalah bahwa pemiliknya lolos pemeriksaan kepemilikan.
        r = db_api.post(f"/api/datasets/{ds_id}/pause", json={}, headers=CSRF)
        assert r.status_code != 403

    def test_admin_can_manage_any_dataset(self, db_api, db_client, make_user):
        _, owner = make_user()
        admin, _ = make_user(role="admin")
        ds_id = _dataset(db_client, owner)
        _login(db_api, admin)
        r = db_api.post(f"/api/datasets/{ds_id}/pause", json={}, headers=CSRF)
        assert r.status_code != 403

    def test_unowned_dataset_is_admin_only(self, db_api, db_client, make_user):
        user, _ = make_user()
        ds_id = _dataset(db_client, None)
        _login(db_api, user)
        assert db_api.delete(f"/api/datasets/{ds_id}", headers=CSRF).status_code == 403

    def test_missing_dataset_is_404(self, db_api, make_user):
        user, _ = make_user()
        _login(db_api, user)
        assert db_api.delete("/api/datasets/999999", headers=CSRF).status_code == 404

    def test_download_requires_login_then_passes_auth(self, db_api, db_client, make_user):
        user, uid = make_user()
        ds_id = _dataset(db_client, uid)
        assert db_api.get(f"/api/datasets/{ds_id}/download").status_code == 401
        _login(db_api, user)
        # Tanpa berkas di disk route membalas 404/400, bukan 401/403.
        assert db_api.get(f"/api/datasets/{ds_id}/download").status_code not in (401, 403)


# ---------------------------------------------------------------------------
# Handler route tidak memblokir event loop (perbaikan audit #2)
# ---------------------------------------------------------------------------

def test_api_route_handlers_are_not_coroutines():
    """Handler `async def` yang mengerjakan I/O sinkron membekukan SELURUH
    server sampai selesai. Penjaga regresi: tidak ada handler /api yang boleh
    kembali menjadi coroutine."""
    offenders = [
        f"{','.join(sorted(r.methods))} {r.path} -> {r.endpoint.__module__}.{r.endpoint.__name__}"
        for r in app.routes
        if isinstance(r, APIRoute) and r.path.startswith("/api/")
        and inspect.iscoroutinefunction(r.endpoint)
    ]
    assert offenders == []


# ---------------------------------------------------------------------------
# KeyedLocks
# ---------------------------------------------------------------------------

class TestKeyedLocks:
    def test_same_key_is_serialised(self):
        locks = KeyedLocks()
        inside, overlap = [0], [False]
        guard = threading.Lock()

        def work():
            with locks.hold("d31"):
                with guard:
                    inside[0] += 1
                    overlap[0] |= inside[0] > 1
                time.sleep(0.02)
                with guard:
                    inside[0] -= 1

        threads = [threading.Thread(target=work) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert overlap[0] is False

    def test_different_keys_run_in_parallel(self):
        locks = KeyedLocks()
        entered = threading.Event()
        release = threading.Event()

        def hold_a():
            with locks.hold("a"):
                entered.set()
                release.wait(2)

        t = threading.Thread(target=hold_a)
        t.start()
        assert entered.wait(2)
        acquired = threading.Event()

        def hold_b():
            with locks.hold("b"):
                acquired.set()

        t2 = threading.Thread(target=hold_b)
        t2.start()
        assert acquired.wait(1), "key 'b' must not wait for key 'a'"
        release.set()
        t.join()
        t2.join()

    def test_entries_are_released(self):
        locks = KeyedLocks()
        with locks.hold(1):
            assert len(locks) == 1
        assert len(locks) == 0


# ---------------------------------------------------------------------------
# Manajemen akun /api/users (halaman web/accounts.html)
# ---------------------------------------------------------------------------

CSRF = {"X-Requested-With": "DataLab"}


class TestUserAdmin:
    def test_level_rules(self):
        assert auth.required_level("GET", "/api/users") == auth.ADMIN
        assert auth.required_level("PATCH", "/api/users/3") == auth.ADMIN
        assert auth.required_level("POST", "/api/users/3/password") == auth.ADMIN

    def test_email_username_accepted(self):
        auth.validate_new_credentials("admin@datalab.test", "admin123")
        with pytest.raises(ValueError):
            auth.validate_new_credentials("bad name@x", "admin123")

    def test_anonymous_and_user_refused(self, db_api, make_user):
        assert db_api.get("/api/users").status_code == 401
        name, _ = make_user("user")
        _login(db_api, name)
        assert db_api.get("/api/users").status_code == 403

    def test_admin_crud_flow(self, db_api, make_user, db_client):
        from etl.database_client import User
        admin, _ = make_user("admin")
        _login(db_api, admin)
        email = f"t{uuid.uuid4().hex[:8]}@datalab.test"
        r = db_api.post("/api/users", json={"username": email, "password": PASSWORD,
                                            "display_name": "Tester"}, headers=CSRF)
        assert r.status_code == 201, r.text
        uid = r.json()["user_id"]
        try:
            assert db_api.post("/api/users", json={"username": email, "password": PASSWORD},
                               headers=CSRF).status_code == 409
            assert any(u["username"] == email for u in db_api.get("/api/users").json()["users"])

            other = TestClient(app)
            assert _login(other, email).status_code == 200
            r = db_api.patch(f"/api/users/{uid}", json={"role": "admin"}, headers=CSRF)
            assert r.json()["role"] == "admin"
            # Ganti role mencabut sesi lama.
            assert other.get("/api/auth/status").json()["authenticated"] is False

            assert db_api.post(f"/api/users/{uid}/password", json={"password": "short"},
                               headers=CSRF).status_code == 422
            assert db_api.post(f"/api/users/{uid}/password", json={"password": "newpass123"},
                               headers=CSRF).status_code == 200
            assert _login(other, email, "newpass123").status_code == 200

            assert db_api.patch(f"/api/users/{uid}", json={"is_active": False},
                                headers=CSRF).json()["is_active"] is False
            assert _login(other, email, "newpass123").status_code == 401
        finally:
            with db_client.session() as sess:
                sess.execute(delete(User).where(User.user_id == uid))

    def test_cannot_demote_or_disable_self(self, db_api, make_user):
        admin, uid = make_user("admin")
        _login(db_api, admin)
        assert db_api.patch(f"/api/users/{uid}", json={"role": "user"}, headers=CSRF).status_code == 409
        assert db_api.patch(f"/api/users/{uid}", json={"is_active": False}, headers=CSRF).status_code == 409
        assert db_api.patch(f"/api/users/{uid}", json={"display_name": "Renamed"},
                            headers=CSRF).json()["display_name"] == "Renamed"

    def test_missing_user_404(self, db_api, make_user):
        admin, _ = make_user("admin")
        _login(db_api, admin)
        assert db_api.patch("/api/users/999999999", json={"display_name": "x"},
                            headers=CSRF).status_code == 404
