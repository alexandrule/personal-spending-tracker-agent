from functools import lru_cache

from app.core.config import settings
from app.llm.base import ExpenseExtractor
from app.llm.fake import FakeExpenseExtractor
from app.llm.openai_adapter import OpenAIExpenseExtractor


@lru_cache
def get_expense_extractor() -> ExpenseExtractor:
    if settings.llm_provider == "openai":
        return OpenAIExpenseExtractor(api_key=settings.openai_api_key)
    return FakeExpenseExtractor(default_currency=settings.default_currency)

