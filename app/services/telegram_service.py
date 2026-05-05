from app.schemas.chat import ChatRequest
from app.schemas.telegram import TelegramUpdate, TelegramWebhookResponse
from app.services.chat_service import ChatRouter
from app.services.telegram_client import TelegramClient


class TelegramWebhookService:
    def __init__(self, chat_router: ChatRouter, telegram_client: TelegramClient) -> None:
        self.chat_router = chat_router
        self.telegram_client = telegram_client

    def handle_update(self, update: TelegramUpdate) -> TelegramWebhookResponse:
        if update.message is None or not update.message.text:
            return TelegramWebhookResponse(ignored=True)

        chat_response = self.chat_router.handle(ChatRequest(message=update.message.text))
        self.telegram_client.send_message(
            chat_id=update.message.chat.id,
            text=chat_response.message,
        )
        return TelegramWebhookResponse(action=chat_response.action)
