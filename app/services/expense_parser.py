import logging
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

from app.core.config import settings
from app.domain.categories import ExpenseCategory
from app.schemas.parser import ExpenseParseResult
from app.services.llm.base import LLMClient


class ExpenseParser(Protocol):
    def parse(self, text: str, current_date: date | None = None) -> ExpenseParseResult:
        """Parse raw expense text into a validated result."""


class AsyncExpenseParser(Protocol):
    async def parse(self, text: str, current_date: date | None = None) -> ExpenseParseResult:
        """Parse raw expense text into a validated result."""


logger = logging.getLogger(__name__)

LOW_CONFIDENCE_THRESHOLD = Decimal("0.600")
MAX_AMOUNT = Decimal("9999999999.99")

CURRENCY_WORDS = {
    "mdl": "MDL",
    "ron": "RON",
    "lei": "RON",
    "leu": "RON",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "usd": "USD",
    "dollar": "USD",
    "dollars": "USD",
    "dolari": "USD",
}
CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR"}

_CURRENCY_WORD_PATTERN = "|".join(sorted(CURRENCY_WORDS, key=len, reverse=True))
_NUMBER_PATTERN = r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?"
# A number, optionally with a currency symbol in front ("$10") or a currency
# symbol/word right after it ("10€", "25lei", "30 lei").
AMOUNT_PATTERN = re.compile(
    rf"(?:(?P<prefix>[$€])\s?)?(?<![\w.,])(?P<number>{_NUMBER_PATTERN})(?![.,]?\d)"
    rf"(?:\s?(?P<suffix>(?:{_CURRENCY_WORD_PATTERN})(?!\w)|[$€]))?"
)
THOUSANDS_PATTERN = re.compile(r"(\d{1,3}(?:[.,]\d{3})+)(?:[.,](\d{1,2}))?")
DATE_PATTERN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}[./]\d{1,2}[./]\d{4}\b")
STANDALONE_CURRENCY_PATTERN = re.compile(rf"(?<!\w)(?:{_CURRENCY_WORD_PATTERN})(?!\w)|[$€]")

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

        amount, amount_currency, ambiguous = self._extract_amount(normalized)
        category = self._extract_category(normalized)
        has_spending_signal = self._has_spending_signal(normalized, category)
        if amount is None or not has_spending_signal:
            return ExpenseParseResult(error="No spending input provided")

        return ExpenseParseResult(
            amount=amount,
            currency=amount_currency or self._extract_currency(normalized),
            category=category,
            merchant=self._extract_merchant(cleaned_text),
            date=self._extract_date(normalized, effective_date),
            description=cleaned_text,
            confidence=self._confidence(category, ambiguous),
        )

    def _extract_amount(self, text: str) -> tuple[Decimal | None, str | None, bool]:
        """Return (amount, currency next to the amount, whether the choice was ambiguous).

        Dates are removed first so "05.05.2026" is not read as 5.05. A number
        written next to a currency wins over other numbers in the text
        ("2 cafele cu 30 lei" is 30, not 2).
        """
        without_dates = DATE_PATTERN.sub(" ", text)
        with_currency: list[tuple[Decimal, str]] = []
        plain: list[Decimal] = []
        for match in AMOUNT_PATTERN.finditer(without_dates):
            amount = self._to_decimal(match.group("number"))
            if amount is None:
                continue
            token = match.group("suffix") or match.group("prefix")
            if token is not None:
                currency = CURRENCY_SYMBOLS.get(token) or CURRENCY_WORDS[token]
                with_currency.append((amount, currency))
                continue
            next_char = without_dates[match.end() : match.end() + 1]
            if next_char and (next_char.isalnum() or next_char == "_"):
                continue  # part of a token such as "2x" or "500g"
            plain.append(amount)

        if with_currency:
            amount, currency = with_currency[0]
            return amount, currency, len(with_currency) > 1
        if plain:
            return plain[0], None, len(plain) > 1
        return None, None, False

    def _to_decimal(self, raw_number: str) -> Decimal | None:
        thousands = THOUSANDS_PATTERN.fullmatch(raw_number)
        if thousands is not None:
            whole = re.sub(r"[.,]", "", thousands.group(1))
            normalized = f"{whole}.{thousands.group(2) or '0'}"
        else:
            normalized = raw_number.replace(",", ".")
        amount = Decimal(normalized).quantize(Decimal("0.01"))
        if amount <= 0 or amount > MAX_AMOUNT:
            return None
        return amount

    def _extract_currency(self, text: str) -> str:
        match = STANDALONE_CURRENCY_PATTERN.search(text)
        if match is None:
            return self.default_currency
        token = match.group(0)
        return CURRENCY_SYMBOLS.get(token) or CURRENCY_WORDS[token]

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
            r"\b(?:today|yesterday|azi|ieri|on|pe|cu|for|pentru|\d{4}-\d{2}-\d{2}|\d+)\b",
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
        has_currency = (
            STANDALONE_CURRENCY_PATTERN.search(text) is not None
            or any(match.group("suffix") for match in AMOUNT_PATTERN.finditer(text))
        )
        has_category = category != ExpenseCategory.OTHER
        return has_marker or has_currency or has_category

    def _confidence(self, category: ExpenseCategory, ambiguous_amount: bool = False) -> Decimal:
        if ambiguous_amount:
            return Decimal("0.500")
        if category == ExpenseCategory.OTHER:
            return Decimal("0.550")
        return Decimal("0.800")


class HybridExpenseParser:
    def __init__(
        self,
        deterministic_parser: ExpenseParser,
        llm_client: LLMClient | None = None,
    ) -> None:
        self.deterministic_parser = deterministic_parser
        self.llm_client = llm_client

    async def parse(self, text: str, current_date: date | None = None) -> ExpenseParseResult:
        effective_date = current_date or date.today()
        deterministic_result = self.deterministic_parser.parse(text, current_date=effective_date)
        if self._is_good_enough(deterministic_result) or self.llm_client is None:
            return deterministic_result

        try:
            llm_data = await self.llm_client.parse_expense(raw_text=text, current_date=effective_date)
            llm_result = ExpenseParseResult.model_validate(llm_data)
            if llm_result.error is None:
                llm_result = self._complete(llm_result, text)
            return llm_result
        except Exception:
            logger.warning("LLM expense parsing failed; using deterministic result", exc_info=True)
            if deterministic_result.error is not None:
                return deterministic_result
            return ExpenseParseResult(error="Expense parser temporarily unavailable")

    def _complete(self, result: ExpenseParseResult, text: str) -> ExpenseParseResult:
        """Reject LLM output that cannot be saved; fill the fields that have safe defaults."""
        if result.amount is None or result.category is None or result.date is None:
            raise ValueError("LLM returned an incomplete expense")
        return result.model_copy(
            update={
                "currency": result.currency or settings.default_currency,
                "description": result.description or text.strip(),
            }
        )

    def _is_good_enough(self, result: ExpenseParseResult) -> bool:
        if result.error is not None:
            return False
        if result.confidence is None:
            return False
        return result.confidence >= LOW_CONFIDENCE_THRESHOLD
