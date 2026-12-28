from fastapi.testclient import TestClient


def test_chat_expense_accepts_romanian(client: TestClient) -> None:
    response = client.post(
        "/chat/expenses",
        json={"text": "Am cheltuit 45 lei pe mancare la pranz", "language_hint": "ro"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["extractor"] == "fake"
    assert body["expense"]["amount"] == "45.00"
    assert body["expense"]["currency"] == "RON"
    assert body["expense"]["category"] == "food"
    assert body["expense"]["source"] == "chat"
    assert body["expense"]["raw_input"] == "Am cheltuit 45 lei pe mancare la pranz"
    assert body["language"] == "ro"


def test_chat_expense_accepts_english(client: TestClient) -> None:
    response = client.post(
        "/chat/expenses",
        json={"text": "Spent 12.30 USD on bus transport"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["expense"]["amount"] == "12.30"
    assert body["expense"]["currency"] == "USD"
    assert body["expense"]["category"] == "transport"
    assert body["language"] == "en"


def test_chat_expense_defaults_currency_to_eur(client: TestClient) -> None:
    response = client.post(
        "/chat/expenses",
        json={"text": "Spent 7 on coffee"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["expense"]["amount"] == "7.00"
    assert body["expense"]["currency"] == "EUR"


def test_chat_expense_rejects_text_without_an_expense(client: TestClient) -> None:
    response = client.post("/chat/expenses", json={"text": "hello, how are you?"})

    assert response.status_code == 422
    assert response.json() == {"detail": "No spending input provided"}
    assert client.get("/expenses").json()["total"] == 0
