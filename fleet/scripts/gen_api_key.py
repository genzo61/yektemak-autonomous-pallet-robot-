#!/usr/bin/env python3
"""Yeni API anahtari uretir.

  uv run --project fleet python fleet/scripts/gen_api_key.py erp-sap erp

Anahtari bir kez gosterir (ERP tarafina verin); sunucuya sadece SHA-256 ozeti yazilir.
Ciktidaki satiri ~/.config/movera/api_keys.yaml dosyasindaki 'keys:' altina ekleyin
(dosya git disidir, izinleri 600 olmali).
"""

import hashlib
import secrets
import sys

ROLES = ("admin", "operator", "technician", "erp", "viewer")


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in ROLES:
        print(__doc__)
        print(f"rol: {' | '.join(ROLES)}")
        sys.exit(2)
    name, role = sys.argv[1], sys.argv[2]
    key = "mv_" + secrets.token_urlsafe(32)
    digest = hashlib.sha256(key.encode()).hexdigest()
    print(f"API anahtari ({name}, {role}) - bir daha gosterilmeyecek:\n  {key}\n")
    print("api_keys.yaml satiri:")
    print(f"  - {{name: {name}, role: {role}, sha256: {digest}}}")


if __name__ == "__main__":
    main()
