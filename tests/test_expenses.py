from datetime import datetime, timezone

from fastapi.testclient import TestClient


def test_create_and_list_expense(client: TestClient) -> None:
    payload = {
        "amount": "42.50",
        "currency": "mdl",
        "category": "food",
        "description": "Lunch",
        "spent_at": datetime.now(timezone.utc).isoformat(),
        "language": "en",
    }

    create_response = client.post("/expenses", json=payload)
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["amount"] == "42.50"
    assert created["currency"] == "MDL"
    assert created["category"] == "food"

    list_response = client.get("/expenses")
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1


def test_create_expense_rejects_unknown_category(client: TestClient) -> None:
    payload = {
        "amount": "42.50",
        "currency": "MDL",
        "category": "travel",
        "description": "Train",
        "spent_at": datetime.now(timezone.utc).isoformat(),
    }

    response = client.post("/expenses", json=payload)

    assert response.status_code == 422

