from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_chat_service, get_telegram_message_sender, get_telegram_webhook_secret
from app.domain.language import Language
from app.main import app
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.telegram_service import TelegramSendError, extract_message, send_message


class FakeChatService:
    def __init__(self) -> None:
        self.messages: list[str] = []

    async def handle(self, payload: ChatRequest) -> ChatResponse:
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

    async def send_message(self, chat_id: int | str, text: str) -> None:
        self.sent_messages.append((chat_id, text))


@pytest.fixture()
def telegram_fakes() -> Generator[tuple[FakeChatService, FakeTelegramClient], None, None]:
    chat_service = FakeChatService()
    telegram_client = FakeTelegramClient()

    app.dependency_overrides[get_chat_service] = lambda: chat_service
    app.dependency_overrides[get_telegram_message_sender] = lambda: telegram_client.send_message
    app.dependency_overrides[get_telegram_webhook_secret] = lambda: "secret"

    try:
        yield chat_service, telegram_client
    finally:
        app.dependency_overrides.pop(get_chat_service, None)
        app.dependency_overrides.pop(get_telegram_message_sender, None)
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


def test_telegram_webhook_ignores_duplicate_update_id(
    client: TestClient,
    telegram_fakes: tuple[FakeChatService, FakeTelegramClient],
) -> None:
    chat_service, telegram_client = telegram_fakes
    update = telegram_update("Am cheltuit 25 lei pe taxi")
    headers = {"X-Telegram-Bot-Api-Secret-Token": "secret"}

    first_response = client.post("/telegram/webhook", json=update, headers=headers)
    second_response = client.post("/telegram/webhook", json=update, headers=headers)

    assert first_response.status_code == 200
    assert first_response.json() == {"ok": True, "ignored": False, "action": "expense_created"}
    assert second_response.status_code == 200
    assert second_response.json() == {"ok": True, "ignored": True, "action": None}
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


def test_extract_message_returns_text_message() -> None:
    message = extract_message(telegram_update("hello"))

    assert message is not None
    assert message.chat.id == 12345
    assert message.text == "hello"


def test_extract_message_returns_none_for_non_text() -> None:
    assert extract_message(telegram_update(text=None)) is None


@pytest.mark.asyncio
async def test_send_message_uses_httpx_async_client(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[tuple[str, dict]] = []

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"ok": True}

    class FakeAsyncClient:
        def __init__(self, timeout: int) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, json: dict) -> FakeResponse:
            requests.append((url, json))
            return FakeResponse()

    monkeypatch.setattr("app.services.telegram_service.settings.telegram_bot_token", "test-token")
    monkeypatch.setattr("app.services.telegram_service.httpx.AsyncClient", FakeAsyncClient)

    await send_message(chat_id=12345, text="hello")

    assert requests == [
        (
            "https://api.telegram.org/bottest-token/sendMessage",
            {"chat_id": 12345, "text": "hello", "disable_web_page_preview": True},
        )
    ]


@pytest.mark.asyncio
async def test_send_message_raises_safe_error_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.telegram_service.settings.telegram_bot_token", None)

    with pytest.raises(TelegramSendError, match="Telegram bot is not configured"):
        await send_message(chat_id=12345, text="hello")


@pytest.mark.asyncio
async def test_send_message_raises_safe_error_for_telegram_api_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"ok": False, "description": "token is bad"}

    class FakeAsyncClient:
        def __init__(self, timeout: int) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, json: dict) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr("app.services.telegram_service.settings.telegram_bot_token", "secret-token")
    monkeypatch.setattr("app.services.telegram_service.httpx.AsyncClient", FakeAsyncClient)

    with pytest.raises(TelegramSendError, match="Telegram sendMessage returned an error") as exc:
        await send_message(chat_id=12345, text="hello")

    assert "secret-token" not in str(exc.value)
