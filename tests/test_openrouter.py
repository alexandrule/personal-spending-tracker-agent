from datetime import date

import httpx
import pytest

from app.domain.categories import ExpenseCategory
from app.services.expense_parser import DeterministicExpenseParser, HybridExpenseParser
from app.services.llm.openrouter import OpenRouterClient, OpenRouterError


class FakeResponse:
    def __init__(self, body: dict, status_code: int = 200) -> None:
        self.body = body
        self.status_code = status_code
        self.request = httpx.Request("POST", "https://openrouter.test/chat/completions")

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "status error",
                request=self.request,
                response=httpx.Response(self.status_code, request=self.request),
            )

    def json(self) -> dict:
        return self.body


def openrouter_client() -> OpenRouterClient:
    return OpenRouterClient(
        api_key="test-api-key",
        model="openrouter/free",
        base_url="https://openrouter.test/api/v1",
        http_referer="http://localhost",
        app_title="spending-agent",
    )


@pytest.mark.asyncio
async def test_openrouter_client_builds_correct_request(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[tuple[str, dict, dict]] = []

    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, headers: dict, json: dict) -> FakeResponse:
            requests.append((url, headers, json))
            return FakeResponse({"choices": [{"message": {"content": "{\"error\":\"x\"}"}}]})

    monkeypatch.setattr("app.services.llm.openrouter.httpx.AsyncClient", FakeAsyncClient)

    content = await openrouter_client().chat([{"role": "user", "content": "hello"}])

    assert content == '{"error":"x"}'
    assert requests == [
        (
            "https://openrouter.test/api/v1/chat/completions",
            {
                "Authorization": "Bearer test-api-key",
                "Content-Type": "application/json",
                "HTTP-Referer": "http://localhost",
                "X-Title": "spending-agent",
            },
            {
                "model": "openrouter/free",
                "messages": [{"role": "user", "content": "hello"}],
                "temperature": 0,
            },
        )
    ]


@pytest.mark.asyncio
async def test_openrouter_api_key_is_not_logged(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, headers: dict, json: dict) -> FakeResponse:
            raise httpx.TimeoutException("timeout")

    monkeypatch.setattr("app.services.llm.openrouter.httpx.AsyncClient", FakeAsyncClient)

    with pytest.raises(OpenRouterError):
        await openrouter_client().chat([{"role": "user", "content": "hello"}])

    assert "test-api-key" not in caplog.text


@pytest.mark.asyncio
async def test_openrouter_valid_json_response_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, headers: dict, json: dict) -> FakeResponse:
            return FakeResponse(
                {
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    "{\"amount\":50,\"currency\":\"RON\",\"category\":\"transport\","
                                    "\"merchant\":null,\"date\":\"2026-05-05\","
                                    "\"description\":\"Am dat 50 lei pe benzină\",\"confidence\":0.9}"
                                )
                            }
                        }
                    ]
                }
            )

    monkeypatch.setattr("app.services.llm.openrouter.httpx.AsyncClient", FakeAsyncClient)

    result = await openrouter_client().parse_expense("Am dat 50 lei pe benzină", date(2026, 5, 5))

    assert result["amount"] == 50
    assert result["currency"] == "RON"
    assert result["category"] == "transport"


@pytest.mark.asyncio
async def test_openrouter_invalid_json_response_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, headers: dict, json: dict) -> FakeResponse:
            return FakeResponse({"choices": [{"message": {"content": "not json"}}]})

    monkeypatch.setattr("app.services.llm.openrouter.httpx.AsyncClient", FakeAsyncClient)

    with pytest.raises(OpenRouterError, match="invalid JSON"):
        await openrouter_client().parse_expense("hello", date(2026, 5, 5))


@pytest.mark.asyncio
async def test_openrouter_retries_transient_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = 0

    class FakeAsyncClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def post(self, url: str, headers: dict, json: dict) -> FakeResponse:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                return FakeResponse({"error": "rate limited"}, status_code=429)
            return FakeResponse({"choices": [{"message": {"content": "{\"error\":\"x\"}"}}]})

    monkeypatch.setattr("app.services.llm.openrouter.httpx.AsyncClient", FakeAsyncClient)

    result = await openrouter_client().chat([{"role": "user", "content": "hello"}])

    assert result == '{"error":"x"}'
    assert attempts == 2


@pytest.mark.asyncio
async def test_hybrid_parser_accepts_romanian_deterministic_input() -> None:
    parser = HybridExpenseParser(DeterministicExpenseParser())

    result = await parser.parse("Am dat 50 lei pe benzină", current_date=date(2026, 5, 5))

    assert result.error is None
    assert result.amount == 50
    assert result.currency == "RON"
    assert result.category == ExpenseCategory.TRANSPORT


@pytest.mark.asyncio
async def test_hybrid_parser_non_expense_without_llm_returns_expected_error() -> None:
    parser = HybridExpenseParser(DeterministicExpenseParser())

    result = await parser.parse("salut, ce faci?", current_date=date(2026, 5, 5))

    assert result.model_dump(exclude_none=True) == {"error": "No spending input provided"}


@pytest.mark.asyncio
async def test_hybrid_parser_preserves_deterministic_error_when_llm_output_is_invalid() -> None:
    class BadLLMClient:
        async def chat(self, messages: list[dict], temperature: float = 0) -> str:
            return "not json"

        async def parse_expense(self, raw_text: str, current_date: date) -> dict:
            return {"amount": "bad"}

    parser = HybridExpenseParser(DeterministicExpenseParser(), llm_client=BadLLMClient())

    result = await parser.parse("salut, ce faci?", current_date=date(2026, 5, 5))

    assert result.error == "No spending input provided"
