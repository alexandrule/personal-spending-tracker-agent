import re
from datetime import datetime, timezone
from decimal import Decimal

from app.domain.categories import ExpenseCategory
from app.domain.language import Language
from app.llm.base import ExpenseExtraction


ROMANIAN_MARKERS = {"am", "cheltuit", "lei", "mancare", "pranz", "cina", "sanatate"}
ENGLISH_MARKERS = {"spent", "paid", "bought", "food", "lunch", "dinner", "bus", "health"}

CURRENCY_ALIASES = {
    "lei": "MDL",
    "mdl": "MDL",
    "ron": "RON",
    "eur": "EUR",
    "euro": "EUR",
    "usd": "USD",
    "$": "USD",
}

CATEGORY_KEYWORDS = {
    ExpenseCategory.FOOD: {
        "food",
        "restaurant",
        "lunch",
        "dinner",
        "coffee",
        "groceries",
        "mancare",
        "pranz",
        "cina",
        "cafea",
        "produse",
    },
    ExpenseCategory.TRANSPORT: {"transport", "taxi", "bus", "metro", "fuel", "benzina", "autobuz"},
    ExpenseCategory.HOUSING: {"rent", "utilities", "housing", "chirie", "gaz", "curent", "intretinere"},
    ExpenseCategory.ENTERTAINMENT: {"movie", "cinema", "concert", "game", "film", "joc"},
    ExpenseCategory.SHOPPING: {"shopping", "clothes", "mall", "haine", "cumparaturi"},
    ExpenseCategory.HEALTH: {"health", "doctor", "pharmacy", "medicine", "sanatate", "farmacie", "medic"},
}


class FakeExpenseExtractor:
    name = "fake"

    def __init__(self, default_currency: str) -> None:
        self.default_currency = default_currency

    async def extract(
        self,
        text: str,
        language_hint: Language | None = None,
    ) -> ExpenseExtraction:
        normalized = text.lower()
        amount = self._extract_amount(normalized)
        currency = self._extract_currency(normalized)
        category = self._extract_category(normalized)
        language = language_hint or self._detect_language(normalized)

        return ExpenseExtraction(
            amount=amount,
            currency=currency,
            category=category,
            description=text.strip(),
            merchant=None,
            spent_at=datetime.now(timezone.utc),
            language=language,
            confidence=Decimal("0.650"),
            needs_confirmation=amount == Decimal("0.01") or category == ExpenseCategory.OTHER,
        )

    def _extract_amount(self, text: str) -> Decimal:
        match = re.search(r"(?<!\w)(\d+(?:[.,]\d{1,2})?)(?!\w)", text)
        if match is None:
            return Decimal("0.01")
        return Decimal(match.group(1).replace(",", ".")).quantize(Decimal("0.01"))

    def _extract_currency(self, text: str) -> str:
        for token, currency in CURRENCY_ALIASES.items():
            if re.search(rf"(^|\s){re.escape(token)}($|\s)", text):
                return currency
        return self.default_currency

    def _extract_category(self, text: str) -> ExpenseCategory:
        words = set(re.findall(r"\w+", text))
        for category, keywords in CATEGORY_KEYWORDS.items():
            if words & keywords:
                return category
        return ExpenseCategory.OTHER

    def _detect_language(self, text: str) -> Language:
        words = set(re.findall(r"\w+", text))
        romanian_score = len(words & ROMANIAN_MARKERS)
        english_score = len(words & ENGLISH_MARKERS)
        if romanian_score > english_score:
            return Language.ROMANIAN
        if english_score > romanian_score:
            return Language.ENGLISH
        return Language.UNKNOWN
