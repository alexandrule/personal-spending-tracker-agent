from fastapi.testclient import TestClient


def create_expense(client: TestClient, raw_text: str, source: str = "card") -> None:
    response = client.post("/expenses", json={"raw_text": raw_text, "source": source})
    assert response.status_code == 201


def test_monthly_summary(client: TestClient) -> None:
    create_expense(client, "Spent 10 EUR at Starbucks for coffee 2026-05-01")
    create_expense(client, "Spent 15 EUR at Starbucks for lunch 2026-05-02")
    create_expense(client, "Spent 7 EUR on bus 2026-05-03", source="cash")
    create_expense(client, "Spent 99 EUR on coffee 2026-06-01")
    create_expense(client, "Spent 100 RON on coffee 2026-05-01")

    response = client.get("/summary/monthly", params={"year": 2026, "month": 5, "currency": "EUR"})

    assert response.status_code == 200
    body = response.json()
    assert body["total_amount"] == "32.00"
    assert body["currency"] == "EUR"
    assert body["transaction_count"] == 3
    assert body["total_by_category"] == [
        {"category": "food", "total": "25.00"},
        {"category": "transport", "total": "7.00"},
    ]
    assert body["top_merchants"] == [
        {"merchant": "Starbucks", "total": "25.00", "transaction_count": 2}
    ]


def test_monthly_summary_defaults_to_eur(client: TestClient) -> None:
    create_expense(client, "Spent 11 EUR on coffee 2026-05-01")
    create_expense(client, "Spent 40 USD on coffee 2026-05-01")

    response = client.get("/summary/monthly", params={"year": 2026, "month": 5})

    assert response.status_code == 200
    body = response.json()
    assert body["currency"] == "EUR"
    assert body["total_amount"] == "11.00"
    assert body["transaction_count"] == 1


def test_category_summary(client: TestClient) -> None:
    create_expense(client, "Spent 10 EUR on coffee 2026-05-01")
    create_expense(client, "Spent 5 EUR on lunch 2026-05-03")
    create_expense(client, "Spent 7 EUR on bus 2026-05-04")
    create_expense(client, "Spent 20 EUR on rent 2026-05-09")

    response = client.get(
        "/summary/category",
        params={
            "date_from": "2026-05-01",
            "date_to": "2026-05-05",
            "currency": "EUR",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "currency": "EUR",
        "totals": [
            {"category": "food", "total": "15.00"},
            {"category": "transport", "total": "7.00"},
        ],
    }

