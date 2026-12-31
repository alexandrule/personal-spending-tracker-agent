"""add pfa tables (public bookkeeping bot)

Revision ID: 20261230_0005
Revises: 20260506_0004
Create Date: 2026-12-30 21:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261230_0005"
down_revision: str | None = "20260506_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "pfa_users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("telegram_chat_id", sa.BigInteger(), nullable=False),
        sa.Column("language", sa.String(length=2), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("onboarding_state", sa.String(length=16), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=False),
        sa.Column("regime", sa.String(length=16), nullable=False),
        sa.Column("vat_payer", sa.Boolean(), nullable=False),
        sa.Column("has_other_insurance", sa.Boolean(), nullable=False),
        sa.Column("salary_at_least_6_min_wages", sa.Boolean(), nullable=True),
        sa.Column("pensioner", sa.Boolean(), nullable=False),
        sa.Column("exemption_used_at_work", sa.Boolean(), nullable=True),
        sa.Column("employees", sa.JSON(), nullable=True),
        sa.Column("carried_losses", sa.Numeric(14, 2), nullable=False),
        sa.Column("holder_name", sa.String(length=255), nullable=True),
        sa.Column("trial_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trial_ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_pfa_users_telegram_chat_id"), "pfa_users", ["telegram_chat_id"], unique=True
    )

    op.create_table(
        "pfa_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("mime", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("stored_path", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["pfa_users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "sha256", name="uq_pfa_documents_user_sha256"),
    )
    op.create_index(op.f("ix_pfa_documents_user_id"), "pfa_documents", ["user_id"])

    op.create_table(
        "pfa_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("book_currency", sa.String(length=3), nullable=False),
        sa.Column("payment", sa.String(length=8), nullable=False),
        sa.Column("payment_assumed", sa.Boolean(), nullable=False),
        sa.Column("doc_type", sa.String(length=16), nullable=False),
        sa.Column("doc_number", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("counterparty", sa.String(length=255), nullable=True),
        sa.Column("vat_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("deductibility", sa.String(length=16), nullable=False),
        sa.Column("share", sa.Numeric(5, 4), nullable=False),
        sa.Column("cap_key", sa.String(length=64), nullable=True),
        sa.Column("original_amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("original_currency", sa.String(length=3), nullable=True),
        sa.Column("fx_rate", sa.Numeric(14, 6), nullable=True),
        sa.Column("useful_life_years", sa.Integer(), nullable=True),
        sa.Column("put_into_use", sa.Date(), nullable=True),
        sa.Column("buyer_code_on_receipt", sa.Boolean(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=8), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("pending", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["pfa_users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["pfa_documents.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "seq", name="uq_pfa_records_user_seq"),
    )
    op.create_index(op.f("ix_pfa_records_user_id"), "pfa_records", ["user_id"])
    op.create_index(op.f("ix_pfa_records_date"), "pfa_records", ["date"])
    op.create_index(op.f("ix_pfa_records_status"), "pfa_records", ["status"])

    op.create_table(
        "pfa_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("telegram_payment_charge_id", sa.String(length=255), nullable=False),
        sa.Column("stars_amount", sa.Integer(), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["pfa_users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_pfa_payments_user_id"), "pfa_payments", ["user_id"])
    op.create_index(
        op.f("ix_pfa_payments_telegram_payment_charge_id"),
        "pfa_payments",
        ["telegram_payment_charge_id"],
        unique=True,
    )

    op.create_table(
        "pfa_telegram_updates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("update_id", sa.BigInteger(), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_pfa_telegram_updates_update_id"),
        "pfa_telegram_updates",
        ["update_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_pfa_telegram_updates_update_id"), table_name="pfa_telegram_updates")
    op.drop_table("pfa_telegram_updates")
    op.drop_index(
        op.f("ix_pfa_payments_telegram_payment_charge_id"), table_name="pfa_payments"
    )
    op.drop_index(op.f("ix_pfa_payments_user_id"), table_name="pfa_payments")
    op.drop_table("pfa_payments")
    op.drop_index(op.f("ix_pfa_records_status"), table_name="pfa_records")
    op.drop_index(op.f("ix_pfa_records_date"), table_name="pfa_records")
    op.drop_index(op.f("ix_pfa_records_user_id"), table_name="pfa_records")
    op.drop_table("pfa_records")
    op.drop_index(op.f("ix_pfa_documents_user_id"), table_name="pfa_documents")
    op.drop_table("pfa_documents")
    op.drop_index(op.f("ix_pfa_users_telegram_chat_id"), table_name="pfa_users")
    op.drop_table("pfa_users")
