from datetime import date
from decimal import Decimal

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.models import Budget, CategoryRule, Expense


def test_expense_model_columns() -> None:
    columns = inspect(Expense).columns

    assert "id" in columns
    assert "amount" in columns
    assert "currency" in columns
    assert "category" in columns
    assert "merchant" in columns
    assert "date" in columns
    assert "description" in columns
    assert "source" in columns
    assert "raw_input" in columns
    assert "confidence" in columns
    assert "created_at" in columns
    assert "updated_at" in columns


def test_expense_model_defaults(db_session: Session) -> None:
    expense = Expense(
        amount=Decimal("10.00"),
        category="food",
        date=date.today(),
        description="Coffee",
    )

    db_session.add(expense)
    db_session.commit()
    db_session.refresh(expense)

    assert expense.currency == "EUR"
    assert expense.source == "chat"
    assert expense.created_at is not None
    assert expense.updated_at is not None


def test_category_rule_model(db_session: Session) -> None:
    rule = CategoryRule(pattern="kaufland", category="food", merchant="Kaufland")

    db_session.add(rule)
    db_session.commit()
    db_session.refresh(rule)

    assert rule.id is not None
    assert rule.pattern == "kaufland"
    assert rule.category == "food"
    assert rule.merchant == "Kaufland"
    assert rule.created_at is not None


def test_budget_model_defaults(db_session: Session) -> None:
    budget = Budget(category="transport", monthly_limit=Decimal("150.00"))

    db_session.add(budget)
    db_session.commit()
    db_session.refresh(budget)

    assert budget.id is not None
    assert budget.currency == "EUR"
    assert budget.monthly_limit == Decimal("150.00")
    assert budget.created_at is not None
    assert budget.updated_at is not None
