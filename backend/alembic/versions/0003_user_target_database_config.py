"""scope target database connections to the account that saved them

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.services.target_db import decrypt_target_url, encrypt_target_url


revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_target_database_config",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("encrypted_url", sa.Text(), nullable=False),
        sa.Column("schemas", sa.String(length=255), nullable=False),
        sa.Column("revision", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    bind = op.get_bind()
    old = bind.execute(sa.text(
        "SELECT updated_by, url, schemas, revision, updated_at FROM target_database_config "
        "WHERE updated_by IS NOT NULL"
    )).mappings().all()
    for row in old:
        bind.execute(sa.text(
            "INSERT INTO user_target_database_config "
            "(user_id, encrypted_url, schemas, revision, updated_at) "
            "VALUES (:user_id, :encrypted_url, :schemas, :revision, :updated_at)"
        ), {
            "user_id": row["updated_by"], "encrypted_url": encrypt_target_url(row["url"]),
            "schemas": row["schemas"], "revision": row["revision"], "updated_at": row["updated_at"],
        })
    # Legacy rows without an owner cannot safely become a user's private connection.
    op.drop_table("target_database_config")


def downgrade() -> None:
    op.create_table(
        "target_database_config",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("schemas", sa.String(length=255), nullable=False),
        sa.Column("revision", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT user_id, encrypted_url, schemas, revision, updated_at "
        "FROM user_target_database_config ORDER BY updated_at DESC"
    )).mappings().all()
    if rows:
        row = rows[0]
        bind.execute(sa.text(
            "INSERT INTO target_database_config (id, url, schemas, revision, updated_at, updated_by) "
            "VALUES (1, :url, :schemas, :revision, :updated_at, :updated_by)"
        ), {
            "url": decrypt_target_url(row["encrypted_url"]), "schemas": row["schemas"],
            "revision": row["revision"], "updated_at": row["updated_at"], "updated_by": row["user_id"],
        })
    op.drop_table("user_target_database_config")
