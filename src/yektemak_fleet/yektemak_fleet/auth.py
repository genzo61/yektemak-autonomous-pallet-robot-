"""API anahtari ve rol dogrulama. ROS bagimsiz.

Anahtarlar repoya girmez. Sunucu sadece SHA-256 ozetini saklar:

  * YEKTEMAK_API_KEYS_FILE (varsayilan ~/.config/yektemak/api_keys.yaml):
        keys:
          - {name: erp-sap, role: erp, sha256: <64 hex>}
  * ya da YEKTEMAK_API_KEYS ortam degiskeni: "ad:rol:sha256,ad2:rol2:sha256"

Yeni anahtar: python3 tools/gen_api_key.py <ad> <rol>

Roller hiyerarsik: erp < operator < admin.
"""

import hashlib
import hmac
import os
from dataclasses import dataclass
from typing import Dict, Optional

import yaml

ROLES = {"erp": 1, "operator": 2, "admin": 3}
DEFAULT_KEYS_FILE = os.path.join("~", ".config", "yektemak", "api_keys.yaml")


@dataclass(frozen=True)
class Principal:
    name: str
    role: str

    def has(self, role):
        return ROLES.get(self.role, 0) >= ROLES[role]


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class ApiKeys:

    def __init__(self, entries: Optional[Dict[str, Principal]] = None):
        self.entries: Dict[str, Principal] = {}
        for digest, p in (entries or {}).items():
            self.add_hash(digest, p.name, p.role)

    def add_hash(self, digest, name, role):
        digest = digest.strip().lower()
        if role not in ROLES:
            raise ValueError(f"gecersiz rol: {role} (erp | operator | admin)")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"{name}: sha256 64 haneli hex olmali")
        self.entries[digest] = Principal(name, role)

    def add_key(self, key, name, role):
        """Testler ve tek seferlik kurulum icin: duz anahtari ozetleyip ekler."""
        self.add_hash(hash_key(key), name, role)

    def __len__(self):
        return len(self.entries)

    def authenticate(self, authorization: Optional[str]) -> Optional[Principal]:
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
    path = os.path.expanduser(path or env.get("YEKTEMAK_API_KEYS_FILE") or DEFAULT_KEYS_FILE)
    if os.path.exists(path):
        with open(path) as f:
            d = yaml.safe_load(f) or {}
        for e in d.get("keys") or []:
            keys.add_hash(e["sha256"], e["name"], e["role"])
    for item in filter(None, (env.get("YEKTEMAK_API_KEYS") or "").split(",")):
        parts = item.strip().split(":")
        if len(parts) != 3:
            raise ValueError("YEKTEMAK_API_KEYS bicimi: ad:rol:sha256[,...]")
        keys.add_hash(parts[2], parts[0], parts[1])
    return keys
