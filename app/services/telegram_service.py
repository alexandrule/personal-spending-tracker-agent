import logging
from collections.abc import Awaitable, Callable, Collection

import httpx

from app.core.config import settings
from app.repositories.telegram_update_repository import TelegramUpdateRepository
from app.schemas.chat import ChatRequest
from app.schemas.telegram import TelegramMessage, TelegramWebhookResponse
from app.services.chat_service import ChatRouter

MAX_TELEGRAM_MESSAGE_LENGTH = 1000

logger = logging.getLogger(__name__)


class TelegramSendError(RuntimeError):
    pass


def extract_message(update: dict) -> TelegramMessage | None:
    raw_message = update.get("message")
    if not isinstance(raw_message, dict):
        return None
    if not isinstance(raw_message.get("text"), str) or not raw_message["text"].strip():
        return None
    if not isinstance(raw_message.get("chat"), dict) or "id" not in raw_message["chat"]:
        return None
    return TelegramMessage.model_validate(raw_message)


async def send_message(chat_id: int | str, text: str) -> None:
    if not settings.telegram_bot_token:
        raise TelegramSendError("Telegram bot is not configured")

    safe_text = _concise_text(text)
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": safe_text,
        "disable_web_page_preview": True,
    }

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
            body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise TelegramSendError("Telegram sendMessage request failed") from exc

    if not body.get("ok", False):
        raise TelegramSendError("Telegram sendMessage returned an error")


def _concise_text(text: str) -> str:
    stripped = text.strip()
    if len(stripped) <= MAX_TELEGRAM_MESSAGE_LENGTH:
        return stripped
    return f"{stripped[: MAX_TELEGRAM_MESSAGE_LENGTH - 3]}..."


class TelegramWebhookService:
    def __init__(
        self,
        chat_router: ChatRouter,
        update_repository: TelegramUpdateRepository,
        message_sender: Callable[[int | str, str], Awaitable[None]] = send_message,
        allowed_chat_ids: Collection[int] = (),
    ) -> None:
        self.chat_router = chat_router
        self.update_repository = update_repository
        self.message_sender = message_sender
        self.allowed_chat_ids = frozenset(allowed_chat_ids)

    async def handle_update(self, update: dict) -> TelegramWebhookResponse:
        message = extract_message(update)
        if message is None:
            return TelegramWebhookResponse(ignored=True)

        if self.allowed_chat_ids and message.chat.id not in self.allowed_chat_ids:
            # Logged (without message text) so the owner can find their own
            # chat id when setting up TELEGRAM_ALLOWED_CHAT_IDS.
            logger.warning("Ignored Telegram message from non-allowed chat %s", message.chat.id)
            return TelegramWebhookResponse(ignored=True)

        update_id = update.get("update_id")
        if not isinstance(update_id, int):
            return TelegramWebhookResponse(ignored=True)
        claimed = self.update_repository.claim(
            update_id=update_id,
            chat_id=message.chat.id,
            message_text=message.text,
        )
        if not claimed:
            return TelegramWebhookResponse(ignored=True)

        try:
            chat_response = await self.chat_router.handle(ChatRequest(message=message.text or ""))
        except Exception:
            # Nothing was saved for this update, so release the claim and let
            # the error surface: Telegram retries and the retry is processed.
            logger.exception("Failed to handle Telegram update %s; releasing claim", update_id)
            self.update_repository.release(update_id)
            raise

        try:
            await self.message_sender(message.chat.id, text=chat_response.message)
        except TelegramSendError:
            # The message was already handled (an expense may be saved), so a
            # retry would duplicate it. Keep the claim and report success.
            logger.exception("Handled Telegram update %s but failed to send the reply", update_id)

        return TelegramWebhookResponse(action=chat_response.action)
