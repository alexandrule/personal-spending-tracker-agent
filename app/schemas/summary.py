from decimal import Decimal

from pydantic import BaseModel

from app.domain.categories import ExpenseCategory


class CategoryTotal(BaseModel):
    category: ExpenseCategory
    total: Decimal


class MerchantTotal(BaseModel):
    merchant: str
    total: Decimal
    transaction_count: int


class MonthlySummaryResponse(BaseModel):
    total_amount: Decimal
    currency: str
    total_by_category: list[CategoryTotal]
    transaction_count: int
    top_merchants: list[MerchantTotal]


class CategorySummaryResponse(BaseModel):
    currency: str
    totals: list[CategoryTotal]

