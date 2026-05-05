from collections.abc import Generator

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.llm.base import ExpenseExtractor
from app.llm.factory import get_expense_extractor
from app.repositories.expense_repository import ExpenseRepository
from app.services.expense_service import ExpenseService
from app.services.expense_parser import DeterministicExpenseParser, ExpenseParser
from app.services.extraction_service import ExtractionService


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


def get_extraction_service(
    expense_service: ExpenseService = Depends(get_expense_service),
    extractor: ExpenseExtractor = Depends(get_expense_extractor),
) -> ExtractionService:
    return ExtractionService(expense_service=expense_service, extractor=extractor)
