import calendar
from datetime import date

from app.core.config import settings
from app.domain.categories import ExpenseCategory
from app.repositories.summary_repository import SummaryRepository
from app.schemas.summary import (
    CategorySummaryResponse,
    CategoryTotal,
    MerchantTotal,
    MonthlySummaryResponse,
)


class SummaryService:
    def __init__(self, repository: SummaryRepository) -> None:
        self.repository = repository

    def monthly_summary(
        self,
        year: int,
        month: int,
        currency: str | None = None,
    ) -> MonthlySummaryResponse:
        selected_currency = self._normalize_currency(currency)
        date_from = date(year, month, 1)
        date_to = date(year, month, calendar.monthrange(year, month)[1])

        return MonthlySummaryResponse(
            total_amount=self.repository.total_amount(date_from, date_to, selected_currency),
            currency=selected_currency,
            total_by_category=self._category_totals(date_from, date_to, selected_currency),
            transaction_count=self.repository.transaction_count(date_from, date_to, selected_currency),
            top_merchants=self._top_merchants(date_from, date_to, selected_currency),
        )

    def category_summary(
        self,
        date_from: date,
        date_to: date,
        currency: str | None = None,
    ) -> CategorySummaryResponse:
        selected_currency = self._normalize_currency(currency)
        return CategorySummaryResponse(
            currency=selected_currency,
            totals=self._category_totals(date_from, date_to, selected_currency),
        )

    def _category_totals(
        self,
        date_from: date,
        date_to: date,
        currency: str,
    ) -> list[CategoryTotal]:
        return [
            CategoryTotal(category=ExpenseCategory(category), total=total)
            for category, total in self.repository.totals_by_category(date_from, date_to, currency)
        ]

    def _top_merchants(
        self,
        date_from: date,
        date_to: date,
        currency: str,
    ) -> list[MerchantTotal]:
        return [
            MerchantTotal(merchant=merchant, total=total, transaction_count=count)
            for merchant, total, count in self.repository.top_merchants(date_from, date_to, currency)
        ]

    def _normalize_currency(self, currency: str | None) -> str:
        return (currency or settings.default_currency).upper()

