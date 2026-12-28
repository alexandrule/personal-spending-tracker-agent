import re
from datetime import date
from decimal import Decimal

from app.domain.categories import ExpenseCategory
from app.domain.language import Language
from app.llm.base import ExpenseExtraction, ExpenseExtractionError
from app.services.expense_parser import DeterministicExpenseParser

ROMANIAN_MARKERS = {"am", "cheltuit", "lei", "mancare", "mâncare", "pranz", "prânz", "cina", "sanatate"}
ENGLISH_MARKERS = {"spent", "paid", "bought", "food", "lunch", "dinner", "bus", "health"}


class FakeExpenseExtractor:
    name = "fake"

    def __init__(self, default_currency: str) -> None:
        self.parser = DeterministicExpenseParser(default_currency=default_currency)

    async def extract(
        self,
        text: str,
        language_hint: Language | None = None,
    ) -> ExpenseExtraction:
        normalized = text.lower()
        result = self.parser.parse(text)
        if result.error is not None or result.amount is None:
            # Never invent an amount: a failed parse must not become a saved expense.
            raise ExpenseExtractionError(result.error or "No spending input provided")
        language = language_hint or self._detect_language(normalized)

        return ExpenseExtraction(
            amount=result.amount,
            currency=result.currency or "EUR",
            category=result.category or ExpenseCategory.OTHER,
            description=result.description or text.strip(),
            merchant=result.merchant,
            date=result.date or date.today(),
            language=language,
            confidence=result.confidence or Decimal("0.000"),
            needs_confirmation=result.category == ExpenseCategory.OTHER,
        )

    def _detect_language(self, text: str) -> Language:
        words = set(re.findall(r"\w+", text))
        romanian_score = len(words & ROMANIAN_MARKERS)
        english_score = len(words & ENGLISH_MARKERS)
        if romanian_score > english_score:
            return Language.ROMANIAN
        if english_score > romanian_score:
            return Language.ENGLISH
        return Language.UNKNOWN
