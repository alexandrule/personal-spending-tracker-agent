from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.budget import Budget
from app.models.expense import Expense


def add_expense(
    db_session: Session,
    amount: str,
    category: str,
    spent_on: date,
    merchant: str | None = None,
    currency: str = "EUR",
) -> None:
    db_session.add(
        Expense(
            amount=Decimal(amount),
            currency=currency,
            category=category,
            merchant=merchant,
            date=spent_on,
            description=f"{category} expense",
            source="card",
        )
    )
    db_session.commit()


def add_budget(db_session: Session, category: str, monthly_limit: str, currency: str = "EUR") -> None:
    db_session.add(
        Budget(
            category=category,
            monthly_limit=Decimal(monthly_limit),
            currency=currency,
        )
    )
    db_session.commit()


def test_insights_endpoint_returns_deterministic_insights(
    client: TestClient,
    db_session: Session,
) -> None:
    add_expense(db_session, "40.00", "food", date(2026, 4, 24), merchant="Old Cafe")
    add_expense(db_session, "20.00", "transport", date(2026, 4, 25), merchant="Metro")

    add_expense(db_session, "20.00", "food", date(2026, 5, 1), merchant="Starbucks")
    add_expense(db_session, "25.00", "food", date(2026, 5, 2), merchant="Starbucks")
    add_expense(db_session, "160.00", "food", date(2026, 5, 3), merchant="Fancy Restaurant")
    add_expense(db_session, "35.00", "transport", date(2026, 5, 4), merchant="Metro")
    add_expense(db_session, "40.00", "transport", date(2026, 5, 5), merchant="Metro")
    add_expense(db_session, "50.00", "health", date(2026, 5, 6), merchant="Pharmacy")
    add_expense(db_session, "999.00", "food", date(2026, 5, 6), merchant="Ignored", currency="USD")

    add_budget(db_session, "food", "180.00")
    add_budget(db_session, "transport", "100.00")

    response = client.get(
        "/insights",
        params={
            "date_from": "2026-05-01",
            "date_to": "2026-05-07",
            "currency": "EUR",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["date_from"] == "2026-05-01"
    assert body["date_to"] == "2026-05-07"
    assert body["currency"] == "EUR"

    assert len(body["unusual_spending"]) == 1
    assert body["unusual_spending"][0]["amount"] == "160.00"
    assert body["unusual_spending"][0]["category"] == "food"
    assert body["unusual_spending"][0]["merchant"] == "Fancy Restaurant"

    assert body["category_increases"] == [
        {
            "category": "food",
            "current_total": "205.00",
            "previous_total": "40.00",
            "increase_amount": "165.00",
            "increase_percent": "412.50",
        },
        {
            "category": "transport",
            "current_total": "75.00",
            "previous_total": "20.00",
            "increase_amount": "55.00",
            "increase_percent": "275.00",
        },
    ]

    assert body["recurring_merchants"] == [
        {"merchant": "Metro", "transaction_count": 2, "total_amount": "75.00", "currency": "EUR"},
        {"merchant": "Starbucks", "transaction_count": 2, "total_amount": "45.00", "currency": "EUR"},
    ]

    assert body["budget_warnings"] == [
        {
            "category": "food",
            "spent": "205.00",
            "monthly_limit": "180.00",
            "currency": "EUR",
            "remaining": "-25.00",
            "severity": "over_budget",
        }
    ]


def test_insights_endpoint_returns_empty_lists_without_expenses(client: TestClient) -> None:
    response = client.get(
        "/insights",
        params={"date_from": "2026-05-01", "date_to": "2026-05-07"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "date_from": "2026-05-01",
        "date_to": "2026-05-07",
        "currency": "EUR",
        "unusual_spending": [],
        "category_increases": [],
        "recurring_merchants": [],
        "budget_warnings": [],
    }
