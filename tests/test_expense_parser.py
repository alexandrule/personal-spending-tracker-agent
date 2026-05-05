from datetime import date
from decimal import Decimal

from app.domain.categories import ExpenseCategory
from app.services.expense_parser import DeterministicExpenseParser


def test_parser_supports_romanian_lei_as_ron() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("Am cheltuit 45 lei pe mancare la pranz", current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.amount == 45
    assert result.currency == "RON"
    assert result.category == ExpenseCategory.FOOD
    assert result.date == date(2026, 5, 5)
    assert result.description == "Am cheltuit 45 lei pe mancare la pranz"


def test_parser_respects_explicit_mdl() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("Am platit 30 MDL pentru taxi", current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.currency == "MDL"
    assert result.category == ExpenseCategory.TRANSPORT


def test_parser_supports_english_and_merchant() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("Spent 12.30 USD at Starbucks for coffee", current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.amount == Decimal("12.30")
    assert result.currency == "USD"
    assert result.category == ExpenseCategory.FOOD
    assert result.merchant == "Starbucks"


def test_parser_defaults_currency_to_eur_and_date_to_current_date() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("Spent 7 on coffee", current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.currency == "EUR"
    assert result.date == date(2026, 5, 5)


def test_parser_supports_relative_and_explicit_dates() -> None:
    parser = DeterministicExpenseParser()

    yesterday = parser.parse("Spent 7 on coffee yesterday", current_date=date(2026, 5, 5))
    explicit = parser.parse("Spent 7 on coffee 2026-04-30", current_date=date(2026, 5, 5))

    assert yesterday.date == date(2026, 5, 4)
    assert explicit.date == date(2026, 4, 30)


def test_parser_returns_error_when_no_spending_input_detected() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("hello, how are you?", current_date=date(2026, 5, 5))

    assert result.error == "No spending input provided"
    assert result.amount is None
    assert result.category is None
