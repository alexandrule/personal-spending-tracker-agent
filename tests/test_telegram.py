from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_chat_service, get_telegram_client, get_telegram_webhook_secret
from app.domain.language import Language
from app.main import app
from app.schemas.chat import ChatRequest, ChatResponse


class FakeChatService:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def handle(self, payload: ChatRequest) -> ChatResponse:
        self.messages.append(payload.message)
        return ChatResponse(
            action="expense_created",
            message=f"handled: {payload.message}",
            language=Language.ENGLISH,
            data=None,
        )


class FakeTelegramClient:
    def __init__(self) -> None:
        self.sent_messages: list[tuple[int, str]] = []

    def send_message(self, chat_id: int, text: str) -> None:
        self.sent_messages.append((chat_id, text))


@pytest.fixture()
def telegram_fakes() -> Generator[tuple[FakeChatService, FakeTelegramClient], None, None]:
    chat_service = FakeChatService()
    telegram_client = FakeTelegramClient()

    app.dependency_overrides[get_chat_service] = lambda: chat_service
    app.dependency_overrides[get_telegram_client] = lambda: telegram_client
    app.dependency_overrides[get_telegram_webhook_secret] = lambda: "secret"

    try:
        yield chat_service, telegram_client
    finally:
        app.dependency_overrides.pop(get_chat_service, None)
        app.dependency_overrides.pop(get_telegram_client, None)
        app.dependency_overrides.pop(get_telegram_webhook_secret, None)


def telegram_update(text: str | None = "Spent 10 EUR on coffee") -> dict:
    message: dict = {"message_id": 10, "chat": {"id": 12345}}
    if text is not None:
        message["text"] = text
    return {"update_id": 1, "message": message}


def test_telegram_webhook_handles_valid_text_message(
    client: TestClient,
    telegram_fakes: tuple[FakeChatService, FakeTelegramClient],
) -> None:
    chat_service, telegram_client = telegram_fakes

    response = client.post(
        "/telegram/webhook",
        json=telegram_update("Am cheltuit 25 lei pe taxi"),
        headers={"X-Telegram-Bot-Api-Secret-Token": "secret"},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True, "ignored": False, "action": "expense_created"}
    assert chat_service.messages == ["Am cheltuit 25 lei pe taxi"]
    assert telegram_client.sent_messages == [(12345, "handled: Am cheltuit 25 lei pe taxi")]


def test_telegram_webhook_ignores_non_text_update(
    client: TestClient,
    telegram_fakes: tuple[FakeChatService, FakeTelegramClient],
) -> None:
    chat_service, telegram_client = telegram_fakes

    response = client.post(
        "/telegram/webhook",
        json=telegram_update(text=None),
        headers={"X-Telegram-Bot-Api-Secret-Token": "secret"},
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True, "ignored": True, "action": None}
    assert chat_service.messages == []
    assert telegram_client.sent_messages == []


def test_telegram_webhook_rejects_missing_secret(
    client: TestClient,
    telegram_fakes: tuple[FakeChatService, FakeTelegramClient],
) -> None:
    response = client.post("/telegram/webhook", json=telegram_update())

    assert response.status_code == 403
    assert response.json() == {"detail": "Invalid webhook secret"}


def test_telegram_webhook_rejects_invalid_secret(
    client: TestClient,
    telegram_fakes: tuple[FakeChatService, FakeTelegramClient],
) -> None:
    response = client.post(
        "/telegram/webhook",
        json=telegram_update(),
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "Invalid webhook secret"}


def test_telegram_webhook_allows_missing_secret_when_unconfigured(
    client: TestClient,
    telegram_fakes: tuple[FakeChatService, FakeTelegramClient],
) -> None:
    app.dependency_overrides[get_telegram_webhook_secret] = lambda: None

    response = client.post("/telegram/webhook", json=telegram_update("summary May 2026"))

    assert response.status_code == 200
    assert response.json()["action"] == "expense_created"
