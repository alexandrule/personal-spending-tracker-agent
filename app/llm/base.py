from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from app.domain.categories import ExpenseCategory
from app.domain.language import Language


@dataclass(frozen=True)
class ExpenseExtraction:
    amount: Decimal
    currency: str
    category: ExpenseCategory
    description: str
    merchant: str | None
    spent_at: datetime
    language: Language
    confidence: Decimal
    needs_confirmation: bool


class ExpenseExtractor(Protocol):
    name: str

    async def extract(
        self,
        text: str,
        language_hint: Language | None = None,
    ) -> ExpenseExtraction:
        """Extract a structured expense from natural language text."""

