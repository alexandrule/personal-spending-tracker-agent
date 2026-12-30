from collections.abc import Generator
from collections.abc import Awaitable, Callable
from functools import lru_cache

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import SessionLocal
from app.llm.base import ExpenseExtractor
from app.llm.factory import get_expense_extractor
from app.repositories.budget_repository import BudgetRepository
from app.repositories.expense_repository import ExpenseRepository
from app.repositories.insights_repository import InsightsRepository
from app.repositories.summary_repository import SummaryRepository
from app.repositories.telegram_update_repository import TelegramUpdateRepository
from app.services.budget_service import BudgetService
from app.services.chat_service import RuleBasedChatService
from app.services.expense_service import ExpenseService
from app.services.expense_parser import AsyncExpenseParser, DeterministicExpenseParser, HybridExpenseParser
from app.services.extraction_service import ExtractionService
from app.services.insights_service import InsightsService
from app.services.llm.openrouter import OpenRouterClient
from app.services.pfa.billing import StarsCheckout
from app.services.pfa.bot_service import PfaBotConfig, PfaBotService
from app.services.pfa.core import PfaCore, load_core
from app.services.pfa.rate_limit import ChatRateLimiter
from app.services.pfa.storage import DocumentStorage
from app.services.pfa.telegram_client import PfaTelegramClient
from app.services.summary_service import SummaryService
from app.services.telegram_service import TelegramWebhookService, send_message


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_expense_service(db: Session = Depends(get_db)) -> ExpenseService:
    return ExpenseService(ExpenseRepository(db))


def get_expense_parser() -> AsyncExpenseParser:
    deterministic_parser = DeterministicExpenseParser()
    if settings.llm_provider == "openrouter" and settings.openrouter_api_key:
        return HybridExpenseParser(
            deterministic_parser=deterministic_parser,
            llm_client=OpenRouterClient(
                api_key=settings.openrouter_api_key,
                model=settings.openrouter_model,
                base_url=settings.openrouter_base_url,
                http_referer=settings.openrouter_http_referer,
                app_title=settings.openrouter_app_title,
            ),
        )
    return HybridExpenseParser(deterministic_parser=deterministic_parser)


def get_budget_service(db: Session = Depends(get_db)) -> BudgetService:
    return BudgetService(BudgetRepository(db))


def get_summary_service(db: Session = Depends(get_db)) -> SummaryService:
    return SummaryService(SummaryRepository(db))


def get_insights_service(db: Session = Depends(get_db)) -> InsightsService:
    return InsightsService(InsightsRepository(db))


def get_chat_service(
    expense_service: ExpenseService = Depends(get_expense_service),
    expense_parser: AsyncExpenseParser = Depends(get_expense_parser),
    summary_service: SummaryService = Depends(get_summary_service),
    insights_service: InsightsService = Depends(get_insights_service),
) -> RuleBasedChatService:
    return RuleBasedChatService(
        expense_service=expense_service,
        expense_parser=expense_parser,
        summary_service=summary_service,
        insights_service=insights_service,
    )


def get_telegram_webhook_secret() -> str | None:
    return settings.telegram_webhook_secret


def get_telegram_allowed_chat_ids() -> list[int]:
    return settings.telegram_allowed_chat_ids


def get_telegram_message_sender() -> Callable[[int | str, str], Awaitable[None]]:
    return send_message


def get_telegram_update_repository(db: Session = Depends(get_db)) -> TelegramUpdateRepository:
    return TelegramUpdateRepository(db)


def get_telegram_service(
    chat_service: RuleBasedChatService = Depends(get_chat_service),
    update_repository: TelegramUpdateRepository = Depends(get_telegram_update_repository),
    message_sender: Callable[[int | str, str], Awaitable[None]] = Depends(
        get_telegram_message_sender
    ),
    allowed_chat_ids: list[int] = Depends(get_telegram_allowed_chat_ids),
) -> TelegramWebhookService:
    return TelegramWebhookService(
        chat_router=chat_service,
        update_repository=update_repository,
        message_sender=message_sender,
        allowed_chat_ids=allowed_chat_ids,
    )


def get_extraction_service(
    expense_service: ExpenseService = Depends(get_expense_service),
    extractor: ExpenseExtractor = Depends(get_expense_extractor),
) -> ExtractionService:
    return ExtractionService(expense_service=expense_service, extractor=extractor)


# --- Public PFA bookkeeping bot (separate bot, token, tables and webhook) ---------------


def get_pfa_bot_token() -> str | None:
    return settings.pfa_telegram_bot_token


def get_pfa_webhook_secret() -> str | None:
    return settings.pfa_telegram_webhook_secret


@lru_cache
def _pfa_telegram_client(token: str) -> PfaTelegramClient:
    return PfaTelegramClient(token)


def get_pfa_telegram_client(token: str | None = Depends(get_pfa_bot_token)) -> PfaTelegramClient:
    if not token:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    return _pfa_telegram_client(token)


@lru_cache
def get_pfa_core() -> PfaCore:
    # Resolved on first use, not at import time: the core is plain Python under app/pfa.
    return load_core()


@lru_cache
def get_pfa_rate_limiter() -> ChatRateLimiter:
    return ChatRateLimiter(per_minute=settings.pfa_rate_limit_per_minute)


@lru_cache
def get_pfa_checkout() -> StarsCheckout:
    return StarsCheckout(
        price_stars=settings.pfa_price_stars,
        payment_link_url=settings.pfa_payment_link_url,
    )


def get_pfa_storage() -> DocumentStorage:
    return DocumentStorage(settings.pfa_storage_dir)


def get_pfa_bot_config() -> PfaBotConfig:
    return PfaBotConfig(
        trial_days=settings.pfa_trial_days,
        max_file_bytes=settings.pfa_max_file_mb * 1024 * 1024,
    )


def get_pfa_bot_service(
    db: Session = Depends(get_db),
    client: PfaTelegramClient = Depends(get_pfa_telegram_client),
    core: PfaCore = Depends(get_pfa_core),
    storage: DocumentStorage = Depends(get_pfa_storage),
    checkout: StarsCheckout = Depends(get_pfa_checkout),
    rate_limiter: ChatRateLimiter = Depends(get_pfa_rate_limiter),
    config: PfaBotConfig = Depends(get_pfa_bot_config),
) -> PfaBotService:
    return PfaBotService(
        db=db,
        client=client,
        core=core,
        storage=storage,
        checkout=checkout,
        rate_limiter=rate_limiter,
        config=config,
    )
