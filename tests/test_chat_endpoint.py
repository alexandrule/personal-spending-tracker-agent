from datetime import date

from fastapi.testclient import TestClient

from tests.conftest import AddBudget, AddExpense


def test_chat_saves_romanian_expense(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "Am cheltuit 25 lei pe taxi ieri"})

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "expense_created"
    assert body["language"] == "ro"
    assert body["message"] == "Am salvat această cheltuială."
    assert body["data"]["expense"]["amount"] == "25.00"
    assert body["data"]["expense"]["currency"] == "RON"
    assert body["data"]["expense"]["category"] == "transport"
    assert body["data"]["expense"]["source"] == "chat"


def test_chat_returns_english_monthly_summary(
    client: TestClient,
    add_expense: AddExpense,
) -> None:
    add_expense("10.00", "food", date(2026, 5, 1), merchant="Starbucks")
    add_expense("15.00", "transport", date(2026, 5, 2), merchant="Metro")
    add_expense("20.00", "food", date(2026, 6, 1), merchant="Starbucks")

    response = client.post("/chat", json={"message": "summary May 2026"})

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "summary"
    assert body["language"] == "en"
    assert body["message"] == "Here is your spending summary."
    assert body["data"]["total_amount"] == "25.00"
    assert body["data"]["transaction_count"] == 2


def test_chat_returns_romanian_insights(
    client: TestClient,
    add_expense: AddExpense,
    add_budget: AddBudget,
) -> None:
    add_expense("20.00", "food", date(2026, 5, 1), merchant="Lidl")
    add_expense("25.00", "food", date(2026, 5, 2), merchant="Lidl")
    add_budget("food", "40.00")

    response = client.post(
        "/chat",
        json={"message": "analiza 2026-05-01 2026-05-07"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "insights"
    assert body["language"] == "ro"
    assert body["message"] == "Iată analiza cheltuielilor tale."
    assert body["data"]["recurring_merchants"] == [
        {"merchant": "Lidl", "transaction_count": 2, "total_amount": "45.00", "currency": "EUR"}
    ]
    assert body["data"]["budget_warnings"][0]["category"] == "food"
    assert body["data"]["budget_warnings"][0]["severity"] == "over_budget"


def test_chat_returns_helpful_romanian_fallback(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "salut, ce faci?"})

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "fallback"
    assert body["language"] == "ro"
    assert "Pot salva cheltuieli" in body["message"]
    assert body["data"] is None
