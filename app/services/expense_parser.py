import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

from app.core.config import settings
from app.domain.categories import ExpenseCategory
from app.schemas.parser import ExpenseParseResult


class ExpenseParser(Protocol):
    def parse(self, text: str, current_date: date | None = None) -> ExpenseParseResult:
        """Parse raw expense text into a validated result."""


CURRENCY_ALIASES = {
    "mdl": "MDL",
    "ron": "RON",
    "lei": "RON",
    "eur": "EUR",
    "euro": "EUR",
    "usd": "USD",
    "$": "USD",
}

SPENDING_MARKERS = {
    "spent",
    "paid",
    "bought",
    "buy",
    "cost",
    "cheltuit",
    "platit",
    "cumparat",
    "cumpărat",
    "costa",
    "costat",
}

CATEGORY_KEYWORDS = {
    ExpenseCategory.FOOD: {
        "food",
        "restaurant",
        "lunch",
        "dinner",
        "coffee",
        "groceries",
        "meal",
        "mancare",
        "mâncare",
        "pranz",
        "prânz",
        "cina",
        "cină",
        "cafea",
        "produse",
    },
    ExpenseCategory.TRANSPORT: {
        "transport",
        "taxi",
        "bus",
        "metro",
        "fuel",
        "uber",
        "bolt",
        "benzina",
        "benzină",
        "autobuz",
        "metrou",
    },
    ExpenseCategory.HOUSING: {
        "rent",
        "utilities",
        "housing",
        "electricity",
        "gas",
        "chirie",
        "gaz",
        "curent",
        "intretinere",
        "întreținere",
    },
    ExpenseCategory.ENTERTAINMENT: {
        "movie",
        "cinema",
        "concert",
        "game",
        "netflix",
        "film",
        "joc",
    },
    ExpenseCategory.SHOPPING: {
        "shopping",
        "clothes",
        "mall",
        "haine",
        "cumparaturi",
        "cumpărături",
    },
    ExpenseCategory.HEALTH: {
        "health",
        "doctor",
        "pharmacy",
        "medicine",
        "sanatate",
        "sănătate",
        "farmacie",
        "medic",
    },
}

MERCHANT_CATEGORY_HINTS = {
    "lidl": ExpenseCategory.FOOD,
    "kaufland": ExpenseCategory.FOOD,
    "starbucks": ExpenseCategory.FOOD,
    "mcdonalds": ExpenseCategory.FOOD,
    "restaurant": ExpenseCategory.FOOD,
    "uber": ExpenseCategory.TRANSPORT,
    "bolt": ExpenseCategory.TRANSPORT,
}


class DeterministicExpenseParser:
    def __init__(self, default_currency: str | None = None) -> None:
        self.default_currency = default_currency or settings.default_currency

    def parse(self, text: str, current_date: date | None = None) -> ExpenseParseResult:
        cleaned_text = text.strip()
        normalized = cleaned_text.lower()
        effective_date = current_date or date.today()

        amount = self._extract_amount(normalized)
        category = self._extract_category(normalized)
        has_spending_signal = self._has_spending_signal(normalized, category)
        if amount is None or not has_spending_signal:
            return ExpenseParseResult(error="No spending input provided")

        return ExpenseParseResult(
            amount=amount,
            currency=self._extract_currency(normalized),
            category=category,
            merchant=self._extract_merchant(cleaned_text),
            date=self._extract_date(normalized, effective_date),
            description=cleaned_text,
            confidence=self._confidence(category),
        )

    def _extract_amount(self, text: str) -> Decimal | None:
        match = re.search(r"(?<!\w)(\d+(?:[.,]\d{1,2})?)(?!\w)", text)
        if match is None:
            return None
        return Decimal(match.group(1).replace(",", ".")).quantize(Decimal("0.01"))

    def _extract_currency(self, text: str) -> str:
        for token, currency in CURRENCY_ALIASES.items():
            if re.search(rf"(^|\s){re.escape(token)}($|\s)", text):
                return currency
        return self.default_currency

    def _extract_category(self, text: str) -> ExpenseCategory:
        words = set(re.findall(r"\w+", text))
        for merchant, category in MERCHANT_CATEGORY_HINTS.items():
            if merchant in words:
                return category
        for category, keywords in CATEGORY_KEYWORDS.items():
            if words & keywords:
                return category
        return ExpenseCategory.OTHER

    def _extract_merchant(self, text: str) -> str | None:
        leading_merchant = self._extract_leading_merchant(text)
        if leading_merchant is not None:
            return leading_merchant

        match = re.search(r"\b(?:at|from|la|de la)\s+([A-ZĂÂÎȘȚ][\wĂÂÎȘȚăâîșț& .'-]{1,80})", text)
        if match is not None:
            merchant = self._clean_merchant(match.group(1))
            return merchant or None

        lower_match = re.search(r"\b(?:la|de la)\s+([a-zăâîșț][\wăâîșț& .'-]{1,80})", text)
        if lower_match is None:
            return None

        merchant = self._clean_merchant(lower_match.group(1))
        return merchant or None

    def _extract_leading_merchant(self, text: str) -> str | None:
        match = re.match(r"^\s*([A-ZĂÂÎȘȚ][\wĂÂÎȘȚăâîșț&.'-]{1,80})\s+\d", text)
        if match is None:
            return None
        merchant = match.group(1).strip(" .")
        if merchant.lower() in SPENDING_MARKERS | {"am"}:
            return None
        return merchant or None

    def _clean_merchant(self, value: str) -> str:
        return re.split(
            r"\b(?:today|yesterday|azi|ieri|on|pe|cu|for|pentru|\d{4}-\d{2}-\d{2})\b",
            value,
            maxsplit=1,
            flags=re.IGNORECASE,
        )[0].strip(" .")

    def _extract_date(self, text: str, current_date: date) -> date:
        iso_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
        if iso_match is not None:
            return date.fromisoformat(iso_match.group(1))

        local_match = re.search(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b", text)
        if local_match is not None:
            day, month, year = (int(part) for part in local_match.groups())
            return date(year, month, day)

        words = set(re.findall(r"\w+", text))
        if words & {"yesterday", "ieri"}:
            return current_date - timedelta(days=1)
        return current_date

    def _has_spending_signal(self, text: str, category: ExpenseCategory) -> bool:
        words = set(re.findall(r"\w+", text))
        has_marker = bool(words & SPENDING_MARKERS)
        has_currency = any(re.search(rf"(^|\s){re.escape(token)}($|\s)", text) for token in CURRENCY_ALIASES)
        has_category = category != ExpenseCategory.OTHER
        return has_marker or has_currency or has_category

    def _confidence(self, category: ExpenseCategory) -> Decimal:
        if category == ExpenseCategory.OTHER:
            return Decimal("0.550")
        return Decimal("0.800")
