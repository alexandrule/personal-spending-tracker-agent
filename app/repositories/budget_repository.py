from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.categories import ExpenseCategory
from app.models.budget import Budget


class BudgetRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list(self) -> list[Budget]:
        statement = select(Budget).order_by(Budget.category.asc(), Budget.currency.asc())
        return list(self.db.scalars(statement).all())

    def get(self, budget_id: UUID) -> Budget | None:
        return self.db.get(Budget, budget_id)

    def find_by_category_currency(
        self,
        category: ExpenseCategory,
        currency: str,
    ) -> Budget | None:
        statement = select(Budget).where(
            Budget.category == category.value,
            Budget.currency == currency,
        )
        return self.db.scalars(statement).first()

    def add(self, budget: Budget) -> Budget:
        self.db.add(budget)
        self.db.commit()
        self.db.refresh(budget)
        return budget

    def commit(self, budget: Budget) -> Budget:
        self.db.commit()
        self.db.refresh(budget)
        return budget

    def delete(self, budget: Budget) -> None:
        self.db.delete(budget)
        self.db.commit()

