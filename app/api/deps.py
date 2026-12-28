from collections.abc import Generator
from collections.abc import Awaitable, Callable

from fastapi import Depends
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
