import json
from typing import Protocol
from urllib.error import URLError
from urllib.request import Request, urlopen

from app.schemas.telegram import TelegramSendMessagePayload


class TelegramClient(Protocol):
    def send_message(self, chat_id: int, text: str) -> None:
        """Send a text message to a Telegram chat."""


class TelegramClientError(RuntimeError):
    pass


class UrlLibTelegramClient:
    def __init__(self, bot_token: str) -> None:
        self.api_base_url = f"https://api.telegram.org/bot{bot_token}"

    def send_message(self, chat_id: int, text: str) -> None:
        payload = TelegramSendMessagePayload(chat_id=chat_id, text=text)
        request = Request(
            url=f"{self.api_base_url}/sendMessage",
            data=payload.model_dump_json().encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=10) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (OSError, URLError) as exc:
            raise TelegramClientError("Telegram sendMessage request failed") from exc

        if not body.get("ok", False):
            raise TelegramClientError("Telegram sendMessage returned an error")
