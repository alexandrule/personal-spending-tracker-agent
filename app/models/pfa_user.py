from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, Numeric, String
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
    # [country ->] regime -> vat -> insurance -> done (the steps come from the country)
    onboarding_state: Mapped[str] = mapped_column(String(16), nullable=False, default="regime")
    # Key in app.pfa.countries: decides the rules and the book currency. Never changes
    # once the first record is filed.
    country: Mapped[str] = mapped_column(String(2), nullable=False, default="RO")
    # One of the country's regime keys (Romania: sistem_real / norma), or "unknown".
    regime: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    vat_payer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_other_insurance: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Finer facts behind has_other_insurance; NULL / false until the user is asked.
    salary_at_least_6_min_wages: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    pensioner: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Moldova (CET18): the personal exemption was already used at a workplace this year.
    # NULL until the user is asked. Read only by Moldova's rules.
    exemption_used_at_work: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Moldova (IT Park resident): employees who worked at least one day in a month under an
    # employment contract, as the user stated them. {"2026-03": 2} holds from March 2026
    # on; {"=2026-05": 3} holds for May 2026 only. NULL until the user is asked.
    employees: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # Fiscal losses of earlier years still available, in the book currency.
    carried_losses: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, default=Decimal(0)
    )
    holder_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    trial_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trial_ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    paid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
