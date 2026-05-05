"""add budget unique constraint

Revision ID: 20260505_0003
Revises: 20260505_0002
Create Date: 2026-05-05 11:25:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260505_0003"
down_revision: str | None = "20260505_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_budgets_category_currency",
        "budgets",
        ["category", "currency"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_budgets_category_currency", "budgets", type_="unique")
