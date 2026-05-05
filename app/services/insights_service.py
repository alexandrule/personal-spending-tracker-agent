from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.core.config import settings
from app.domain.categories import ExpenseCategory
from app.models.expense import Expense
from app.repositories.insights_repository import InsightsRepository
from app.schemas.insights import (
    BudgetWarningInsight,
    CategoryIncreaseInsight,
    InsightsResponse,
    RecurringMerchantInsight,
    UnusualSpendingInsight,
)


class InsightsService:
    def __init__(self, repository: InsightsRepository) -> None:
        self.repository = repository

    def get_insights(
        self,
        date_from: date,
        date_to: date,
        currency: str | None = None,
    ) -> InsightsResponse:
        selected_currency = (currency or settings.default_currency).upper()
        current_expenses = self.repository.expenses_between(date_from, date_to, selected_currency)
        previous_from, previous_to = self._previous_period(date_from, date_to)
        previous_expenses = self.repository.expenses_between(previous_from, previous_to, selected_currency)

        return InsightsResponse(
            date_from=date_from,
            date_to=date_to,
            currency=selected_currency,
            unusual_spending=self._unusual_spending(current_expenses),
            category_increases=self._category_increases(current_expenses, previous_expenses),
            recurring_merchants=self._recurring_merchants(current_expenses, selected_currency),
            budget_warnings=self._budget_warnings(current_expenses, selected_currency),
        )

    def _previous_period(self, date_from: date, date_to: date) -> tuple[date, date]:
        period_days = (date_to - date_from).days + 1
        previous_to = date_from - timedelta(days=1)
        previous_from = previous_to - timedelta(days=period_days - 1)
        return previous_from, previous_to

    def _unusual_spending(self, expenses: list[Expense]) -> list[UnusualSpendingInsight]:
        by_category: dict[str, list[Expense]] = defaultdict(list)
        for expense in expenses:
            by_category[expense.category].append(expense)

        insights: list[UnusualSpendingInsight] = []
        for category_expenses in by_category.values():
            if len(category_expenses) < 2:
                continue
            average = sum((expense.amount for expense in category_expenses), Decimal("0.00")) / len(
                category_expenses
            )
            threshold = average * Decimal("2")
            for expense in category_expenses:
                if expense.amount >= threshold:
                    insights.append(
                        UnusualSpendingInsight(
                            expense_id=expense.id,
                            amount=expense.amount,
                            currency=expense.currency,
                            category=ExpenseCategory(expense.category),
                            merchant=expense.merchant,
                            date=expense.date,
                            reason=f"Amount is at least 2x the category average of {average:.2f}",
                        )
                    )

        return sorted(insights, key=lambda insight: insight.amount, reverse=True)

    def _category_increases(
        self,
        current_expenses: list[Expense],
        previous_expenses: list[Expense],
    ) -> list[CategoryIncreaseInsight]:
        current_totals = self._totals_by_category(current_expenses)
        previous_totals = self._totals_by_category(previous_expenses)
        insights: list[CategoryIncreaseInsight] = []

        for category, current_total in current_totals.items():
            previous_total = previous_totals.get(category, Decimal("0.00"))
            if previous_total <= 0 or current_total <= previous_total:
                continue
            increase_amount = current_total - previous_total
            increase_percent = (increase_amount / previous_total * Decimal("100")).quantize(Decimal("0.01"))
            insights.append(
                CategoryIncreaseInsight(
                    category=ExpenseCategory(category),
                    current_total=current_total,
                    previous_total=previous_total,
                    increase_amount=increase_amount,
                    increase_percent=increase_percent,
                )
            )

        return sorted(insights, key=lambda insight: insight.increase_amount, reverse=True)

    def _recurring_merchants(
        self,
        expenses: list[Expense],
        currency: str,
    ) -> list[RecurringMerchantInsight]:
        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        counts: dict[str, int] = defaultdict(int)
        for expense in expenses:
            if not expense.merchant:
                continue
            totals[expense.merchant] += expense.amount
            counts[expense.merchant] += 1

        insights = [
            RecurringMerchantInsight(
                merchant=merchant,
                transaction_count=counts[merchant],
                total_amount=total,
                currency=currency,
            )
            for merchant, total in totals.items()
            if counts[merchant] >= 2
        ]
        return sorted(insights, key=lambda insight: insight.total_amount, reverse=True)

    def _budget_warnings(
        self,
        expenses: list[Expense],
        currency: str,
    ) -> list[BudgetWarningInsight]:
        totals = self._totals_by_category(expenses)
        warnings: list[BudgetWarningInsight] = []
        for budget in self.repository.budgets_for_currency(currency):
            spent = totals.get(budget.category, Decimal("0.00"))
            if spent < budget.monthly_limit * Decimal("0.8"):
                continue
            remaining = budget.monthly_limit - spent
            warnings.append(
                BudgetWarningInsight(
                    category=ExpenseCategory(budget.category),
                    spent=spent,
                    monthly_limit=budget.monthly_limit,
                    currency=budget.currency,
                    remaining=remaining,
                    severity="over_budget" if remaining < 0 else "approaching_limit",
                )
            )

        return sorted(warnings, key=lambda warning: warning.remaining)

    def _totals_by_category(self, expenses: list[Expense]) -> dict[str, Decimal]:
        totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for expense in expenses:
            totals[expense.category] += expense.amount
        return dict(totals)

