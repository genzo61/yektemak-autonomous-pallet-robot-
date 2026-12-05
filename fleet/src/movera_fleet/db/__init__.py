"""SQLAlchemy 2 + Alembic altyapisi (PostgreSQL gecisi icin).

Bugun calisan depolama movera_fleet.fleet_store (sqlite, kendi sema surumleri) olarak kalir.
Buradaki modeller ayni semayi (fleet_store SCHEMA_VERSION 2) tanimlar; Alembic ile bos bir
PostgreSQL/sqlite veritabani olusturulabilir:

  cd fleet && DATABASE_URL=postgresql+psycopg://... uv run alembic upgrade head

Veri erisiminin SQLAlchemy'ye tasinmasi ayri bir adimdir (docs/RESTRUCTURE_PLAN.md K5).
"""

from __future__ import annotations

import os

from sqlalchemy import Engine, create_engine

from movera_fleet.db.models import Base

__all__ = ["Base", "database_url", "make_engine"]


def database_url(db_path: str | None = None) -> str:
    """DATABASE_URL > MOVERA_FLEET_DATABASE_URL > db_path (sqlite)."""
    url = os.environ.get("DATABASE_URL") or os.environ.get("MOVERA_FLEET_DATABASE_URL")
    if url:
        return url
    path = os.path.expanduser(db_path or os.path.join("~", ".local", "share", "yektemak", "fleet.db"))
    return f"sqlite:///{path}"


def make_engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url(), future=True)
