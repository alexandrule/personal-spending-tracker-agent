from datetime import date as DateType
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.domain.categories import ExpenseCategory


class UnusualSpendingInsight(BaseModel):
    expense_id: UUID
    amount: Decimal
    currency: str
    category: ExpenseCategory
    merchant: str | None
    date: DateType
    reason: str


class CategoryIncreaseInsight(BaseModel):
    category: ExpenseCategory
    current_total: Decimal
    previous_total: Decimal
    increase_amount: Decimal
    increase_percent: Decimal


class RecurringMerchantInsight(BaseModel):
    merchant: str
    transaction_count: int
    total_amount: Decimal
    currency: str


class BudgetWarningInsight(BaseModel):
    category: ExpenseCategory
    spent: Decimal
    monthly_limit: Decimal
    currency: str
    remaining: Decimal
    severity: str


class InsightsResponse(BaseModel):
    date_from: DateType
    date_to: DateType
    currency: str
    unusual_spending: list[UnusualSpendingInsight]
    category_increases: list[CategoryIncreaseInsight]
    recurring_merchants: list[RecurringMerchantInsight]
    budget_warnings: list[BudgetWarningInsight]

