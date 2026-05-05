"""add tracker schema

Revision ID: 20260505_0002
Revises: 20260505_0001
Create Date: 2026-05-05 10:55:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260505_0002"
down_revision: str | None = "20260505_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("expenses", sa.Column("date", sa.Date(), nullable=True))
    op.add_column("expenses", sa.Column("source", sa.String(length=16), server_default="chat", nullable=False))
    op.add_column("expenses", sa.Column("raw_input", sa.Text(), nullable=True))

    op.execute("UPDATE expenses SET date = spent_at::date, raw_input = source_text")
    op.alter_column("expenses", "date", nullable=False)
    op.alter_column("expenses", "currency", server_default="EUR", existing_type=sa.String(length=3))

    op.drop_column("expenses", "language")
    op.drop_column("expenses", "source_text")
    op.drop_column("expenses", "spent_at")
    op.create_index(op.f("ix_expenses_date"), "expenses", ["date"], unique=False)

    op.create_table(
        "category_rules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("pattern", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("merchant", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_category_rules_pattern"), "category_rules", ["pattern"], unique=False)
    op.create_index(op.f("ix_category_rules_category"), "category_rules", ["category"], unique=False)

    op.create_table(
        "budgets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("monthly_limit", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), server_default="EUR", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_budgets_category"), "budgets", ["category"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_budgets_category"), table_name="budgets")
    op.drop_table("budgets")

    op.drop_index(op.f("ix_category_rules_category"), table_name="category_rules")
    op.drop_index(op.f("ix_category_rules_pattern"), table_name="category_rules")
    op.drop_table("category_rules")

    op.add_column("expenses", sa.Column("spent_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("expenses", sa.Column("source_text", sa.Text(), nullable=True))
    op.add_column("expenses", sa.Column("language", sa.String(length=16), server_default="unknown", nullable=False))

    op.execute("UPDATE expenses SET spent_at = date::timestamp, source_text = raw_input")
    op.alter_column("expenses", "spent_at", nullable=False)

    op.drop_index(op.f("ix_expenses_date"), table_name="expenses")
    op.drop_column("expenses", "raw_input")
    op.drop_column("expenses", "source")
    op.drop_column("expenses", "date")
    op.alter_column("expenses", "currency", server_default=None, existing_type=sa.String(length=3))
