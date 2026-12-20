"""kimlik tablolari: users, licenses, audit_log

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20 15:00:00

Uygulama (movera_fleet.identity) acilista bu tablolari yoksa kendisi de olusturur; bu yuzden
migrasyon var olan tabloyu atlar (iki yol birbirini bozmaz).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    if not _exists("users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("username", sa.String(length=64), nullable=False),
            sa.Column("display_name", sa.String(length=128), server_default="", nullable=False),
            sa.Column("email", sa.String(length=254), server_default="", nullable=False),
            sa.Column("role", sa.String(length=16), nullable=False),
            sa.Column("password_hash", sa.Text(), nullable=False),
            sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
            sa.Column("must_change_password", sa.Boolean(), server_default=sa.false(), nullable=False),
            sa.Column("created_at", sa.Float(), nullable=False),
            sa.Column("updated_at", sa.Float(), nullable=False),
            sa.Column("last_login_at", sa.Float(), nullable=True),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
            sa.UniqueConstraint("username", name=op.f("uq_users_username")),
        )
    if not _exists("licenses"):
        op.create_table(
            "licenses",
            sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("uploaded_at", sa.Float(), nullable=False),
            sa.Column("uploaded_by", sa.String(length=64), server_default="", nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_licenses")),
        )
    if not _exists("audit_log"):
        op.create_table(
            "audit_log",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("at", sa.Float(), nullable=False),
            sa.Column("actor", sa.String(length=64), nullable=False),
            sa.Column("role", sa.String(length=16), server_default="", nullable=False),
            sa.Column("action", sa.String(length=64), nullable=False),
            sa.Column("target", sa.Text(), server_default="", nullable=False),
            sa.Column("detail", sa.Text(), server_default="{}", nullable=False),
            sa.Column("ip", sa.String(length=64), server_default="", nullable=False),
            sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_log")),
        )
        op.create_index(op.f("ix_audit_log_at"), "audit_log", ["at"], unique=False)
        op.create_index(op.f("ix_audit_log_action"), "audit_log", ["action"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_log_action"), table_name="audit_log")
    op.drop_index(op.f("ix_audit_log_at"), table_name="audit_log")
    op.drop_table("audit_log")
    op.drop_table("licenses")
    op.drop_table("users")
