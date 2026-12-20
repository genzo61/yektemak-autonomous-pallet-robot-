"""API anahtari ve rol dogrulama. ROS bagimsiz.

Anahtarlar repoya girmez. Sunucu sadece SHA-256 ozetini saklar:

  * MOVERA_API_KEYS_FILE (varsayilan ~/.config/movera/api_keys.yaml):
        keys:
          - {name: erp-sap, role: erp, sha256: <64 hex>}
  * ya da MOVERA_API_KEYS ortam degiskeni: "ad:rol:sha256,ad2:rol2:sha256"

Yeni anahtar: uv run --project fleet python fleet/scripts/gen_api_key.py <ad> <rol>

Roller hiyerarsik degildir: her rolun sabit bir izin kumesi vardir (ROLE_PERMS). Uclar rol degil izin ister.
"""

import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass

import yaml

# ---------------------------------------------------------------------- roller ve izinler
# Izinler (uclarin istedigi):
#   fleet.view          izleme ekranlari (siparis/robot/envanter/analitik/ongoru/bakim okuma, canli veri)
#   alarms.view         alarm listesi
#   alarms.resolve      alarm cozme
#   fleet.control       e-stop, gorev atama, otomatik uretim, robot gonderme, simulasyon, palet kurtarma
#   fleet.mode          calisma modu (manual | auto | erp)
#   orders.manage       siparis olusturma/iptal (ERP API ve panel)
#   inventory.manage    palet/ERP lokasyon duzeltme
#   insights.manage     modelleri yeniden egitme
#   maintenance.manage  bakim is emirleri
#   integration.manage  webhook outbox
#   users.manage        panel kullanicilari
#   license.manage      urun lisansi
#   audit.view          denetim kaydi
PERMISSIONS = (
    "fleet.view", "alarms.view", "alarms.resolve", "fleet.control", "fleet.mode", "orders.manage",
    "inventory.manage", "insights.manage", "maintenance.manage", "integration.manage", "users.manage",
    "license.manage", "audit.view",
)
ROLE_PERMS: dict[str, frozenset[str]] = {
    "admin": frozenset(PERMISSIONS),
    "operator": frozenset({
        "fleet.view", "alarms.view", "alarms.resolve", "fleet.control", "orders.manage", "insights.manage",
    }),
    "technician": frozenset({"fleet.view", "alarms.view", "alarms.resolve", "maintenance.manage"}),
    "erp": frozenset({"fleet.view", "orders.manage", "inventory.manage"}),
    "viewer": frozenset({"fleet.view", "alarms.view"}),
}
ROLES = tuple(ROLE_PERMS)
DEFAULT_KEYS_FILE = os.path.join("~", ".config", "movera", "api_keys.yaml")


def role_permissions(role: str) -> list[str]:
    return sorted(ROLE_PERMS.get(role, ()))


@dataclass(frozen=True)
class Principal:
    name: str
    role: str

    def can(self, *perms: str) -> bool:
        """Verilen izinlerden en az biri rolde varsa True."""
        have = ROLE_PERMS.get(self.role, frozenset())
        return any(p in have for p in perms)

    @property
    def permissions(self) -> list[str]:
        return role_permissions(self.role)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class ApiKeys:

    def __init__(self, entries: dict[str, Principal] | None = None):
        self.entries: dict[str, Principal] = {}
        for digest, p in (entries or {}).items():
            self.add_hash(digest, p.name, p.role)

    def add_hash(self, digest, name, role):
        digest = digest.strip().lower()
        if role not in ROLES:
            raise ValueError(f"gecersiz rol: {role} ({' | '.join(ROLES)})")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"{name}: sha256 64 haneli hex olmali")
        self.entries[digest] = Principal(name, role)

    def add_key(self, key, name, role):
        """Testler ve tek seferlik kurulum icin: duz anahtari ozetleyip ekler."""
        self.add_hash(hash_key(key), name, role)

    def __len__(self):
        return len(self.entries)

    def authenticate(self, authorization: str | None) -> Principal | None:
        """'Bearer <anahtar>' basligi -> Principal ya da None (sabit zamanli karsilastirma)."""
        if not authorization:
            return None
        scheme, _, key = authorization.partition(" ")
        if scheme.lower() != "bearer" or not key.strip():
            return None
        digest = hash_key(key.strip())
        found = None
        for known, p in self.entries.items():
            if hmac.compare_digest(known, digest):
                found = p
        return found


def load_api_keys(path=None, env=None) -> ApiKeys:
    env = os.environ if env is None else env
    keys = ApiKeys()
    path = os.path.expanduser(path or env.get("MOVERA_API_KEYS_FILE") or DEFAULT_KEYS_FILE)
    if os.path.exists(path):
        with open(path) as f:
            d = yaml.safe_load(f) or {}
        for e in d.get("keys") or []:
            keys.add_hash(e["sha256"], e["name"], e["role"])
    for item in filter(None, (env.get("MOVERA_API_KEYS") or "").split(",")):
        parts = item.strip().split(":")
        if len(parts) != 3:
            raise ValueError("MOVERA_API_KEYS bicimi: ad:rol:sha256[,...]")
        keys.add_hash(parts[2], parts[0], parts[1])
    return keys


# ---------------------------------------------------------------------- panel kullanicilari
# Operator paneli icin kullanici adi + parola. Parolalar PBKDF2-SHA256 ile saklanir:
#   ~/.config/movera/users.yaml (git disi, izin 600)
#     users:
#       - {name: ali, role: admin, password: "pbkdf2_sha256$200000$<salt hex>$<ozet hex>"}
# Yeni kullanici: uv run --project fleet python fleet/scripts/add_user.py <ad> <rol>

PBKDF2_ITER = 200_000
DEFAULT_USERS_FILE = os.path.join("~", ".config", "movera", "users.yaml")
SESSION_TTL = 12 * 3600          # mutlak oturum suresi (s)
SESSION_IDLE = 30 * 60           # hareketsizlik suresi (s)
LOGIN_MAX_FAILS = 5              # dakikada en fazla basarisiz deneme (IP basina)
LOGIN_LOCK_S = 60


def hash_password(password: str, salt: bytes = None, iterations: int = PBKDF2_ITER) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, it, salt, digest = encoded.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, AttributeError):
        return False


class Users:
    """Panel kullanicilari (ad -> (rol, parola ozeti))."""

    _DUMMY = hash_password("zamanlama-esitleme", b"\0" * 16)

    def __init__(self, entries: dict[str, tuple] | None = None):
        self.entries = {}
        for name, (role, encoded) in (entries or {}).items():
            self.add(name, role, encoded)

    def add(self, name, role, encoded):
        if role not in ROLES:
            raise ValueError(f"gecersiz rol: {role}")
        if not str(encoded).startswith("pbkdf2_sha256$"):
            raise ValueError(f"{name}: parola pbkdf2_sha256 ozeti olmali (fleet/scripts/add_user.py)")
        self.entries[name] = (role, encoded)

    def __len__(self):
        return len(self.entries)

    def check(self, name, password) -> Principal | None:
        role, encoded = self.entries.get(name, (None, self._DUMMY))
        ok = verify_password(password or "", encoded)   # bilinmeyen kullanicida da ayni sure
        return Principal(name, role) if ok and role else None


def load_users(path=None, env=None) -> Users:
    env = os.environ if env is None else env
    path = os.path.expanduser(path or env.get("MOVERA_USERS_FILE") or DEFAULT_USERS_FILE)
    users = Users()
    if os.path.exists(path):
        with open(path) as f:
            d = yaml.safe_load(f) or {}
        for u in d.get("users") or []:
            users.add(u["name"], u["role"], u["password"])
    return users


class Sessions:
    """Kisa omurlu panel oturumlari. Token'in kendisi degil SHA-256 ozeti saklanir.
    store verilirse sqlite'ta (yeniden baslatmada korunur), yoksa bellekte."""

    def __init__(self, store=None, clock=time.time, ttl=SESSION_TTL, idle=SESSION_IDLE):
        self.store, self.clock, self.ttl, self.idle = store, clock, ttl, idle
        self._mem = {}
        self._fails = {}             # ip -> [zaman, ...]

    def create(self, principal: Principal):
        token = secrets.token_urlsafe(32)
        now = self.clock()
        rec = {"token_hash": hash_key(token), "user": principal.name, "role": principal.role,
               "created": now, "last_seen": now, "expires": now + self.ttl}
        if self.store is not None:
            self.store.session_put(rec)
        else:
            self._mem[rec["token_hash"]] = rec
        return token, rec

    def _get(self, h):
        return self.store.session_get(h) if self.store is not None else self._mem.get(h)

    def _delete(self, h):
        if self.store is not None:
            self.store.session_delete(h)
        else:
            self._mem.pop(h, None)

    def resolve(self, token) -> Principal | None:
        if not token:
            return None
        h = hash_key(token)
        rec = self._get(h)
        now = self.clock()
        if not rec:
            return None
        if now > rec["expires"] or now - rec["last_seen"] > self.idle:
            self._delete(h)
            return None
        if now - rec["last_seen"] > 30:           # her istekte yazma yok
            rec["last_seen"] = now
            if self.store is not None:
                self.store.session_touch(h, now)
        return Principal(rec["user"], rec["role"])

    def revoke(self, token):
        if token:
            self._delete(hash_key(token))

    def revoke_user(self, user):
        """Kullanicinin butun oturumlarini kapat (rol/parola degisti, pasiflestirildi)."""
        if self.store is not None:
            self.store.session_delete_user(user)
        else:
            self._mem = {h: r for h, r in self._mem.items() if r["user"] != user}

    # -------------------------------------------------- kaba kuvvet korumasi
    def locked(self, ip):
        now = self.clock()
        fails = [t for t in self._fails.get(ip, []) if now - t < LOGIN_LOCK_S]
        self._fails[ip] = fails
        return len(fails) >= LOGIN_MAX_FAILS

    def failed(self, ip):
        self._fails.setdefault(ip, []).append(self.clock())

    def succeeded(self, ip):
        self._fails.pop(ip, None)
