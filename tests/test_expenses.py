from datetime import date

from fastapi.testclient import TestClient


def test_create_and_list_expense(client: TestClient) -> None:
    payload = {
        "amount": "42.50",
        "currency": "mdl",
        "category": "food",
        "description": "Lunch",
        "date": date.today().isoformat(),
        "source": "cash",
    }

    create_response = client.post("/expenses", json=payload)
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["amount"] == "42.50"
    assert created["currency"] == "MDL"
    assert created["category"] == "food"
    assert created["source"] == "cash"

    list_response = client.get("/expenses")
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1


def test_create_expense_rejects_unknown_category(client: TestClient) -> None:
    payload = {
        "amount": "42.50",
        "currency": "MDL",
        "category": "travel",
        "description": "Train",
        "date": date.today().isoformat(),
    }

    response = client.post("/expenses", json=payload)

    assert response.status_code == 422
