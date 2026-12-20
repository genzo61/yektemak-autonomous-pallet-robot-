#!/usr/bin/env python3
"""Panel kullanicisi ekler ya da rol/parolasini gunceller (ilk admin'i olusturmak icin).

  uv run --project fleet python fleet/scripts/add_user.py ali admin
  uv run --project fleet python fleet/scripts/add_user.py --db ~/.local/share/movera/fleet.db ali admin
  DATABASE_URL=postgresql+psycopg://movera:parola@localhost:5432/movera \\
      uv run --project fleet python fleet/scripts/add_user.py ali admin

Parola sorulur (ekranda gorunmez; MOVERA_NEW_PASSWORD ile de verilebilir). Kullanici, filo sunucusunun kullandigi
veritabanina yazilir: DATABASE_URL > MOVERA_FLEET_DATABASE_URL > --db > ~/.local/share/movera/fleet.db (sqlite).
Sonraki kullanicilar paneldeki Kullanicilar ekranindan eklenebilir.

Roller: admin | operator | technician | erp | viewer.

--yaml: eski yontem, ~/.config/movera/users.yaml'a yazar (MOVERA_USERS_FILE). Sunucu bu dosyayi kullanici
tablosu bossa bir kez ice aktarir.
"""

import argparse
import getpass
import os
import sys

import yaml

ROLES = ("admin", "operator", "technician", "erp", "viewer")
DEFAULT_DB = os.path.join("~", ".local", "share", "movera", "fleet.db")


def ask_password(name):
    pw = os.environ.get("MOVERA_NEW_PASSWORD") or getpass.getpass(f"{name} parolasi: ")
    if not os.environ.get("MOVERA_NEW_PASSWORD") and pw != getpass.getpass("tekrar: "):
        sys.exit("parolalar ayni degil")
    if len(pw) < 10:
        sys.exit("parola en az 10 karakter olmali")
    return pw


def write_yaml(name, role, encoded):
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
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name")
    ap.add_argument("role", choices=ROLES)
    ap.add_argument("--db", help="filo sqlite dosyasi (DATABASE_URL yoksa)")
    ap.add_argument("--yaml", action="store_true", help="veritabani yerine users.yaml'a yaz (eski yontem)")
    args = ap.parse_args()

    from movera_fleet.auth import hash_password
    from movera_fleet.identity import IdentityError, UserStore, identity_url

    name = args.name.strip().lower()
    encoded = hash_password(ask_password(name))
    if args.yaml:
        print(f"{name} ({args.role}) kaydedildi: {write_yaml(name, args.role, encoded)}")
        return
    url = identity_url("", args.db or DEFAULT_DB)
    store = UserStore(url)
    try:
        store.upsert_hash(name, args.role, encoded)
    except IdentityError as e:
        sys.exit(e.message)
    finally:
        store.close()
    where = url.split("@")[-1] if "@" in url else url  # parolayi yazdirma
    print(f"{name} ({args.role}) kaydedildi: {where}")


if __name__ == "__main__":
    main()
