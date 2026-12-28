from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.security import get_api_key
from app.core.config import Settings
from app.main import app


@pytest.fixture()
def api_key(client: TestClient) -> Generator[str, None, None]:
    app.dependency_overrides[get_api_key] = lambda: "test-key"
    yield "test-key"
    app.dependency_overrides.pop(get_api_key, None)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/expenses"),
        ("POST", "/expenses"),
        ("POST", "/expenses/parse"),
        ("DELETE", "/expenses/00000000-0000-0000-0000-000000000000"),
        ("POST", "/chat"),
        ("POST", "/chat/expenses"),
        ("GET", "/budgets"),
        ("GET", "/summary/monthly?year=2026&month=5"),
        ("GET", "/insights?date_from=2026-05-01&date_to=2026-05-31"),
    ],
)
def test_protected_routes_reject_requests_without_api_key(
    client: TestClient,
    api_key: str,
    method: str,
    path: str,
) -> None:
    response = client.request(method, path)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing API key"}


def test_protected_routes_reject_wrong_api_key(client: TestClient, api_key: str) -> None:
    response = client.get("/expenses", headers={"Authorization": "Bearer wrong"})

    assert response.status_code == 401
    assert "test-key" not in response.text


def test_protected_routes_accept_bearer_token(client: TestClient, api_key: str) -> None:
    response = client.get("/expenses", headers={"Authorization": f"Bearer {api_key}"})

    assert response.status_code == 200


def test_protected_routes_accept_x_api_key_header(client: TestClient, api_key: str) -> None:
    response = client.get("/expenses", headers={"X-API-Key": api_key})

    assert response.status_code == 200


def test_health_stays_open_when_api_key_is_configured(client: TestClient, api_key: str) -> None:
    assert client.get("/health").status_code == 200


def test_routes_are_open_in_development_without_api_key(client: TestClient) -> None:
    assert client.get("/expenses").status_code == 200


def test_production_settings_require_api_key() -> None:
    with pytest.raises(ValidationError, match="API_KEY"):
        Settings(_env_file=None, app_env="production", api_key=None, telegram_bot_token=None)


def test_production_settings_require_telegram_secret_and_allowlist() -> None:
    with pytest.raises(ValidationError) as exc:
        Settings(
            _env_file=None,
            app_env="production",
            api_key="key",
            telegram_bot_token="token",
            telegram_webhook_secret=None,
            telegram_allowed_chat_ids="",
        )

    assert "TELEGRAM_WEBHOOK_SECRET" in str(exc.value)
    assert "TELEGRAM_ALLOWED_CHAT_IDS" in str(exc.value)


def test_production_settings_load_when_fully_configured() -> None:
    settings = Settings(
        _env_file=None,
        app_env="production",
        api_key="key",
        telegram_bot_token="token",
        telegram_webhook_secret="secret",
        telegram_allowed_chat_ids="12345, 67890",
    )

    assert settings.telegram_allowed_chat_ids == [12345, 67890]
