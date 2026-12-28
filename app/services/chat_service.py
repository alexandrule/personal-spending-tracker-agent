import re
from datetime import date
from typing import Protocol

from app.domain.language import Language
from app.domain.source import ExpenseSource
from app.models.expense import Expense
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.expense import ExpenseRead
from app.schemas.summary import MonthlySummaryResponse
from app.services.expense_parser import AsyncExpenseParser
from app.services.expense_service import ExpenseService
from app.services.insights_service import InsightsService
from app.services.summary_service import SummaryService


class ChatRouter(Protocol):
    async def handle(self, payload: ChatRequest) -> ChatResponse:
        """Route a chat message to a deterministic action."""


ROMANIAN_MARKERS = {
    "am",
    "cheltuit",
    "plătit",
    "platit",
    "lei",
    "azi",
    "ieri",
    "cheltuieli",
    "rezumat",
    "analiză",
    "analiza",
    "salut",
    "anulează",
    "anuleaza",
    "șterge",
    "sterge",
}
UNDO_COMMANDS = {
    "undo",
    "/undo",
    "delete last",
    "anulează",
    "anuleaza",
    "șterge ultima",
    "sterge ultima",
}
SUMMARY_KEYWORDS = {"summary", "summarize", "total", "spending", "cheltuieli", "rezumat", "totalul"}
INSIGHT_KEYWORDS = {"insight", "insights", "analysis", "analyze", "analiză", "analiza"}


class RuleBasedChatService:
    def __init__(
        self,
        expense_service: ExpenseService,
        expense_parser: AsyncExpenseParser,
        summary_service: SummaryService,
        insights_service: InsightsService,
    ) -> None:
        self.expense_service = expense_service
        self.expense_parser = expense_parser
        self.summary_service = summary_service
        self.insights_service = insights_service

    async def handle(self, payload: ChatRequest) -> ChatResponse:
        message = payload.message.strip()
        normalized = message.lower()
        language = self._detect_language(normalized)

        if normalized.strip(" .!") in UNDO_COMMANDS:
            return self._undo_last_expense(language)

        if self._asks_for_insights(normalized):
            date_from, date_to = self._extract_date_range(normalized)
            insights = self.insights_service.get_insights(date_from=date_from, date_to=date_to)
            return ChatResponse(
                action="insights",
                message=self._localized(
                    language,
                    en="Here are your spending insights.",
                    ro="Iată analiza cheltuielilor tale.",
                ),
                language=language,
                data=insights.model_dump(mode="json"),
            )

        if self._asks_for_summary(normalized):
            year, month = self._extract_year_month(normalized)
            currency = self._extract_currency(normalized)
            summary = self.summary_service.monthly_summary(year=year, month=month, currency=currency)
            return ChatResponse(
                action="summary",
                message=self._summary_message(language, year, month, summary),
                language=language,
                data=summary.model_dump(mode="json"),
            )

        parse_result = await self.expense_parser.parse(message)
        if parse_result.error is None:
            # Reuse the result above instead of parsing (and calling the LLM) twice.
            expense = self.expense_service.create_expense_from_parse_result(
                parse_result,
                raw_text=message,
                source=ExpenseSource.CHAT,
            )
            details = self._expense_details(expense)
            return ChatResponse(
                action="expense_created",
                message=self._localized(
                    language,
                    en=f"Saved: {details}. Reply 'undo' to remove it.",
                    ro=f"Am salvat: {details}. Scrie 'anulează' ca să o ștergi.",
                ),
                language=language,
                data={"expense": ExpenseRead.model_validate(expense).model_dump(mode="json")},
            )

        return ChatResponse(
            action="fallback",
            message=self._localized(
                language,
                en=(
                    "I can save expenses, show monthly summaries, or generate spending insights. "
                    "Try: 'Spent 10 EUR on coffee' or 'summary May 2026'."
                ),
                ro=(
                    "Pot salva cheltuieli, afișa rezumate lunare sau genera analize. "
                    "Încearcă: 'Am cheltuit 25 lei pe taxi' sau 'rezumat mai 2026'."
                ),
            ),
            language=language,
            data=None,
        )

    def _undo_last_expense(self, language: Language) -> ChatResponse:
        expense = self.expense_service.delete_latest_expense(source=ExpenseSource.CHAT)
        if expense is None:
            return ChatResponse(
                action="nothing_to_undo",
                message=self._localized(
                    language,
                    en="There is no chat expense to undo.",
                    ro="Nu există nicio cheltuială de anulat.",
                ),
                language=language,
                data=None,
            )
        details = self._expense_details(expense)
        return ChatResponse(
            action="expense_deleted",
            message=self._localized(
                language,
                en=f"Removed: {details}.",
                ro=f"Am șters: {details}.",
            ),
            language=language,
            data={"expense": ExpenseRead.model_validate(expense).model_dump(mode="json")},
        )

    def _expense_details(self, expense: Expense) -> str:
        parts = [f"{expense.amount:.2f} {expense.currency}", str(expense.category)]
        if expense.merchant:
            parts.append(expense.merchant)
        parts.append(expense.date.isoformat())
        return " · ".join(parts)

    def _asks_for_summary(self, text: str) -> bool:
        words = set(re.findall(r"\w+", text))
        return bool(words & SUMMARY_KEYWORDS)

    def _asks_for_insights(self, text: str) -> bool:
        words = set(re.findall(r"\w+", text))
        return bool(words & INSIGHT_KEYWORDS)

    def _extract_year_month(self, text: str) -> tuple[int, int]:
        numeric_match = re.search(r"\b(20\d{2})[-/ ](0?[1-9]|1[0-2])\b", text)
        if numeric_match is not None:
            return int(numeric_match.group(1)), int(numeric_match.group(2))

        month_names = {
            "january": 1,
            "february": 2,
            "march": 3,
            "april": 4,
            "may": 5,
            "june": 6,
            "july": 7,
            "august": 8,
            "september": 9,
            "october": 10,
            "november": 11,
            "december": 12,
            "ianuarie": 1,
            "februarie": 2,
            "martie": 3,
            "aprilie": 4,
            "mai": 5,
            "iunie": 6,
            "iulie": 7,
            "septembrie": 9,
            "octombrie": 10,
            "noiembrie": 11,
            "decembrie": 12,
        }
        for name, month in month_names.items():
            match = re.search(rf"\b{name}\b.*\b(20\d{{2}})\b", text)
            if match is not None:
                return int(match.group(1)), month

        today = date.today()
        return today.year, today.month

    def _extract_date_range(self, text: str) -> tuple[date, date]:
        matches = re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
        if len(matches) >= 2:
            return date.fromisoformat(matches[0]), date.fromisoformat(matches[1])

        today = date.today()
        return date(today.year, today.month, 1), today

    def _extract_currency(self, text: str) -> str | None:
        words = set(re.findall(r"\w+", text.lower()))
        if words & {"ron", "lei", "leu"}:
            return "RON"
        if words & {"eur", "euro"}:
            return "EUR"
        if words & {"mdl"}:
            return "MDL"
        if words & {"usd", "dollar", "dollars", "dolari"}:
            return "USD"
        return None

    def _detect_language(self, text: str) -> Language:
        words = set(re.findall(r"\w+", text))
        if words & ROMANIAN_MARKERS:
            return Language.ROMANIAN
        return Language.ENGLISH

    def _localized(self, language: Language, en: str, ro: str) -> str:
        return ro if language == Language.ROMANIAN else en

    def _summary_message(
        self,
        language: Language,
        year: int,
        month: int,
        summary: MonthlySummaryResponse,
    ) -> str:
        total = f"{summary.total_amount:.2f} {summary.currency}"
        period = f"{year}-{month:02d}"
        count = summary.transaction_count

        if count == 0:
            return self._localized(
                language,
                en=f"No expenses found for {period} in {summary.currency}.",
                ro=f"Nu am găsit cheltuieli pentru {period} în {summary.currency}.",
            )

        category_text = ", ".join(
            f"{item.category.value}: {item.total:.2f} {summary.currency}"
            for item in summary.total_by_category[:5]
        )
        merchant_text = ", ".join(
            f"{item.merchant}: {item.total:.2f} {summary.currency}"
            for item in summary.top_merchants[:3]
        )

        details = []
        if category_text:
            details.append(
                self._localized(
                    language,
                    en=f"Categories: {category_text}.",
                    ro=f"Categorii: {category_text}.",
                )
            )
        if merchant_text:
            details.append(
                self._localized(
                    language,
                    en=f"Top merchants: {merchant_text}.",
                    ro=f"Comercianți principali: {merchant_text}.",
                )
            )

        intro = self._localized(
            language,
            en=f"Summary for {period}: {total} across {count} transaction(s).",
            ro=f"Rezumat pentru {period}: {total} în {count} tranzacție/tranzacții.",
        )
        return " ".join([intro, *details])
