"""add telegram updates

Revision ID: 20260506_0004
Revises: 20260505_0003
Create Date: 2026-05-06 13:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260506_0004"
down_revision: str | None = "20260505_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "telegram_updates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("update_id", sa.BigInteger(), nullable=False),
        sa.Column("chat_id", sa.String(length=64), nullable=True),
        sa.Column("message_text", sa.Text(), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_telegram_updates_update_id"), "telegram_updates", ["update_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_telegram_updates_update_id"), table_name="telegram_updates")
    op.drop_table("telegram_updates")
