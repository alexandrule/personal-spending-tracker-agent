from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.expense import Expense


class SummaryRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def total_amount(self, date_from: date, date_to: date, currency: str) -> Decimal:
        statement = select(func.coalesce(func.sum(Expense.amount), 0)).where(
            Expense.date >= date_from,
            Expense.date <= date_to,
            Expense.currency == currency,
        )
        return self.db.scalar(statement) or Decimal("0.00")

    def transaction_count(self, date_from: date, date_to: date, currency: str) -> int:
        statement = select(func.count()).select_from(Expense).where(
            Expense.date >= date_from,
            Expense.date <= date_to,
            Expense.currency == currency,
        )
        return self.db.scalar(statement) or 0

    def totals_by_category(
        self,
        date_from: date,
        date_to: date,
        currency: str,
    ) -> list[tuple[str, Decimal]]:
        statement = (
            select(Expense.category, func.coalesce(func.sum(Expense.amount), 0))
            .where(
                Expense.date >= date_from,
                Expense.date <= date_to,
                Expense.currency == currency,
            )
            .group_by(Expense.category)
            .order_by(Expense.category)
        )
        return [(category, total) for category, total in self.db.execute(statement).all()]

    def top_merchants(
        self,
        date_from: date,
        date_to: date,
        currency: str,
        limit: int = 5,
    ) -> list[tuple[str, Decimal, int]]:
        statement = (
            select(
                Expense.merchant,
                func.coalesce(func.sum(Expense.amount), 0),
                func.count(),
            )
            .where(
                Expense.date >= date_from,
                Expense.date <= date_to,
                Expense.currency == currency,
                Expense.merchant.is_not(None),
            )
            .group_by(Expense.merchant)
            .order_by(func.coalesce(func.sum(Expense.amount), 0).desc(), func.count().desc())
            .limit(limit)
        )
        return [
            (merchant, total, count)
            for merchant, total, count in self.db.execute(statement).all()
            if merchant
        ]

