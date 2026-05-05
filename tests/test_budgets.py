from fastapi.testclient import TestClient


def test_create_and_list_budgets(client: TestClient) -> None:
    response = client.post(
        "/budgets",
        json={"category": "food", "monthly_limit": "300.00", "currency": "eur"},
    )

    assert response.status_code == 201
    created = response.json()
    assert created["category"] == "food"
    assert created["monthly_limit"] == "300.00"
    assert created["currency"] == "EUR"

    list_response = client.get("/budgets")

    assert list_response.status_code == 200
    assert list_response.json() == [created]


def test_budget_rejects_duplicate_category_and_currency(client: TestClient) -> None:
    first = client.post(
        "/budgets",
        json={"category": "food", "monthly_limit": "300.00", "currency": "EUR"},
    )
    assert first.status_code == 201

    duplicate = client.post(
        "/budgets",
        json={"category": "food", "monthly_limit": "400.00", "currency": "EUR"},
    )

    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Budget already exists for this category and currency"


def test_budget_allows_same_category_in_different_currency(client: TestClient) -> None:
    eur = client.post(
        "/budgets",
        json={"category": "transport", "monthly_limit": "100.00", "currency": "EUR"},
    )
    usd = client.post(
        "/budgets",
        json={"category": "transport", "monthly_limit": "120.00", "currency": "USD"},
    )

    assert eur.status_code == 201
    assert usd.status_code == 201


def test_update_budget(client: TestClient) -> None:
    create = client.post(
        "/budgets",
        json={"category": "health", "monthly_limit": "80.00", "currency": "EUR"},
    )
    budget_id = create.json()["id"]

    update = client.put(
        f"/budgets/{budget_id}",
        json={"category": "health", "monthly_limit": "125.00", "currency": "EUR"},
    )

    assert update.status_code == 200
    assert update.json()["monthly_limit"] == "125.00"


def test_update_budget_rejects_duplicate_target(client: TestClient) -> None:
    food = client.post(
        "/budgets",
        json={"category": "food", "monthly_limit": "300.00", "currency": "EUR"},
    )
    transport = client.post(
        "/budgets",
        json={"category": "transport", "monthly_limit": "100.00", "currency": "EUR"},
    )
    assert food.status_code == 201
    assert transport.status_code == 201

    response = client.put(
        f"/budgets/{transport.json()['id']}",
        json={"category": "food", "monthly_limit": "100.00", "currency": "EUR"},
    )

    assert response.status_code == 409


def test_delete_budget(client: TestClient) -> None:
    create = client.post(
        "/budgets",
        json={"category": "shopping", "monthly_limit": "150.00", "currency": "EUR"},
    )
    budget_id = create.json()["id"]

    delete = client.delete(f"/budgets/{budget_id}")
    assert delete.status_code == 204

    list_response = client.get("/budgets")
    assert list_response.status_code == 200
    assert list_response.json() == []


def test_budget_monthly_limit_must_be_positive(client: TestClient) -> None:
    response = client.post(
        "/budgets",
        json={"category": "food", "monthly_limit": "0.00", "currency": "EUR"},
    )

    assert response.status_code == 422

