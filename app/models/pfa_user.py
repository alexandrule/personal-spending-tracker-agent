from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.models.expense import utc_now


class PfaUser(Base):
    """One freelancer using the public bookkeeping bot (one Telegram private chat)."""

    __tablename__ = "pfa_users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    telegram_chat_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, unique=True, index=True
    )
    language: Mapped[str] = mapped_column(String(2), nullable=False, default="ro")
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # regime -> vat -> insurance -> done
    onboarding_state: Mapped[str] = mapped_column(String(16), nullable=False, default="regime")
    # sistem_real / norma / unknown
    regime: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    vat_payer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_other_insurance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    holder_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    trial_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trial_ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
