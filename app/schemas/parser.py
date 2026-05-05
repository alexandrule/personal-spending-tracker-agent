from datetime import date as DateType
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.domain.categories import ExpenseCategory


class ExpenseParseResult(BaseModel):
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    category: ExpenseCategory | None = None
    merchant: str | None = Field(default=None, max_length=255)
    date: DateType | None = None
    description: str | None = Field(default=None, max_length=1000)
    confidence: Decimal | None = Field(default=None, ge=0, le=1, max_digits=4, decimal_places=3)
    error: str | None = None

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else value

