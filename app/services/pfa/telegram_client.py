"""Small Telegram Bot API client for the public PFA bot.

The bot token is part of every request URL, so nothing here may put a URL or an
httpx exception into a log line or an error message: errors carry only the method
name and Telegram's own description, and httpx's request log is redacted.
"""

import logging
import re
from typing import Any

import httpx

API_BASE_URL = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 4000
ALLOWED_UPDATES = ["message", "callback_query", "pre_checkout_query"]

_TOKEN_IN_URL = re.compile(r"/(file/)?bot\d+:[A-Za-z0-9_-]+")


class PfaTelegramError(RuntimeError):
    """A Bot API call failed. Never contains the token or the request URL."""

    def __init__(self, method: str, description: str = "request failed") -> None:
        super().__init__(f"Telegram {method} failed: {description}")
        self.method = method
        self.description = description


class _TokenRedactor(logging.Filter):
    """httpx logs every request URL at INFO; keep bot tokens out of those lines."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "/bot" in message:
            record.msg = _TOKEN_IN_URL.sub(r"/\1bot<redacted>", message)
            record.args = ()
        return True


def install_token_redaction() -> None:
    httpx_logger = logging.getLogger("httpx")
    if not any(isinstance(f, _TokenRedactor) for f in httpx_logger.filters):
        httpx_logger.addFilter(_TokenRedactor())


def split_text(text: str, limit: int = MAX_MESSAGE_LENGTH) -> list[str]:
    """Split a long reply on line breaks so each part fits in one Telegram message."""
    text = text.strip()
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts


class PfaTelegramClient:
    def __init__(
        self,
        token: str,
        http_client: httpx.AsyncClient | None = None,
        base_url: str = API_BASE_URL,
        timeout: float = 20.0,
    ) -> None:
        self._token = token
        self._http = http_client
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        install_token_redaction()

    def __repr__(self) -> str:  # never show the token
        return "PfaTelegramClient(token=<redacted>)"

    def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self._timeout)
        return self._http

    async def _call(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> Any:
        url = f"{self._base_url}/bot{self._token}/{method}"
        try:
            if files is not None:
                response = await self._client().post(url, data=payload or {}, files=files)
            else:
                response = await self._client().post(url, json=payload or {})
            body = response.json()
        except (httpx.HTTPError, ValueError):
            # "from None": the httpx exception text contains the URL with the token.
            raise PfaTelegramError(method) from None
        if not isinstance(body, dict) or not body.get("ok", False):
            description = body.get("description") if isinstance(body, dict) else None
            raise PfaTelegramError(method, str(description or f"HTTP {response.status_code}"))
        return body.get("result")

    async def send_message(
        self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None
    ) -> None:
        parts = split_text(text) or [""]
        for index, part in enumerate(parts):
            payload: dict[str, Any] = {
                "chat_id": chat_id,
                "text": part,
                "disable_web_page_preview": True,
            }
            if reply_markup is not None and index == len(parts) - 1:
                payload["reply_markup"] = reply_markup
            await self._call("sendMessage", payload)

    async def answer_callback_query(self, callback_query_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        await self._call("answerCallbackQuery", payload)

    async def get_file(self, file_id: str) -> dict[str, Any]:
        result = await self._call("getFile", {"file_id": file_id})
        if not isinstance(result, dict) or not result.get("file_path"):
            raise PfaTelegramError("getFile", "no file path")
        return result

    async def download_file(self, file_path: str, max_bytes: int) -> bytes:
        """Download a file returned by getFile; refuse anything larger than ``max_bytes``."""
        url = f"{self._base_url}/file/bot{self._token}/{file_path}"
        data = bytearray()
        try:
            async with self._client().stream("GET", url) as response:
                if response.status_code != 200:
                    raise PfaTelegramError("download", f"HTTP {response.status_code}")
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > max_bytes:
                        raise PfaTelegramError("download", "file too large")
        except httpx.HTTPError:
            raise PfaTelegramError("download") from None
        return bytes(data)

    async def send_document(
        self,
        chat_id: int,
        filename: str,
        data: bytes,
        mime: str = "application/octet-stream",
        caption: str | None = None,
    ) -> None:
        payload: dict[str, Any] = {"chat_id": str(chat_id)}
        if caption:
            payload["caption"] = caption
        await self._call("sendDocument", payload, files={"document": (filename, data, mime)})

    async def send_invoice(
        self,
        chat_id: int,
        title: str,
        description: str,
        payload: str,
        prices: list[dict[str, Any]],
        currency: str = "XTR",
        subscription_period: int | None = None,
    ) -> None:
        """Send an invoice message. Stars ("XTR") need no provider token."""
        body: dict[str, Any] = {
            "chat_id": chat_id,
            "title": title,
            "description": description,
            "payload": payload,
            "provider_token": "",
            "currency": currency,
            "prices": prices,
        }
        if subscription_period is not None:
            body["subscription_period"] = subscription_period
        await self._call("sendInvoice", body)

    async def create_invoice_link(
        self,
        title: str,
        description: str,
        payload: str,
        prices: list[dict[str, Any]],
        currency: str = "XTR",
        subscription_period: int | None = None,
    ) -> str:
        """Create a reusable invoice link; with ``subscription_period`` it renews monthly."""
        body: dict[str, Any] = {
            "title": title,
            "description": description,
            "payload": payload,
            "provider_token": "",
            "currency": currency,
            "prices": prices,
        }
        if subscription_period is not None:
            body["subscription_period"] = subscription_period
        result = await self._call("createInvoiceLink", body)
        if not isinstance(result, str) or not result:
            raise PfaTelegramError("createInvoiceLink", "no link")
        return result

    async def answer_pre_checkout_query(
        self, pre_checkout_query_id: str, ok: bool, error_message: str | None = None
    ) -> None:
        payload: dict[str, Any] = {"pre_checkout_query_id": pre_checkout_query_id, "ok": ok}
        if not ok:
            payload["error_message"] = error_message or "Payment could not be verified."
        await self._call("answerPreCheckoutQuery", payload)

    async def set_webhook(self, url: str, secret_token: str | None = None) -> None:
        payload: dict[str, Any] = {"url": url, "allowed_updates": ALLOWED_UPDATES}
        if secret_token:
            payload["secret_token"] = secret_token
        await self._call("setWebhook", payload)

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
