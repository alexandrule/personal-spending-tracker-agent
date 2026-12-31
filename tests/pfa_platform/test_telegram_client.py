import json
import logging
from decimal import Decimal

import httpx
import pytest

from app.services.pfa.rate_limit import ChatRateLimiter
from app.services.pfa.telegram_client import PfaTelegramClient, PfaTelegramError, split_text
from app.services.pfa.texts import fmt_money, fmt_number, lang_from_code, parse_amount

TOKEN = "123456789:AAE-secret_TOKEN-value"


def client_with(handler) -> tuple[PfaTelegramClient, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(record))
    return PfaTelegramClient(TOKEN, http_client=http), requests


def ok(result=True) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "result": result})


async def test_send_message_with_reply_markup() -> None:
    client, requests = client_with(lambda request: ok())
    markup = {"inline_keyboard": [[{"text": "Da", "callback_data": "ob:vat:1"}]]}
    await client.send_message(42, "Ești plătitor de TVA?", markup)
    (request,) = requests
    assert str(request.url) == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    body = json.loads(request.content)
    assert body == {
        "chat_id": 42,
        "text": "Ești plătitor de TVA?",
        "disable_web_page_preview": True,
        "reply_markup": markup,
    }


async def test_invoice_calls_use_stars_without_a_provider_token() -> None:
    client, requests = client_with(
        lambda request: ok("https://t.me/$link") if "Link" in request.url.path else ok()
    )
    prices = [{"label": "Abonament lunar", "amount": 600}]
    link = await client.create_invoice_link(
        title="t", description="d", payload="p", prices=prices, subscription_period=2_592_000
    )
    await client.send_invoice(42, title="t", description="d", payload="p", prices=prices)
    await client.answer_pre_checkout_query("pq", ok=True)
    await client.answer_pre_checkout_query("pq", ok=False, error_message="nu")
    await client.answer_callback_query("cb")
    await client.set_webhook("https://example.test/pfa/telegram/webhook", "s3cret")
    assert link == "https://t.me/$link"
    bodies = [json.loads(r.content) for r in requests]
    assert bodies[0]["currency"] == "XTR" and bodies[0]["provider_token"] == ""
    assert bodies[0]["subscription_period"] == 2_592_000
    assert bodies[1] == {
        "chat_id": 42,
        "title": "t",
        "description": "d",
        "payload": "p",
        "provider_token": "",
        "currency": "XTR",
        "prices": prices,
    }
    assert bodies[2] == {"pre_checkout_query_id": "pq", "ok": True}
    assert bodies[3] == {"pre_checkout_query_id": "pq", "ok": False, "error_message": "nu"}
    assert bodies[5] == {
        "url": "https://example.test/pfa/telegram/webhook",
        "allowed_updates": ["message", "callback_query", "pre_checkout_query"],
        "secret_token": "s3cret",
    }


async def test_send_document_is_multipart_and_download_enforces_the_limit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getFile"):
            return ok({"file_id": "f", "file_path": "photos/file_1.jpg", "file_size": 2000})
        if "/file/bot" in request.url.path:
            return httpx.Response(200, content=b"x" * 2000)
        return ok()

    client, requests = client_with(handler)
    await client.send_document(42, "registre-2026.pdf", b"%PDF-bytes", "application/pdf", "Gata")
    sent = requests[0]
    assert sent.headers["content-type"].startswith("multipart/form-data")
    assert b'filename="registre-2026.pdf"' in sent.content and b"%PDF-bytes" in sent.content

    info = await client.get_file("f")
    assert await client.download_file(info["file_path"], max_bytes=5000) == b"x" * 2000
    assert requests[-1].url.path == f"/file/bot{TOKEN}/photos/file_1.jpg"
    with pytest.raises(PfaTelegramError, match="file too large"):
        await client.download_file(info["file_path"], max_bytes=1000)


async def test_token_never_appears_in_errors_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot connect to {request.url}", request=request)

    with caplog.at_level(logging.DEBUG):
        broken, _ = client_with(refuse)
        with pytest.raises(PfaTelegramError) as network_error:
            await broken.send_message(42, "salut")
        with pytest.raises(PfaTelegramError) as download_error:
            await broken.download_file("photos/file_1.jpg", 10)
        rejecting, _ = client_with(
            lambda request: httpx.Response(
                400, json={"ok": False, "description": "Bad Request: chat not found"}
            )
        )
        with pytest.raises(PfaTelegramError) as api_error:
            await rejecting.send_message(42, "salut")
        working, _ = client_with(lambda request: ok())
        await working.send_message(42, "salut")  # httpx logs the request URL at INFO

    assert str(api_error.value) == "Telegram sendMessage failed: Bad Request: chat not found"
    for error in (network_error.value, download_error.value, api_error.value):
        assert TOKEN not in str(error) and TOKEN not in repr(error)
        assert error.__cause__ is None
    # The httpx error (whose text holds the URL) is cut out of the traceback chain.
    assert network_error.value.__suppress_context__ and download_error.value.__suppress_context__
    assert TOKEN not in repr(working)
    assert "bot<redacted>/sendMessage" in caplog.text
    assert TOKEN not in caplog.text and "AAE-secret" not in caplog.text


def test_long_replies_are_split_on_line_breaks() -> None:
    text = "\n".join(f"rând {i} " + "x" * 90 for i in range(100))
    parts = split_text(text, limit=1000)
    assert all(len(part) <= 1000 for part in parts)
    assert "\n".join(parts) == text


def test_romanian_and_english_formats() -> None:
    assert fmt_number(Decimal("1234.5"), "ro") == "1.234,50"
    assert fmt_number(Decimal("1234567.891"), "ro") == "1.234.567,89"
    assert fmt_money(Decimal(4200), "ro", "RON") == "4.200,00 RON"
    assert fmt_money(Decimal(4200), "en", "MDL") == "4,200.00 MDL"
    assert fmt_money(Decimal(100), "ro", "EUR") == "100,00 EUR"
    assert [lang_from_code(code) for code in ("ro", "en-US", "hu", None)] == ["ro", "en", "ro", "ro"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("497,50", "497.50"),
        ("1.234,56", "1234.56"),
        ("1,234.56", "1234.56"),
        ("1234.56", "1234.56"),
        ("1.234", "1234"),
        ("45 lei", "45"),
        ("2 500 RON", "2500"),
        ("hartie 45 lei", None),
        ("0", None),
        ("da", None),
    ],
)
def test_parse_amount(text: str, expected: str | None) -> None:
    assert parse_amount(text) == (Decimal(expected) if expected else None)


def test_rate_limiter_window() -> None:
    clock = [0.0]
    limiter = ChatRateLimiter(per_minute=2, clock=lambda: clock[0])
    assert [limiter.check(1) for _ in range(4)] == ["ok", "ok", "notify", "drop"]
    assert limiter.check(2) == "ok"
    clock[0] = 60.0
    assert limiter.check(1) == "ok"
