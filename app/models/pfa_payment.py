from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class PfaPayment(Base):
    """One Telegram Stars payment for the monthly plan."""

    __tablename__ = "pfa_payments"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("pfa_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    telegram_payment_charge_id: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True, index=True
    )
    stars_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
