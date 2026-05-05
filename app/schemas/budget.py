from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import settings
from app.domain.categories import ExpenseCategory


class BudgetBase(BaseModel):
    category: ExpenseCategory
    monthly_limit: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    currency: str = Field(default_factory=lambda: settings.default_currency, min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()


class BudgetCreate(BudgetBase):
    pass


class BudgetUpdate(BudgetBase):
    pass


class BudgetRead(BudgetBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
