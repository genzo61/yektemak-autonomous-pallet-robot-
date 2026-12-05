"""Alembic baslangic migrasyonu fleet_store (sqlite) semasiyla ayni tablo/sutunlari olusturur."""

import os
import sqlite3

from alembic import command
from alembic.config import Config

from movera_fleet.db import database_url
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
    assert columns(str(al_db)) == columns(str(store_db))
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
