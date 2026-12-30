from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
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
    amount_ron: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    payment: Mapped[str] = mapped_column(String(8), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(16), nullable=False)
    doc_number: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    counterparty: Mapped[str | None] = mapped_column(String(255), nullable=True)
    vat_amount_ron: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    deductibility: Mapped[str] = mapped_column(String(16), nullable=False, default="full")
    share: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=Decimal(1))
    cap_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    original_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 6), nullable=True)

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
