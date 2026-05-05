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
    assert body["expense"]["currency"] == "MDL"
    assert body["expense"]["category"] == "food"
    assert body["expense"]["language"] == "ro"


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
    assert body["expense"]["language"] == "en"

