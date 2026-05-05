from app.domain.language import Language
from app.llm.base import ExpenseExtraction


class OpenAIExpenseExtractor:
    name = "openai"

    def __init__(self, api_key: str | None) -> None:
        self.api_key = api_key

    async def extract(
        self,
        text: str,
        language_hint: Language | None = None,
    ) -> ExpenseExtraction:
        raise NotImplementedError(
            "OpenAI extraction is intentionally stubbed. Implement this adapter without changing "
            "the app service layer."
        )

