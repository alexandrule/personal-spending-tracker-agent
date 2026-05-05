from app.llm.base import ExpenseExtractor
from app.schemas.chat import ChatExpenseRequest, ChatExpenseResponse
from app.schemas.expense import ExpenseCreate
from app.services.expense_service import ExpenseService


class ExtractionService:
    def __init__(self, expense_service: ExpenseService, extractor: ExpenseExtractor) -> None:
        self.expense_service = expense_service
        self.extractor = extractor

    async def create_expense_from_text(self, payload: ChatExpenseRequest) -> ChatExpenseResponse:
        extraction = await self.extractor.extract(
            text=payload.text,
            language_hint=payload.language_hint,
        )
        expense = self.expense_service.create_expense(
            ExpenseCreate(
                amount=extraction.amount,
                currency=extraction.currency,
                category=extraction.category,
                description=extraction.description,
                merchant=extraction.merchant,
                date=extraction.date,
                source="chat",
                raw_input=payload.text,
                confidence=extraction.confidence,
            )
        )
        return ChatExpenseResponse(
            expense=expense,
            needs_confirmation=extraction.needs_confirmation,
            extractor=self.extractor.name,
            language=extraction.language,
        )
