#!/bin/sh
# Ilk acilista MOVERA_ADMIN_PASSWORD verilmisse ve kullanici dosyasi yoksa "admin" panel kullanicisini olusturur.
set -eu
users="${MOVERA_USERS_FILE:-/data/users.yaml}"
if [ -n "${MOVERA_ADMIN_PASSWORD:-}" ] && [ ! -s "$users" ]; then
  MOVERA_NEW_PASSWORD="$MOVERA_ADMIN_PASSWORD" python /opt/movera/scripts/add_user.py "${MOVERA_ADMIN_USER:-admin}" admin
fi
exec "$@"
