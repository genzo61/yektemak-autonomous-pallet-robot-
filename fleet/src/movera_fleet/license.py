"""Urun lisansi: Ed25519 imzali lisans metni.

Bicim: `<base64url(JSON yuk)>.<base64url(imza)>`. Yuk:

    {"license_id": "MOV-2027-0001", "customer": "Yektemak", "site": "Akis fabrikasi",
     "issued": "2027-01-01", "expires": "2028-01-01", "max_users": 10, "max_robots": 4,
     "modules": ["insights", "maintenance", "analytics", "erp"]}

Imzalayan ozel anahtar repoya girmez (scripts/gen_license.py keygen ile uretilir, ~/.config/movera/). Sunucu
yalniz acik anahtari bilir: PUBLIC_KEY (gomulu) ya da MOVERA_LICENSE_PUBKEY (base64, test/ozel kurulum).

Durumlar:
  * demo     lisans yok: DEMO_LIMITS, butun moduller acik, panelde uyari.
  * valid    gecerli.
  * grace    suresi doldu, GRACE_DAYS icinde: her sey calisir, uyari.
  * expired  tolerans da bitti: salt okunur (degistiren istekler 402 LICENSE_EXPIRED; e-stop ve lisans yukleme
             her zaman acik).
  * invalid  kayitli metin bozuk/imza gecersiz: demo gibi davranir, uyari.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

# Movera lisans imzalama anahtarinin acik yarisi (ozel yari yalniz lisans verende).
PUBLIC_KEY = "eHbJYcc1jjK9kDQAXvrlmrWEkHDtsFzT750aKt9aDn8="
MODULES = ("insights", "maintenance", "analytics", "erp")
DEMO_LIMITS = {"max_users": 3, "max_robots": 2}
GRACE_DAYS = 14


class LicenseError(ValueError):
    pass


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def public_key_b64(private: Ed25519PrivateKey) -> str:
    from cryptography.hazmat.primitives import serialization

    raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def _check_payload(p: Any) -> dict[str, Any]:
    if not isinstance(p, dict):
        raise LicenseError("lisans yuku nesne olmali")
    for k in ("license_id", "customer", "expires", "max_users", "max_robots", "modules"):
        if k not in p:
            raise LicenseError(f"lisans alani eksik: {k}")
    try:
        date.fromisoformat(str(p["expires"]))
        if p.get("issued"):
            date.fromisoformat(str(p["issued"]))
    except ValueError as e:
        raise LicenseError("tarih YYYY-AA-GG olmali") from e
    for k in ("max_users", "max_robots"):
        if not isinstance(p[k], int) or p[k] < 1:
            raise LicenseError(f"{k} pozitif tamsayi olmali")
    if not isinstance(p["modules"], list) or any(m not in MODULES for m in p["modules"]):
        raise LicenseError(f"moduller: {', '.join(MODULES)}")
    return p


def sign(payload: dict[str, Any], private: Ed25519PrivateKey) -> str:
    body = json.dumps(_check_payload(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return f"{_b64e(body)}.{_b64e(private.sign(body))}"


def verify(text: str, public_b64: str) -> dict[str, Any]:
    """Imzayi dogrular, yuku dondurur; hatada LicenseError."""
    try:
        body_s, sig_s = text.strip().split(".")
        body, sig = _b64d(body_s), _b64d(sig_s)
        pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64))
    except (ValueError, binascii.Error) as e:
        raise LicenseError("lisans metni bozuk") from e
    try:
        pub.verify(sig, body)
    except InvalidSignature as e:
        raise LicenseError("lisans imzasi gecersiz") from e
    try:
        payload = json.loads(body)
    except ValueError as e:
        raise LicenseError("lisans yuku JSON degil") from e
    return _check_payload(payload)


class LicenseManager:
    """Kayitli lisansi (UserStore.license_text) okur, durumunu hesaplar ve sinirlari uygular."""

    def __init__(
        self,
        store: Any = None,
        public_b64: str | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.store, self.clock = store, clock
        self.public_b64 = public_b64 or os.environ.get("MOVERA_LICENSE_PUBKEY") or PUBLIC_KEY
        self._lock = threading.Lock()
        self._payload: dict[str, Any] | None = None
        self._error: str | None = None
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        text = self.store.license_text() if self.store is not None else None
        self._payload, self._error = None, None
        if text:
            try:
                self._payload = verify(text, self.public_b64)
            except LicenseError as e:
                self._error = str(e)
        self._loaded = True

    def install(self, text: Any, by: str) -> dict[str, Any]:
        if not isinstance(text, str) or not text.strip():
            raise LicenseError("lisans metni bos")
        verify(text, self.public_b64)  # gecersizse kaydetme
        if self.store is None:
            raise LicenseError("lisans deposu yok")
        self.store.save_license(text.strip(), by)
        with self._lock:
            self._loaded = False
        return self.info()

    def info(self) -> dict[str, Any]:
        with self._lock:
            self._load()
            p, err = self._payload, self._error
        today = datetime.fromtimestamp(self.clock(), UTC).date()
        if p is None:
            return {
                "status": "invalid" if err else "demo",
                "message": err or "lisans yuklenmedi (demo modu)",
                "license_id": None,
                "customer": None,
                "site": None,
                "issued": None,
                "expires": None,
                "days_left": None,
                "max_users": DEMO_LIMITS["max_users"],
                "max_robots": DEMO_LIMITS["max_robots"],
                "modules": list(MODULES),
                "read_only": False,
            }
        expires = date.fromisoformat(str(p["expires"]))
        days_left = (expires - today).days
        if days_left >= 0:
            status, msg = "valid", ""
        elif -days_left <= GRACE_DAYS:
            status, msg = "grace", f"lisans suresi doldu; {GRACE_DAYS + days_left} gun icinde yenileyin"
        else:
            status, msg = "expired", "lisans suresi doldu: panel salt okunur (e-stop calisir)"
        return {
            "status": status,
            "message": msg,
            "license_id": str(p["license_id"]),
            "customer": str(p["customer"]),
            "site": str(p.get("site") or ""),
            "issued": p.get("issued"),
            "expires": str(p["expires"]),
            "days_left": days_left,
            "max_users": int(p["max_users"]),
            "max_robots": int(p["max_robots"]),
            "modules": [m for m in MODULES if m in p["modules"]],
            "read_only": status == "expired",
        }

    def module_enabled(self, module: str) -> bool:
        return module in self.info()["modules"]
