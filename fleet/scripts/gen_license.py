#!/usr/bin/env python3
"""Movera urun lisansi uretir (lisans veren taraf icin; musteriye verilmez).

  # 1) bir kez: imzalama anahtar cifti (ozel anahtar ~/.config/movera/license_signing_key, izin 600)
  uv run --project fleet python fleet/scripts/gen_license.py keygen
  #    -> yazdirilan acik anahtari fleet/src/movera_fleet/license.py PUBLIC_KEY'e koyun

  # 2) musteri basina lisans
  uv run --project fleet python fleet/scripts/gen_license.py sign --customer "Yektemak" --site "Akis" \\
      --expires 2028-01-01 --max-users 10 --max-robots 4 --modules insights,maintenance,analytics,erp

Cikan tek satirlik metin panelde Lisans ekranina yapistirilir (ya da PUT /api/v2/license).
OZEL ANAHTARI KAYBETMEYIN VE REPOYA KOYMAYIN: yedekleyin (parola yoneticisi / sifreli disk).
"""

import argparse
import base64
import os
import sys
from datetime import date

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY_FILE = os.path.join("~", ".config", "movera", "license_signing_key")


def load_key(path):
    with open(os.path.expanduser(path), "rb") as f:
        raw = base64.b64decode(f.read().strip())
    return Ed25519PrivateKey.from_private_bytes(raw)


def main():
    from movera_fleet.license import MODULES, public_key_b64, sign

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--key", default=KEY_FILE)
    k.add_argument("--force", action="store_true")
    s = sub.add_parser("sign")
    s.add_argument("--key", default=KEY_FILE)
    s.add_argument("--customer", required=True)
    s.add_argument("--site", default="")
    s.add_argument("--id", dest="license_id")
    s.add_argument("--expires", required=True, help="YYYY-AA-GG")
    s.add_argument("--max-users", type=int, required=True)
    s.add_argument("--max-robots", type=int, required=True)
    s.add_argument("--modules", default=",".join(MODULES))
    args = ap.parse_args()

    if args.cmd == "keygen":
        path = os.path.expanduser(args.key)
        if os.path.exists(path) and not args.force:
            sys.exit(f"{path} zaten var (uzerine yazmak lisanslari gecersiz kilar; --force)")
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
        )
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(base64.b64encode(raw).decode() + "\n")
        print(f"ozel anahtar: {path} (yedekleyin, repoya koymayin)")
        print(f"acik anahtar (license.py PUBLIC_KEY): {public_key_b64(key)}")
        return

    key = load_key(args.key)
    today = date.today().isoformat()
    payload = {
        "license_id": args.license_id or f"MOV-{today.replace('-', '')}-{os.urandom(2).hex().upper()}",
        "customer": args.customer,
        "site": args.site,
        "issued": today,
        "expires": args.expires,
        "max_users": args.max_users,
        "max_robots": args.max_robots,
        "modules": [m.strip() for m in args.modules.split(",") if m.strip()],
    }
    print(sign(payload, key))


if __name__ == "__main__":
    main()
