from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.api.deps import get_telegram_service, get_telegram_webhook_secret
from app.api.security import secrets_match
from app.schemas.telegram import TelegramWebhookResponse
from app.services.telegram_service import TelegramWebhookService

router = APIRouter(prefix="/telegram", tags=["telegram"])


@router.post("/webhook", response_model=TelegramWebhookResponse)
async def telegram_webhook(
    update: dict,
    secret_token: str | None = Header(default=None, alias="X-Telegram-Bot-Api-Secret-Token"),
    expected_secret: str | None = Depends(get_telegram_webhook_secret),
    service: TelegramWebhookService = Depends(get_telegram_service),
) -> TelegramWebhookResponse:
    # The secret is optional only in local development; production settings
    # refuse to load without it.
    if expected_secret and not secrets_match(secret_token, expected_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret")
    return await service.handle_update(update)
