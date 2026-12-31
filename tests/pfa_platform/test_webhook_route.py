from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    get_pfa_bot_token,
    get_pfa_checkout,
    get_pfa_core,
    get_pfa_rate_limiter,
    get_pfa_storage,
    get_pfa_telegram_client,
    get_pfa_webhook_secret,
)
from app.core.config import Settings
from app.main import app
from app.models.pfa_record import PfaRecord
from app.models.pfa_telegram_update import PfaTelegramUpdate
from app.models.telegram_update import TelegramUpdate
from app.services.pfa.billing import StarsCheckout
from app.services.pfa.rate_limit import ChatRateLimiter
from app.services.pfa.storage import DocumentStorage
from tests.pfa_platform.conftest import FakeTelegram, make_core

URL = "/pfa/telegram/webhook"
SECRET = {"X-Telegram-Bot-Api-Secret-Token": "pfa-secret"}


@pytest.fixture()
def telegram(client: TestClient, tmp_path: Path) -> Generator[FakeTelegram, None, None]:
    fake = FakeTelegram()
    limiter = ChatRateLimiter(per_minute=10_000)
    checkout = StarsCheckout(price_stars=600)
    app.dependency_overrides[get_pfa_bot_token] = lambda: "123456:TEST-token"
    app.dependency_overrides[get_pfa_webhook_secret] = lambda: "pfa-secret"
    app.dependency_overrides[get_pfa_telegram_client] = lambda: fake
    core = make_core()
    app.dependency_overrides[get_pfa_core] = lambda: core
    app.dependency_overrides[get_pfa_storage] = lambda: DocumentStorage(tmp_path / "pfa")
    app.dependency_overrides[get_pfa_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_pfa_checkout] = lambda: checkout
    yield fake


def message(update_id: int, text: str, chat_id: int = 1001) -> dict:
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "chat": {"id": chat_id, "type": "private"},
            "from": {"id": chat_id, "first_name": "Ana", "language_code": "ro"},
            "text": text,
        },
    }


def tap(update_id: int, data: str, chat_id: int = 1001) -> dict:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"cb{update_id}",
            "from": {"id": chat_id, "language_code": "ro"},
            "message": {"message_id": 1, "chat": {"id": chat_id, "type": "private"}},
            "data": data,
        },
    }


def test_route_answers_404_while_the_public_bot_has_no_token(client: TestClient) -> None:
    app.dependency_overrides[get_pfa_bot_token] = lambda: None
    app.dependency_overrides[get_pfa_webhook_secret] = lambda: None
    response = client.post(URL, json=message(1, "/start"))
    assert response.status_code == 404


def test_route_requires_the_pfa_webhook_secret(client: TestClient, telegram: FakeTelegram) -> None:
    assert client.post(URL, json=message(1, "/start")).status_code == 403
    wrong = {"X-Telegram-Bot-Api-Secret-Token": "secret"}
    assert client.post(URL, json=message(1, "/start"), headers=wrong).status_code == 403
    assert telegram.calls == []
    response = client.post(URL, json=message(1, "/start"), headers=SECRET)
    assert response.status_code == 200
    assert response.json() == {"ok": True, "ignored": False, "action": "onboarding"}
    assert "1/3" in telegram.last_text()


def test_route_drives_the_whole_flow_and_stays_apart_from_the_private_tracker(
    client: TestClient, telegram: FakeTelegram, db_session: Session
) -> None:
    updates = [
        message(1, "/start"),
        tap(2, "ob:regime:sistem_real"),
        tap(3, "ob:vat:0"),
        tap(4, "ob:insurance:0"),
        message(5, "laptop 4200 factura 1234"),
    ]
    for update in updates:
        assert client.post(URL, json=update, headers=SECRET).status_code == 200
    assert telegram.last_text().startswith("Trecut în registru: 4.200,00 lei")
    assert client.post(URL, json=updates[-1], headers=SECRET).json()["action"] == "duplicate"
    assert db_session.scalar(select(func.count()).select_from(PfaRecord)) == 1
    assert db_session.scalar(select(func.count()).select_from(PfaTelegramUpdate)) == 5
    # The owner's tracker keeps its own idempotency table and expenses; nothing went there.
    assert db_session.scalar(select(func.count()).select_from(TelegramUpdate)) == 0
    assert client.get("/expenses").json()["items"] == []


def test_route_returns_500_before_anything_is_saved_so_telegram_retries(
    client: TestClient, telegram: FakeTelegram, db_session: Session
) -> None:
    for update in (
        message(1, "/start"),
        tap(2, "ob:regime:sistem_real"),
        tap(3, "ob:vat:0"),
        tap(4, "ob:insurance:0"),
    ):
        client.post(URL, json=update, headers=SECRET)
    failed = client.post(URL, json=message(5, "boom 10"), headers=SECRET)
    assert failed.status_code == 500
    assert failed.json() == {"detail": "Update could not be processed"}
    retried = client.post(URL, json=message(5, "laptop 10"), headers=SECRET)
    assert retried.json()["action"] == "saved"


def test_production_requires_the_pfa_secret_when_the_pfa_token_is_set() -> None:
    base = {"app_env": "production", "api_key": "k", "_env_file": None}
    Settings(**base)  # the public bot is optional
    with pytest.raises(ValueError, match="PFA_TELEGRAM_WEBHOOK_SECRET"):
        Settings(**base, pfa_telegram_bot_token="123:abc")
    with pytest.raises(ValueError, match="PFA_TELEGRAM_WEBHOOK_SECRET"):
        Settings(**base, pfa_telegram_bot_token="123:abc", pfa_telegram_webhook_secret="  ")
    settings = Settings(
        **base, pfa_telegram_bot_token="123:abc", pfa_telegram_webhook_secret="s3cret"
    )
    assert (settings.pfa_trial_days, settings.pfa_price_stars, settings.pfa_max_file_mb) == (
        14,
        600,
        10,
    )
    assert settings.pfa_storage_dir == "./data/pfa"
    assert settings.pfa_rate_limit_per_minute == 30
