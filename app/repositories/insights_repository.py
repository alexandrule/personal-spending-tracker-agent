from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.budget import Budget
from app.models.expense import Expense


class InsightsRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def expenses_between(self, date_from: date, date_to: date, currency: str) -> list[Expense]:
        statement = (
            select(Expense)
            .where(
                Expense.date >= date_from,
                Expense.date <= date_to,
                Expense.currency == currency,
            )
            .order_by(Expense.date.asc(), Expense.created_at.asc())
        )
        return list(self.db.scalars(statement).all())

    def budgets_for_currency(self, currency: str) -> list[Budget]:
        statement = select(Budget).where(Budget.currency == currency)
        return list(self.db.scalars(statement).all())

