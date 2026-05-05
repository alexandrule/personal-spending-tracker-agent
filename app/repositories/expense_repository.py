from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.categories import ExpenseCategory
from app.models.expense import Expense


class ExpenseRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list(
        self,
        category: ExpenseCategory | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Expense]:
        statement = select(Expense).order_by(Expense.date.desc(), Expense.created_at.desc()).limit(limit).offset(offset)
        if category is not None:
            statement = statement.where(Expense.category == category.value)
        return list(self.db.scalars(statement).all())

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
