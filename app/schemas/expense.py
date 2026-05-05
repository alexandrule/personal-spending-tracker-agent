from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import settings
from app.domain.categories import ExpenseCategory
from app.domain.language import Language


class ExpenseBase(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str = Field(default_factory=lambda: settings.default_currency, min_length=3, max_length=3)
    category: ExpenseCategory
    description: str = Field(min_length=1, max_length=1000)
    merchant: str | None = Field(default=None, max_length=255)
    spent_at: datetime
    source_text: str | None = None
    language: Language = Language.UNKNOWN
    confidence: Decimal | None = Field(default=None, ge=0, le=1, max_digits=4, decimal_places=3)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()


class ExpenseCreate(ExpenseBase):
    pass


class ExpenseUpdate(BaseModel):
    amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    category: ExpenseCategory | None = None
    description: str | None = Field(default=None, min_length=1, max_length=1000)
    merchant: str | None = Field(default=None, max_length=255)
    spent_at: datetime | None = None
    source_text: str | None = None
    language: Language | None = None
    confidence: Decimal | None = Field(default=None, ge=0, le=1, max_digits=4, decimal_places=3)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        return value.upper() if value else value


class ExpenseRead(ExpenseBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

