from fastapi.testclient import TestClient


def test_parse_expense_without_saving(client: TestClient) -> None:
    response = client.post(
        "/expenses/parse",
        json={"raw_text": "Spent 12.30 USD at Starbucks for coffee", "current_date": "2026-05-05"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["amount"] == "12.30"
    assert body["currency"] == "USD"
    assert body["category"] == "food"
    assert body["merchant"] == "Starbucks"
    assert body["date"] == "2026-05-05"

    list_response = client.get("/expenses")
    assert list_response.status_code == 200
    assert list_response.json()["total"] == 0


def test_parse_expense_returns_error_for_non_spending_text(client: TestClient) -> None:
    response = client.post(
        "/expenses/parse",
        json={"raw_text": "hello, how are you?", "current_date": "2026-05-05"},
    )

    assert response.status_code == 200
    assert response.json()["error"] == "No spending input provided"


def test_create_expense_parses_and_saves(client: TestClient) -> None:
    response = client.post(
        "/expenses",
        json={
            "raw_text": "Am cheltuit 45 lei pe mancare la pranz",
            "source": "cash",
            "current_date": "2026-05-05",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["amount"] == "45.00"
    assert body["currency"] == "RON"
    assert body["category"] == "food"
    assert body["date"] == "2026-05-05"
    assert body["source"] == "cash"
    assert body["raw_input"] == "Am cheltuit 45 lei pe mancare la pranz"


def test_create_expense_rejects_non_spending_text(client: TestClient) -> None:
    response = client.post(
        "/expenses",
        json={"raw_text": "not an expense", "source": "chat", "current_date": "2026-05-05"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "No spending input provided"


def test_list_expenses_filters_and_paginates(client: TestClient) -> None:
    rows = [
        {"raw_text": "Spent 10 EUR on coffee 2026-05-01", "source": "card"},
        {"raw_text": "Spent 15 EUR on bus 2026-05-02", "source": "cash"},
        {"raw_text": "Spent 20 EUR on coffee 2026-05-03", "source": "card"},
    ]
    for row in rows:
        response = client.post("/expenses", json=row)
        assert response.status_code == 201

    filtered = client.get(
        "/expenses",
        params={
            "date_from": "2026-05-01",
            "date_to": "2026-05-03",
            "category": "food",
            "source": "card",
            "limit": 1,
            "offset": 0,
        },
    )

    assert filtered.status_code == 200
    body = filtered.json()
    assert body["total"] == 2
    assert body["limit"] == 1
    assert body["offset"] == 0
    assert len(body["items"]) == 1
    assert body["items"][0]["category"] == "food"
    assert body["items"][0]["source"] == "card"


def test_get_and_delete_expense(client: TestClient) -> None:
    create_response = client.post(
        "/expenses",
        json={"raw_text": "Spent 9 EUR on coffee", "source": "chat", "current_date": "2026-05-05"},
    )
    assert create_response.status_code == 201
    expense_id = create_response.json()["id"]

    get_response = client.get(f"/expenses/{expense_id}")
    assert get_response.status_code == 200
    assert get_response.json()["id"] == expense_id

    delete_response = client.delete(f"/expenses/{expense_id}")
    assert delete_response.status_code == 204

    missing_response = client.get(f"/expenses/{expense_id}")
    assert missing_response.status_code == 404
