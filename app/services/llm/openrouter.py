import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx


class OpenRouterError(RuntimeError):
    pass


class OpenRouterClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        http_referer: str,
        app_title: str,
        timeout_seconds: float = 20,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.http_referer = http_referer
        self.app_title = app_title
        self.timeout_seconds = timeout_seconds

    async def chat(self, messages: list[dict], temperature: float = 0) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._headers(),
                        json=payload,
                    )
                    response.raise_for_status()
                    body = response.json()
                return self._extract_content(body)
            except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_error = exc
                if not self._should_retry(exc) or attempt == 1:
                    break
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise OpenRouterError("OpenRouter returned an invalid response") from exc

        raise OpenRouterError("OpenRouter request failed") from last_error

    async def parse_expense(self, raw_text: str, current_date: date) -> dict:
        prompt = self._expense_parser_prompt(current_date)
        content = await self.chat(
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": raw_text},
            ],
            temperature=0,
        )
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise OpenRouterError("OpenRouter returned invalid JSON") from exc

        if not isinstance(parsed, dict):
            raise OpenRouterError("OpenRouter returned invalid JSON")
        return parsed

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": self.http_referer,
            "X-Title": self.app_title,
        }

    def _extract_content(self, body: dict[str, Any]) -> str:
        content = body["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        return content

    def _should_retry(self, exc: Exception) -> bool:
        if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
            return True
        if isinstance(exc, httpx.HTTPStatusError):
            return exc.response.status_code in {408, 429, 500, 502, 503, 504}
        return False

    def _expense_parser_prompt(self, current_date: date) -> str:
        prompt_path = Path(__file__).resolve().parents[2] / "prompts" / "expense_parser.md"
        return prompt_path.read_text(encoding="utf-8").replace("{current_date}", current_date.isoformat())
