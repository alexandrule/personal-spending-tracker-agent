from uuid import UUID

from app.domain.categories import ExpenseCategory
from app.models.expense import Expense
from app.repositories.expense_repository import ExpenseRepository
from app.schemas.expense import ExpenseCreate, ExpenseUpdate


class ExpenseService:
    def __init__(self, repository: ExpenseRepository) -> None:
        self.repository = repository

    def list_expenses(
        self,
        category: ExpenseCategory | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Expense]:
        return self.repository.list(category=category, limit=limit, offset=offset)

    def get_expense(self, expense_id: UUID) -> Expense | None:
        return self.repository.get(expense_id)

    def create_expense(self, payload: ExpenseCreate) -> Expense:
        expense = Expense(**payload.model_dump(mode="python"))
        return self.repository.add(expense)

    def update_expense(self, expense_id: UUID, payload: ExpenseUpdate) -> Expense | None:
        expense = self.repository.get(expense_id)
        if expense is None:
            return None

        for key, value in payload.model_dump(exclude_unset=True, mode="python").items():
            setattr(expense, key, value)
        return self.repository.commit(expense)

    def delete_expense(self, expense_id: UUID) -> bool:
        expense = self.repository.get(expense_id)
        if expense is None:
            return False
        self.repository.delete(expense)
        return True

