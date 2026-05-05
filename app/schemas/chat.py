from pydantic import BaseModel, Field

from app.domain.language import Language
from app.schemas.expense import ExpenseRead


class ChatExpenseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language_hint: Language | None = None


class ChatExpenseResponse(BaseModel):
    expense: ExpenseRead
    needs_confirmation: bool
    extractor: str
    language: Language
