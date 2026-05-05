import re
from datetime import date
from typing import Protocol

from app.domain.language import Language
from app.domain.source import ExpenseSource
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.expense import ExpenseRead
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
            summary = self.summary_service.monthly_summary(year=year, month=month)
            return ChatResponse(
                action="summary",
                message=self._localized(
                    language,
                    en="Here is your spending summary.",
                    ro="Iată rezumatul cheltuielilor tale.",
                ),
                language=language,
                data=summary.model_dump(mode="json"),
            )

        parse_result = await self.expense_parser.parse(message)
        if parse_result.error is None:
            expense = await self.expense_service.create_expense_from_raw_text(
                raw_text=message,
                source=ExpenseSource.CHAT,
                parser=self.expense_parser,
            )
            return ChatResponse(
                action="expense_created",
                message=self._localized(
                    language,
                    en="I saved that expense.",
                    ro="Am salvat această cheltuială.",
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

    def _detect_language(self, text: str) -> Language:
        words = set(re.findall(r"\w+", text))
        if words & ROMANIAN_MARKERS:
            return Language.ROMANIAN
        return Language.ENGLISH

    def _localized(self, language: Language, en: str, ro: str) -> str:
        return ro if language == Language.ROMANIAN else en
