from datetime import date

from fastapi.testclient import TestClient

from tests.conftest import AddBudget, AddExpense


def test_chat_saves_romanian_expense(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "Am cheltuit 25 lei pe taxi ieri"})

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "expense_created"
    assert body["language"] == "ro"
    assert body["message"].startswith("Am salvat: 25.00 RON · transport · ")
    assert "anulează" in body["message"]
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
    assert body["message"] == (
        "Summary for 2026-05: 25.00 EUR across 2 transaction(s). "
        "Categories: food: 10.00 EUR, transport: 15.00 EUR. "
        "Top merchants: Metro: 15.00 EUR, Starbucks: 10.00 EUR."
    )
    assert body["data"]["total_amount"] == "25.00"
    assert body["data"]["transaction_count"] == 2


def test_chat_returns_romanian_monthly_summary_in_ron(
    client: TestClient,
    add_expense: AddExpense,
) -> None:
    add_expense("400.00", "transport", date(2026, 5, 6), currency="RON")

    response = client.post("/chat", json={"message": "rezumat mai 2026 lei"})

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "summary"
    assert body["language"] == "ro"
    assert body["message"] == (
        "Rezumat pentru 2026-05: 400.00 RON în 1 tranzacție/tranzacții. "
        "Categorii: transport: 400.00 RON."
    )
    assert body["data"]["total_amount"] == "400.00"
    assert body["data"]["currency"] == "RON"
    assert body["data"]["transaction_count"] == 1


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


def test_chat_reply_echoes_saved_expense_details(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "Spent 12.30 USD at Starbucks for coffee 2026-05-05"})

    assert response.status_code == 200
    assert response.json()["message"] == (
        "Saved: 12.30 USD · food · Starbucks · 2026-05-05. Reply 'undo' to remove it."
    )


def test_chat_undo_removes_latest_chat_expense(client: TestClient) -> None:
    client.post("/chat", json={"message": "Spent 10 EUR on coffee 2026-05-05"})

    response = client.post("/chat", json={"message": "undo"})

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "expense_deleted"
    assert body["message"] == "Removed: 10.00 EUR · food · 2026-05-05."
    assert client.get("/expenses").json()["total"] == 0


def test_chat_undo_in_romanian_with_nothing_to_undo(client: TestClient) -> None:
    response = client.post("/chat", json={"message": "anulează"})

    assert response.status_code == 200
    body = response.json()
    assert body["action"] == "nothing_to_undo"
    assert body["language"] == "ro"
    assert body["message"] == "Nu există nicio cheltuială de anulat."


def test_chat_undo_does_not_touch_non_chat_expenses(
    client: TestClient,
    add_expense: AddExpense,
) -> None:
    add_expense("10.00", "food", date(2026, 5, 1))

    response = client.post("/chat", json={"message": "undo"})

    assert response.json()["action"] == "nothing_to_undo"
    assert client.get("/expenses").json()["total"] == 1


def test_chat_parses_each_message_once(client: TestClient) -> None:
    from app.api.deps import get_expense_parser
    from app.main import app
    from app.services.expense_parser import DeterministicExpenseParser

    class CountingParser:
        def __init__(self) -> None:
            self.calls = 0

        async def parse(self, text: str, current_date: date | None = None):
            self.calls += 1
            return DeterministicExpenseParser().parse(text, current_date=current_date)

    parser = CountingParser()
    app.dependency_overrides[get_expense_parser] = lambda: parser
    try:
        response = client.post("/chat", json={"message": "Spent 10 EUR on coffee"})
    finally:
        app.dependency_overrides.pop(get_expense_parser, None)

    assert response.json()["action"] == "expense_created"
    assert parser.calls == 1
