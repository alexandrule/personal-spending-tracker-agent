from typing import Any

from pydantic import BaseModel, ConfigDict


class TelegramChat(BaseModel):
    id: int


class TelegramMessage(BaseModel):
    message_id: int | None = None
    chat: TelegramChat
    text: str | None = None


class TelegramUpdate(BaseModel):
    update_id: int
    message: TelegramMessage | None = None

    model_config = ConfigDict(extra="allow")


class TelegramWebhookResponse(BaseModel):
    ok: bool = True
    ignored: bool = False
    action: str | None = None


class TelegramSendMessagePayload(BaseModel):
    chat_id: int
    text: str
    disable_web_page_preview: bool = True


TelegramApiResponse = dict[str, Any]
