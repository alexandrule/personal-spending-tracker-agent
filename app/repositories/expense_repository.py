from datetime import date
from uuid import UUID

from sqlalchemy import Select, func, select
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
        statement = self._expense_statement(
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
        statement = self._count_statement(
            date_from=date_from,
            date_to=date_to,
            category=category,
            source=source,
        )
        return self.db.scalar(statement) or 0

    def get(self, expense_id: UUID) -> Expense | None:
        return self.db.get(Expense, expense_id)

    def latest(self, source: ExpenseSource | None = None) -> Expense | None:
        statement = select(Expense)
        if source is not None:
            statement = statement.where(Expense.source == source.value)
        statement = statement.order_by(Expense.created_at.desc()).limit(1)
        return self.db.scalars(statement).first()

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

    def _expense_statement(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
    ) -> Select[tuple[Expense]]:
        return self._apply_filters(
            select(Expense),
            date_from=date_from,
            date_to=date_to,
            category=category,
            source=source,
        )

    def _count_statement(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
    ) -> Select[tuple[int]]:
        return self._apply_filters(
            select(func.count()).select_from(Expense),
            date_from=date_from,
            date_to=date_to,
            category=category,
            source=source,
        )

    def _apply_filters(
        self,
        statement: Select,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
    ) -> Select:
        if date_from is not None:
            statement = statement.where(Expense.date >= date_from)
        if date_to is not None:
            statement = statement.where(Expense.date <= date_to)
        if category is not None:
            statement = statement.where(Expense.category == category.value)
        if source is not None:
            statement = statement.where(Expense.source == source.value)
        return statement
