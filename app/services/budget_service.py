from uuid import UUID

from app.models.budget import Budget
from app.repositories.budget_repository import BudgetRepository
from app.schemas.budget import BudgetCreate, BudgetUpdate


class DuplicateBudgetError(ValueError):
    pass


class BudgetService:
    def __init__(self, repository: BudgetRepository) -> None:
        self.repository = repository

    def list_budgets(self) -> list[Budget]:
        return self.repository.list()

    def create_budget(self, payload: BudgetCreate) -> Budget:
        existing = self.repository.find_by_category_currency(payload.category, payload.currency)
        if existing is not None:
            raise DuplicateBudgetError("Budget already exists for this category and currency")

        budget = Budget(**payload.model_dump(mode="python"))
        return self.repository.add(budget)

    def update_budget(self, budget_id: UUID, payload: BudgetUpdate) -> Budget | None:
        budget = self.repository.get(budget_id)
        if budget is None:
            return None

        next_category = payload.category or budget.category
        next_currency = payload.currency or budget.currency
        existing = self.repository.find_by_category_currency(next_category, next_currency)
        if existing is not None and existing.id != budget.id:
            raise DuplicateBudgetError("Budget already exists for this category and currency")

        for key, value in payload.model_dump(exclude_unset=True, mode="python").items():
            setattr(budget, key, value)
        return self.repository.commit(budget)

    def delete_budget(self, budget_id: UUID) -> bool:
        budget = self.repository.get(budget_id)
        if budget is None:
            return False
        self.repository.delete(budget)
        return True

