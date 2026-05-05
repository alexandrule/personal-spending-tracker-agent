from datetime import date
from typing import Protocol


class LLMClient(Protocol):
    async def chat(self, messages: list[dict], temperature: float = 0) -> str:
        """Return raw text from a chat completion provider."""

    async def parse_expense(self, raw_text: str, current_date: date) -> dict:
        """Return raw parsed expense JSON data."""

