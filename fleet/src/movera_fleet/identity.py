"""Panel kullanicilari, urun lisansi metni ve denetim kaydi (SQLAlchemy; PostgreSQL ya da sqlite).

Adres `movera_fleet.db.database_url()` ile ayni kurallara uyar: DATABASE_URL > MOVERA_FLEET_DATABASE_URL >
filo sqlite dosyasi. Ornek (pgAdmin ile gorulebilir):

    DATABASE_URL=postgresql+psycopg://movera:parola@localhost:5432/movera

Tablolar yoksa acilista olusturulur (alembic 0002 ile ayni sema). Eski `users.yaml` (scripts/add_user.py --yaml)
tablo bossa bir kez ice aktarilir.

Parolalar `auth.hash_password` (PBKDF2-SHA256) ile saklanir; `check()` bilinmeyen ya da pasif kullanicida da ayni
surede calisir.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import yaml
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from movera_fleet.auth import ROLES, Principal, Users, hash_password, verify_password
from movera_fleet.db.models import IDENTITY_TABLES, AuditRow, Base, LicenseRow, UserRow

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD = 10


def identity_url(setting: str = "", db_path: str = "", env: dict[str, str] | None = None) -> str:
    """Ayar > DATABASE_URL > MOVERA_FLEET_DATABASE_URL > filo sqlite dosyasi > bellek."""
    src: Any = os.environ if env is None else env
    url = setting or src.get("DATABASE_URL") or src.get("MOVERA_FLEET_DATABASE_URL")
    if url:
        return url
    if not db_path:
        return "sqlite://"
    return "sqlite:///" + os.path.expanduser(db_path)


class IdentityError(Exception):
    """API'ye dogrudan hata govdesi olarak donen kimlik hatasi."""

    def __init__(self, status: int, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.field = status, code, message, field


def make_identity_engine(url: str) -> Engine:
    if url in ("sqlite://", "sqlite:///:memory:"):
        return create_engine(url, poolclass=StaticPool, connect_args={"check_same_thread": False})
    if url.startswith("sqlite:///"):
        path = url[len("sqlite:///") :]
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False, "timeout": 10})
    return create_engine(url, pool_pre_ping=True)


def _user_dict(u: UserRow) -> dict[str, Any]:
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name or "",
        "email": u.email or "",
        "role": u.role,
        "active": bool(u.active),
        "must_change_password": bool(u.must_change_password),
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
    }


def validate_password(password: Any) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise IdentityError(422, "WEAK_PASSWORD", f"parola en az {MIN_PASSWORD} karakter olmali", "password")
    if len(password) > 256:
        raise IdentityError(422, "INVALID_FIELD", "parola cok uzun", "password")
    return password


def _role(role: Any) -> str:
    if role not in ROLES:
        raise IdentityError(422, "INVALID_FIELD", f"gecersiz rol ({' | '.join(ROLES)})", "role")
    return str(role)


def _text(value: Any, field: str, max_len: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > max_len:
        raise IdentityError(422, "INVALID_FIELD", f"{field} en fazla {max_len} karakter metin olmali", field)
    return value.strip()


class UserStore:
    """Users ile ayni check() arayuzu + yonetim islemleri. Thread-safe (her islem kendi oturumunu acar)."""

    _DUMMY = Users._DUMMY

    def __init__(self, url: str = "sqlite://", clock: Callable[[], float] = time.time, iterations: int | None = None):
        self.url, self.clock = url, clock
        self.iterations = iterations  # testlerde hizli ozet icin
        self.engine = make_identity_engine(url)
        Base.metadata.create_all(self.engine, tables=list(IDENTITY_TABLES))
        self._session = sessionmaker(self.engine, expire_on_commit=False)
        self._lock = threading.Lock()  # kritik kontroller (son admin, limit) icin

    def close(self) -> None:
        self.engine.dispose()

    def _hash(self, password: str) -> str:
        return hash_password(password, iterations=self.iterations) if self.iterations else hash_password(password)

    def _db(self) -> Session:
        return self._session()

    # ------------------------------------------------------------------ giris
    def __len__(self) -> int:
        with self._db() as db:
            return int(db.scalar(select(func.count()).select_from(UserRow)) or 0)

    def active_count(self) -> int:
        with self._db() as db:
            return int(db.scalar(select(func.count()).select_from(UserRow).where(UserRow.active.is_(True))) or 0)

    def check(self, name: str, password: str) -> Principal | None:
        name = (name or "").strip().lower()
        with self._db() as db:
            u = db.scalar(select(UserRow).where(UserRow.username == name))
            encoded = u.password_hash if u is not None else self._DUMMY
            ok = verify_password(password or "", encoded)  # bilinmeyen kullanicida da ayni sure
            if not ok or u is None or not u.active:
                return None
            u.last_login_at = self.clock()
            db.commit()
            return Principal(u.username, u.role)

    def principal(self, name: str) -> Principal | None:
        """Oturumdaki kullanici hala aktif mi (rolu degistiyse guncel rol)."""
        with self._db() as db:
            u = db.scalar(select(UserRow).where(UserRow.username == name))
            return Principal(u.username, u.role) if u is not None and u.active else None

    # ------------------------------------------------------------------ yonetim
    def list(self) -> list[dict[str, Any]]:
        with self._db() as db:
            return [_user_dict(u) for u in db.scalars(select(UserRow).order_by(UserRow.username))]

    def get(self, user_id: int) -> dict[str, Any]:
        with self._db() as db:
            u = db.get(UserRow, int(user_id))
            if u is None:
                raise IdentityError(404, "NOT_FOUND", "kullanici yok")
            return _user_dict(u)

    def by_name(self, name: str) -> dict[str, Any] | None:
        with self._db() as db:
            u = db.scalar(select(UserRow).where(UserRow.username == name))
            return _user_dict(u) if u is not None else None

    def create(
        self,
        username: Any,
        role: Any,
        password: Any,
        display_name: Any = "",
        email: Any = "",
        must_change_password: bool = False,
        password_hash: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(username, str) or not USERNAME_RE.match(username.strip().lower()):
            raise IdentityError(
                422, "INVALID_FIELD", "kullanici adi 3-32 karakter: kucuk harf, rakam, . _ -", "username"
            )
        username = username.strip().lower()
        role = _role(role)
        email = _text(email, "email", 254)
        if email and not EMAIL_RE.match(email):
            raise IdentityError(422, "INVALID_FIELD", "e-posta gecersiz", "email")
        display_name = _text(display_name, "display_name", 128)
        encoded = password_hash or self._hash(validate_password(password))
        now = self.clock()
        with self._lock, self._db() as db:
            if db.scalar(select(UserRow.id).where(UserRow.username == username)) is not None:
                raise IdentityError(409, "USER_EXISTS", "bu kullanici adi zaten var", "username")
            u = UserRow(
                username=username,
                display_name=display_name,
                email=email,
                role=role,
                password_hash=encoded,
                active=True,
                must_change_password=bool(must_change_password),
                created_at=now,
                updated_at=now,
            )
            db.add(u)
            db.commit()
            return _user_dict(u)

    def _admins_left(self, db: Session, excluding: int) -> int:
        q = select(func.count()).select_from(UserRow)
        q = q.where(UserRow.role == "admin", UserRow.active.is_(True), UserRow.id != excluding)
        return int(db.scalar(q) or 0)

    def update(self, user_id: int, changes: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """(eski, yeni). Desteklenen alanlar: role, display_name, email, active."""
        allowed = {"role", "display_name", "email", "active"}
        unknown = set(changes) - allowed
        if unknown:
            raise IdentityError(422, "INVALID_FIELD", f"degistirilemez alan: {sorted(unknown)[0]}", sorted(unknown)[0])
        with self._lock, self._db() as db:
            u = db.get(UserRow, int(user_id))
            if u is None:
                raise IdentityError(404, "NOT_FOUND", "kullanici yok")
            before = _user_dict(u)
            if "role" in changes:
                u.role = _role(changes["role"])
            if "display_name" in changes:
                u.display_name = _text(changes["display_name"], "display_name", 128)
            if "email" in changes:
                email = _text(changes["email"], "email", 254)
                if email and not EMAIL_RE.match(email):
                    raise IdentityError(422, "INVALID_FIELD", "e-posta gecersiz", "email")
                u.email = email
            if "active" in changes:
                if not isinstance(changes["active"], bool):
                    raise IdentityError(422, "INVALID_FIELD", "active true/false olmali", "active")
                u.active = changes["active"]
            was_admin = before["role"] == "admin" and before["active"]
            if was_admin and (u.role != "admin" or not u.active) and self._admins_left(db, u.id) == 0:
                db.rollback()
                raise IdentityError(409, "LAST_ADMIN", "son aktif admin pasiflestirilemez ya da rolu dusurulemez")
            u.updated_at = self.clock()
            db.commit()
            return before, _user_dict(u)

    def set_password(self, user_id: int, password: Any, must_change: bool = False) -> dict[str, Any]:
        encoded = self._hash(validate_password(password))
        with self._db() as db:
            u = db.get(UserRow, int(user_id))
            if u is None:
                raise IdentityError(404, "NOT_FOUND", "kullanici yok")
            u.password_hash, u.must_change_password, u.updated_at = encoded, must_change, self.clock()
            db.commit()
            return _user_dict(u)

    def change_own_password(self, name: str, old: Any, new: Any) -> dict[str, Any]:
        with self._db() as db:
            u = db.scalar(select(UserRow).where(UserRow.username == name))
            if u is None or not verify_password(str(old or ""), u.password_hash):
                raise IdentityError(403, "INVALID_CREDENTIALS", "mevcut parola hatali", "old_password")
            if old == new:
                raise IdentityError(422, "INVALID_FIELD", "yeni parola eskisiyle ayni olamaz", "new_password")
            user_id = u.id
        return self.set_password(user_id, new)

    def upsert_hash(self, username: str, role: str, encoded: str) -> dict[str, Any]:
        """Bootstrap / ice aktarma: ozeti hazir kullaniciyi ekle ya da rol+parolasini guncelle."""
        if not str(encoded).startswith("pbkdf2_sha256$"):
            raise IdentityError(422, "INVALID_FIELD", f"{username}: parola pbkdf2_sha256 ozeti olmali")
        existing = self.by_name(username.strip().lower())
        if existing is None:
            return self.create(username, role, None, password_hash=encoded)
        with self._db() as db:
            u = db.get(UserRow, existing["id"])
            assert u is not None
            u.role, u.password_hash, u.active, u.updated_at = _role(role), encoded, True, self.clock()
            db.commit()
            return _user_dict(u)

    def import_yaml(self, path: str | None) -> int:
        """users.yaml'i tablo bossa ice aktarir; aktarilan kullanici sayisi."""
        if not path:
            return 0
        path = os.path.expanduser(path)
        if not os.path.exists(path) or len(self) > 0:
            return 0
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        n = 0
        for u in data.get("users") or []:
            self.upsert_hash(str(u["name"]), str(u["role"]), str(u["password"]))
            n += 1
        return n

    # ------------------------------------------------------------------ lisans metni
    def license_text(self) -> str | None:
        with self._db() as db:
            row = db.get(LicenseRow, 1)
            return row.text if row is not None else None

    def save_license(self, text: str, by: str) -> None:
        with self._db() as db:
            row = db.get(LicenseRow, 1)
            if row is None:
                db.add(LicenseRow(id=1, text=text, uploaded_at=self.clock(), uploaded_by=by))
            else:
                row.text, row.uploaded_at, row.uploaded_by = text, self.clock(), by
            db.commit()

    # ------------------------------------------------------------------ denetim kaydi
    def audit(
        self, actor: Principal | None, action: str, target: str = "", detail: dict | None = None, ip: str = ""
    ) -> None:
        with self._db() as db:
            db.add(
                AuditRow(
                    at=self.clock(),
                    actor=actor.name if actor else "-",
                    role=actor.role if actor else "",
                    action=action,
                    target=target,
                    detail=json.dumps(detail or {}, ensure_ascii=False, default=str),
                    ip=ip,
                )
            )
            db.commit()

    def audit_list(self, limit: int = 100, before: int | None = None, action: str | None = None) -> dict[str, Any]:
        """Yeniden eskiye; `before` ile sayfalama (id)."""
        with self._db() as db:
            q = select(AuditRow).order_by(AuditRow.id.desc()).limit(limit)
            if before:
                q = q.where(AuditRow.id < before)
            if action:
                q = q.where(AuditRow.action == action)
            rows = list(db.scalars(q))
        items = [
            {
                "id": r.id,
                "at": r.at,
                "actor": r.actor,
                "role": r.role,
                "action": r.action,
                "target": r.target,
                "detail": json.loads(r.detail or "{}"),
                "ip": r.ip,
            }
            for r in rows
        ]
        return {"items": items, "next": items[-1]["id"] if len(items) == limit else None}
