#!/usr/bin/env python3
"""Operator paneli kullanicisi ekler ya da parolasini degistirir.

  uv run --project fleet python fleet/scripts/add_user.py ali operator

Parola sorulur (ekranda gorunmez). ~/.config/movera/users.yaml dosyasina sadece
PBKDF2-SHA256 ozeti yazilir (dosya git disidir, izin 600). Roller: admin | operator | technician | erp | viewer.
Dosya yeri MOVERA_USERS_FILE ile degistirilebilir.
"""

import getpass
import hashlib
import os
import secrets
import sys

import yaml

ROLES = ("admin", "operator", "technician", "erp", "viewer")
ITER = 200_000


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in ROLES:
        print(__doc__)
        sys.exit(2)
    name, role = sys.argv[1], sys.argv[2]
    pw = os.environ.get("MOVERA_NEW_PASSWORD") or getpass.getpass(f"{name} parolasi: ")
    if not os.environ.get("MOVERA_NEW_PASSWORD") and pw != getpass.getpass("tekrar: "):
        sys.exit("parolalar ayni degil")
    if len(pw) < 10:
        sys.exit("parola en az 10 karakter olmali")
    salt = secrets.token_bytes(16)
    encoded = f"pbkdf2_sha256${ITER}${salt.hex()}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, ITER).hex()}"
    path = os.path.expanduser(os.environ.get("MOVERA_USERS_FILE") or "~/.config/movera/users.yaml")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = {}
    if os.path.exists(path):
        with open(path) as f:
            data = yaml.safe_load(f) or {}
    users = [u for u in data.get("users") or [] if u.get("name") != name]
    users.append({"name": name, "role": role, "password": encoded})
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("# Operator paneli kullanicilari (PBKDF2-SHA256). fleet/scripts/add_user.py ile yonetin.\n")
        yaml.safe_dump({"users": users}, f, sort_keys=False)
    os.chmod(path, 0o600)
    print(f"{name} ({role}) kaydedildi: {path}")


if __name__ == "__main__":
    main()
