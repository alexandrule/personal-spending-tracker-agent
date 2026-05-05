from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.categories import ExpenseCategory


class CategoryRuleBase(BaseModel):
    pattern: str = Field(min_length=1, max_length=255)
    category: ExpenseCategory
    merchant: str | None = Field(default=None, max_length=255)


class CategoryRuleCreate(CategoryRuleBase):
    pass


class CategoryRuleRead(CategoryRuleBase):
    id: UUID
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

