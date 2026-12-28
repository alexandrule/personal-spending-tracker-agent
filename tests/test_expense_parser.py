from datetime import date
from decimal import Decimal

import pytest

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


@pytest.mark.parametrize(
    (
        "raw_text",
        "expected_amount",
        "expected_currency",
        "expected_category",
        "expected_merchant",
        "expected_date",
    ),
    [
        (
            "Am cheltuit 25 lei pe taxi ieri",
            Decimal("25.00"),
            "RON",
            ExpenseCategory.TRANSPORT,
            None,
            date(2026, 5, 4),
        ),
        (
            "10 euro pe cafea",
            Decimal("10.00"),
            "EUR",
            ExpenseCategory.FOOD,
            None,
            date(2026, 5, 5),
        ),
        (
            "Am dat 50 lei pe benzină",
            Decimal("50.00"),
            "RON",
            ExpenseCategory.TRANSPORT,
            None,
            date(2026, 5, 5),
        ),
        (
            "Lidl 120 lei azi",
            Decimal("120.00"),
            "RON",
            ExpenseCategory.FOOD,
            "Lidl",
            date(2026, 5, 5),
        ),
        (
            "ieri am plătit 35 EUR la restaurant",
            Decimal("35.00"),
            "EUR",
            ExpenseCategory.FOOD,
            "restaurant",
            date(2026, 5, 4),
        ),
        (
            "Uber 20 lei ieri",
            Decimal("20.00"),
            "RON",
            ExpenseCategory.TRANSPORT,
            "Uber",
            date(2026, 5, 4),
        ),
    ],
)
def test_parser_supports_romanian_and_mixed_language_inputs(
    raw_text: str,
    expected_amount: Decimal,
    expected_currency: str,
    expected_category: ExpenseCategory,
    expected_merchant: str | None,
    expected_date: date,
) -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse(raw_text, current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.amount == expected_amount
    assert result.currency == expected_currency
    assert result.category == expected_category
    assert result.merchant == expected_merchant
    assert result.date == expected_date


def test_parser_returns_error_for_romanian_non_spending_input() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("salut, ce faci?", current_date=date(2026, 5, 5))

    assert result.error == "No spending input provided"
    assert result.amount is None
    assert result.currency is None
    assert result.category is None


@pytest.mark.parametrize(
    ("raw_text", "expected_amount", "expected_currency"),
    [
        ("Am cumparat 2 cafele cu 30 lei", Decimal("30.00"), "RON"),
        ("bought 3 beers for 12 eur", Decimal("12.00"), "EUR"),
        ("paid 1,250.50 eur rent", Decimal("1250.50"), "EUR"),
        ("am platit 1.250,50 lei chirie", Decimal("1250.50"), "RON"),
        ("05.05.2026 taxi 25 lei", Decimal("25.00"), "RON"),
        ("taxi 2026-05-05 25 lei", Decimal("25.00"), "RON"),
        ("taxi 25lei", Decimal("25.00"), "RON"),
        ("coffee $10", Decimal("10.00"), "USD"),
        ("coffee 10€", Decimal("10.00"), "EUR"),
        ("cafea 7,5 euro", Decimal("7.50"), "EUR"),
        ("3 beri la bar 120 mdl", Decimal("120.00"), "MDL"),
    ],
)
def test_parser_picks_the_amount_next_to_the_currency(
    raw_text: str,
    expected_amount: Decimal,
    expected_currency: str,
) -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse(raw_text, current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.amount == expected_amount
    assert result.currency == expected_currency


def test_parser_reads_date_without_treating_it_as_amount() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("03.05.2026 taxi 25 lei", current_date=date(2026, 5, 5))

    assert result.amount == Decimal("25.00")
    assert result.date == date(2026, 5, 3)


def test_parser_does_not_include_amount_in_merchant() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("3 beri la bar 120 mdl", current_date=date(2026, 5, 5))

    assert result.merchant == "bar"


def test_parser_lowers_confidence_when_amount_is_ambiguous() -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse("bought 2 tickets 15 cinema", current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.confidence == Decimal("0.500")


@pytest.mark.parametrize("raw_text", ["0 lei taxi", "taxi 99999999999999 lei"])
def test_parser_rejects_amounts_that_cannot_be_stored(raw_text: str) -> None:
    parser = DeterministicExpenseParser()

    result = parser.parse(raw_text, current_date=date(2026, 5, 5))

    assert result.error == "No spending input provided"


@pytest.mark.asyncio
async def test_hybrid_parser_rejects_incomplete_llm_output() -> None:
    from app.services.expense_parser import HybridExpenseParser

    class IncompleteLLM:
        async def chat(self, messages: list[dict], temperature: float = 0) -> str:
            return ""

        async def parse_expense(self, raw_text: str, current_date: date) -> dict:
            return {"amount": 5}

    parser = HybridExpenseParser(DeterministicExpenseParser(), llm_client=IncompleteLLM())

    result = await parser.parse("ceva 5", current_date=date(2026, 5, 5))

    assert result.error is not None
    assert result.amount is None


@pytest.mark.asyncio
async def test_hybrid_parser_fills_safe_defaults_in_llm_output() -> None:
    from app.services.expense_parser import HybridExpenseParser

    class PartialLLM:
        async def chat(self, messages: list[dict], temperature: float = 0) -> str:
            return ""

        async def parse_expense(self, raw_text: str, current_date: date) -> dict:
            return {"amount": 5, "category": "food", "date": "2026-05-05"}

    parser = HybridExpenseParser(DeterministicExpenseParser(), llm_client=PartialLLM())

    result = await parser.parse("ceva 5", current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.currency == "EUR"
    assert result.description == "ceva 5"
