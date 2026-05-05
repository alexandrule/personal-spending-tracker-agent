from collections.abc import Generator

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
from app.services.budget_service import BudgetService
from app.services.chat_service import RuleBasedChatService
from app.services.expense_service import ExpenseService
from app.services.expense_parser import DeterministicExpenseParser, ExpenseParser
from app.services.extraction_service import ExtractionService
from app.services.insights_service import InsightsService
from app.services.summary_service import SummaryService
from app.services.telegram_client import TelegramClient, UrlLibTelegramClient
from app.services.telegram_service import TelegramWebhookService


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_expense_service(db: Session = Depends(get_db)) -> ExpenseService:
    return ExpenseService(ExpenseRepository(db))


def get_expense_parser() -> ExpenseParser:
    return DeterministicExpenseParser()


def get_budget_service(db: Session = Depends(get_db)) -> BudgetService:
    return BudgetService(BudgetRepository(db))


def get_summary_service(db: Session = Depends(get_db)) -> SummaryService:
    return SummaryService(SummaryRepository(db))


def get_insights_service(db: Session = Depends(get_db)) -> InsightsService:
    return InsightsService(InsightsRepository(db))


def get_chat_service(
    expense_service: ExpenseService = Depends(get_expense_service),
    expense_parser: ExpenseParser = Depends(get_expense_parser),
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


def get_telegram_client() -> TelegramClient:
    if not settings.telegram_bot_token:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Telegram bot is not configured",
        )
    return UrlLibTelegramClient(settings.telegram_bot_token)


def get_telegram_service(
    chat_service: RuleBasedChatService = Depends(get_chat_service),
    telegram_client: TelegramClient = Depends(get_telegram_client),
) -> TelegramWebhookService:
    return TelegramWebhookService(chat_router=chat_service, telegram_client=telegram_client)


def get_extraction_service(
    expense_service: ExpenseService = Depends(get_expense_service),
    extractor: ExpenseExtractor = Depends(get_expense_extractor),
) -> ExtractionService:
    return ExtractionService(expense_service=expense_service, extractor=extractor)
