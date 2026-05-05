from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.categories import ExpenseCategory
from app.domain.source import ExpenseSource
from app.models.expense import Expense


class ExpenseRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Expense]:
        statement = self._filtered_statement(
            date_from=date_from,
            date_to=date_to,
            category=category,
            source=source,
        )
        statement = statement.order_by(Expense.date.desc(), Expense.created_at.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(statement).all())

    def count(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
    ) -> int:
        statement = self._filtered_statement(
            date_from=date_from,
            date_to=date_to,
            category=category,
            source=source,
            count=True,
        )
        return self.db.scalar(statement) or 0

    def get(self, expense_id: UUID) -> Expense | None:
        return self.db.get(Expense, expense_id)

    def add(self, expense: Expense) -> Expense:
        self.db.add(expense)
        self.db.commit()
        self.db.refresh(expense)
        return expense

    def delete(self, expense: Expense) -> None:
        self.db.delete(expense)
        self.db.commit()

    def commit(self, expense: Expense) -> Expense:
        self.db.commit()
        self.db.refresh(expense)
        return expense

    def _filtered_statement(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
        count: bool = False,
    ):
        statement = select(func.count()).select_from(Expense) if count else select(Expense)
        if date_from is not None:
            statement = statement.where(Expense.date >= date_from)
        if date_to is not None:
            statement = statement.where(Expense.date <= date_to)
        if category is not None:
            statement = statement.where(Expense.category == category.value)
        if source is not None:
            statement = statement.where(Expense.source == source.value)
        return statement
