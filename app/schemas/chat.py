from typing import Any

from pydantic import BaseModel, Field

from app.domain.language import Language
from app.schemas.expense import ExpenseRead


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class ChatResponse(BaseModel):
    action: str
    message: str
    language: Language
    data: dict[str, Any] | None = None


class ChatExpenseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    language_hint: Language | None = None


class ChatExpenseResponse(BaseModel):
    expense: ExpenseRead
    needs_confirmation: bool
    extractor: str
    language: Language
