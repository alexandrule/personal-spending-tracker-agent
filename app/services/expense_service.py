from datetime import date
from uuid import UUID

from app.domain.categories import ExpenseCategory
from app.domain.source import ExpenseSource
from app.models.expense import Expense
from app.repositories.expense_repository import ExpenseRepository
from app.schemas.expense import ExpenseCreate, ExpenseUpdate
from app.schemas.parser import ExpenseParseResult
from app.services.expense_parser import AsyncExpenseParser


class ExpenseService:
    def __init__(self, repository: ExpenseRepository) -> None:
        self.repository = repository

    def list_expenses(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Expense]:
        return self.repository.list(
            date_from=date_from,
            date_to=date_to,
            category=category,
            source=source,
            limit=limit,
            offset=offset,
        )

    def count_expenses(
        self,
        date_from: date | None = None,
        date_to: date | None = None,
        category: ExpenseCategory | None = None,
        source: ExpenseSource | None = None,
    ) -> int:
        return self.repository.count(
            date_from=date_from,
            date_to=date_to,
            category=category,
            source=source,
        )

    def get_expense(self, expense_id: UUID) -> Expense | None:
        return self.repository.get(expense_id)

    def create_expense(self, payload: ExpenseCreate) -> Expense:
        expense = Expense(**payload.model_dump(mode="python"))
        return self.repository.add(expense)

    async def parse_expense(
        self,
        raw_text: str,
        parser: AsyncExpenseParser,
        current_date: date | None = None,
    ) -> ExpenseParseResult:
        return await parser.parse(raw_text, current_date=current_date)

    async def create_expense_from_raw_text(
        self,
        raw_text: str,
        source: ExpenseSource,
        parser: AsyncExpenseParser,
        current_date: date | None = None,
    ) -> Expense:
        result = await self.parse_expense(
            raw_text=raw_text,
            parser=parser,
            current_date=current_date,
        )
        return self.create_expense_from_parse_result(result, raw_text=raw_text, source=source)

    def create_expense_from_parse_result(
        self,
        result: ExpenseParseResult,
        raw_text: str,
        source: ExpenseSource,
    ) -> Expense:
        if result.error is not None:
            raise ValueError(result.error)

        expense = ExpenseCreate(
            amount=result.amount,
            currency=result.currency,
            category=result.category,
            merchant=result.merchant,
            date=result.date,
            description=result.description,
            source=source,
            raw_input=raw_text,
            confidence=result.confidence,
        )
        return self.create_expense(expense)

    def update_expense(self, expense_id: UUID, payload: ExpenseUpdate) -> Expense | None:
        expense = self.repository.get(expense_id)
        if expense is None:
            return None

        for key, value in payload.model_dump(exclude_unset=True, mode="python").items():
            setattr(expense, key, value)
        return self.repository.commit(expense)

    def delete_latest_expense(self, source: ExpenseSource | None = None) -> Expense | None:
        """Delete and return the most recently created expense, if any."""
        expense = self.repository.latest(source=source)
        if expense is None:
            return None
        self.repository.delete(expense)
        return expense

    def delete_expense(self, expense_id: UUID) -> bool:
        expense = self.repository.get(expense_id)
        if expense is None:
            return False
        self.repository.delete(expense)
        return True
