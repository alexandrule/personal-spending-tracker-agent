from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_payment import PfaPayment


class PfaPaymentRepository:
    """Stars payments of ONE user."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def charge_exists(self, telegram_payment_charge_id: str) -> bool:
        """Only answers yes/no so a payment is never recorded twice; returns no data."""
        return (
            self.db.scalar(
                select(PfaPayment.id).where(
                    PfaPayment.telegram_payment_charge_id == telegram_payment_charge_id
                )
            )
            is not None
        )

    def add(
        self,
        user_id: UUID,
        telegram_payment_charge_id: str,
        stars_amount: int,
        paid_at: datetime,
        period_end: datetime,
    ) -> PfaPayment:
        payment = PfaPayment(
            user_id=user_id,
            telegram_payment_charge_id=telegram_payment_charge_id,
            stars_amount=stars_amount,
            paid_at=paid_at,
            period_end=period_end,
        )
        self.db.add(payment)
        self.db.flush()
        return payment

    def list_all(self, user_id: UUID) -> list[PfaPayment]:
        return list(
            self.db.scalars(
                select(PfaPayment).where(PfaPayment.user_id == user_id).order_by(PfaPayment.paid_at)
            )
        )
