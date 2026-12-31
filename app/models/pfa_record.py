import datetime as dt
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.expense import utc_now


class PfaRecord(Base):
    """One filed (or pending) entry of one user; mirrors ``app.pfa.types.Record``."""

    __tablename__ = "pfa_records"
    __table_args__ = (UniqueConstraint("user_id", "seq", name="uq_pfa_records_user_seq"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("pfa_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Per-user number shown to the user ("nr. 7") and used by /sterge N.
    seq: Mapped[int] = mapped_column(Integer, nullable=False)

    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # Amounts are in the book currency of the user's country (RON for Romania, MDL for
    # Moldova), written on every record so no export or query has to guess it.
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    book_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="RON")
    payment: Mapped[str] = mapped_column(String(8), nullable=False)
    # True while "bank" was assumed because the message did not say how it was paid.
    payment_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    doc_type: Mapped[str] = mapped_column(String(16), nullable=False)
    doc_number: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    counterparty: Mapped[str | None] = mapped_column(String(255), nullable=True)
    vat_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    deductibility: Mapped[str] = mapped_column(String(16), nullable=False, default="full")
    share: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=Decimal(1))
    cap_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    original_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)
    # Fixed assets: useful life chosen by the user and the date put into use (NULL: the
    # catalogue default and the purchase date). Receipts: buyer's fiscal code printed?
    useful_life_years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # ``dt.date``: inside this class the name ``date`` is the column above.
    put_into_use: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    buyer_code_on_receipt: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="text")
    document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("pfa_documents.id", ondelete="SET NULL"), nullable=True
    )
    # active / pending / deleted
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="active", index=True)
    # While pending: {"stages": [...], "questions": {stage: {"ro": .., "en": ..}}, "label": ..}
    pending: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
