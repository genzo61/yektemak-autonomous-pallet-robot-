"""Alembic baslangic migrasyonu fleet_store (sqlite) semasiyla ayni tablo/sutunlari olusturur."""

import os
import sqlite3

from alembic import command
from alembic.config import Config

from movera_fleet.db import database_url
from movera_fleet.db.models import IDENTITY_TABLES
from movera_fleet.fleet_store import FleetStore

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def columns(path):
    con = sqlite3.connect(path)
    out = {}
    for (name,) in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != 'alembic_version'"
    ):
        out[name] = {r[1] for r in con.execute(f"PRAGMA table_info({name})")}
    con.close()
    return out


def test_alembic_matches_fleet_store(tmp_path, monkeypatch):
    store_db = tmp_path / "store.db"
    FleetStore(str(store_db)).close()
    al_db = tmp_path / "alembic.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{al_db}")
    cfg = Config(os.path.join(ROOT, "alembic.ini"))
    command.upgrade(cfg, "head")
    identity = {t.name for t in IDENTITY_TABLES}
    got = columns(str(al_db))
    assert {k: v for k, v in got.items() if k not in identity} == columns(str(store_db))
    assert identity <= set(got)  # 0002: kimlik tablolari
    command.downgrade(cfg, "base")
    assert columns(str(al_db)) == {}


def test_database_url_precedence(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("MOVERA_FLEET_DATABASE_URL", raising=False)
    assert database_url(str(tmp_path / "a.db")) == f"sqlite:///{tmp_path / 'a.db'}"
    monkeypatch.setenv("MOVERA_FLEET_DATABASE_URL", "postgresql+psycopg://x/y")
    assert database_url("ignored") == "postgresql+psycopg://x/y"
    monkeypatch.setenv("DATABASE_URL", "sqlite:///z.db")
    assert database_url() == "sqlite:///z.db"
