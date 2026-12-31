from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.api.deps import get_pfa_bot_service, get_pfa_bot_token, get_pfa_webhook_secret
from app.api.security import secrets_match
from app.schemas.pfa_telegram import PfaWebhookResponse
from app.services.pfa.bot_service import PfaBotService, PfaUpdateFailed

router = APIRouter(prefix="/pfa/telegram", tags=["pfa"])


def require_pfa_webhook(
    secret_token: str | None = Header(default=None, alias="X-Telegram-Bot-Api-Secret-Token"),
    bot_token: str | None = Depends(get_pfa_bot_token),
    expected_secret: str | None = Depends(get_pfa_webhook_secret),
) -> None:
    if not bot_token:
        # The public bot is switched off until it has its own token.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    # The secret is optional only in local development; production settings refuse to
    # load with a token and no secret.
    if expected_secret and not secrets_match(secret_token, expected_secret):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook secret")


@router.post(
    "/webhook",
    response_model=PfaWebhookResponse,
    dependencies=[Depends(require_pfa_webhook)],
)
async def pfa_telegram_webhook(
    update: dict,
    service: PfaBotService = Depends(get_pfa_bot_service),
) -> PfaWebhookResponse:
    try:
        return await service.handle_update(update)
    except PfaUpdateFailed:
        # Nothing was saved and the claim was released: a 500 makes Telegram retry.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Update could not be processed",
        ) from None
