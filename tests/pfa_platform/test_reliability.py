import logging

import pytest
from sqlalchemy import func, select

from app.models.pfa_document import PfaDocument
from app.models.pfa_record import PfaRecord
from app.models.pfa_telegram_update import PfaTelegramUpdate
from app.services.pfa.bot_service import PfaUpdateFailed
from app.services.pfa.rate_limit import ChatRateLimiter
from tests.pfa_platform.conftest import Bot, fake_read_receipt_image, make_core

ANA, BOB = 1001, 2002


def count(bot: Bot, model) -> int:
    return bot.db.scalar(select(func.count()).select_from(model))


async def test_the_same_update_is_processed_once(bot: Bot) -> None:
    await bot.onboard(ANA)
    update = bot.message_update(ANA, text="laptop 4200")
    assert (await bot.send(update)).action == "saved"
    replies = len(bot.telegram.calls)
    again = await bot.send(update)
    assert (again.ignored, again.action) == (True, "duplicate")
    assert count(bot, PfaRecord) == 1
    assert len(bot.telegram.calls) == replies


async def test_failure_before_saving_releases_the_claim_so_the_retry_works(
    bot: Bot, caplog: pytest.LogCaptureFixture
) -> None:
    await bot.onboard(ANA)
    update = bot.message_update(ANA, text="boom 9876 secret-words")
    replies = len(bot.telegram.calls)
    with caplog.at_level(logging.DEBUG), pytest.raises(PfaUpdateFailed):
        await bot.send(update)
    assert count(bot, PfaRecord) == 0
    assert len(bot.telegram.calls) == replies
    claimed = set(bot.db.scalars(select(PfaTelegramUpdate.update_id)))
    assert update["update_id"] not in claimed
    # The log names the failure but never what the user wrote.
    assert "ValueError" in caplog.text
    assert "secret-words" not in caplog.text and "9876" not in caplog.text

    update["message"]["text"] = "laptop 4200"  # Telegram retries the same update id
    assert (await bot.send(update)).action == "saved"
    assert count(bot, PfaRecord) == 1


async def test_failure_while_reading_a_photo_leaves_no_file_behind(db_session, tmp_path) -> None:
    attempts = []

    async def flaky_reader(data, mime, today, lei_means="RON"):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("ocr crashed")
        return await fake_read_receipt_image(data, mime, today)

    bot = Bot(db_session, tmp_path / "pfa", core=make_core(read_receipt_image=flaky_reader))
    await bot.onboard(ANA)
    bot.telegram.files["p"] = b"receipt bytes"
    update = bot.message_update(ANA, photo=[{"file_id": "p", "file_size": 13}])
    with pytest.raises(PfaUpdateFailed):
        await bot.send(update)
    assert count(bot, PfaDocument) == 0
    assert [p for p in bot.storage.base_dir.rglob("*") if p.is_file()] == []
    assert (await bot.send(update)).action == "saved"
    assert count(bot, PfaDocument) == 1


async def test_reply_failure_after_saving_never_reprocesses_the_update(bot: Bot) -> None:
    await bot.onboard(ANA)
    bot.telegram.fail.add("sendMessage")
    update = bot.message_update(ANA, text="laptop 4200")
    response = await bot.send(update)
    assert response.action == "saved"
    assert count(bot, PfaRecord) == 1
    bot.telegram.fail.clear()
    assert (await bot.send(update)).ignored
    assert count(bot, PfaRecord) == 1


async def test_logs_never_contain_text_amounts_or_names(
    bot: Bot, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        await bot.onboard(ANA)
        await bot.text(ANA, "laptop 4321 factura 777")
        await bot.photo(ANA, b"receipt-file-contents")
        await bot.text(ANA, "/export")
    for private in ("laptop", "4321", "4.321", "777", "receipt-file-contents", "Ana"):
        assert private not in caplog.text


async def test_per_chat_rate_limit_drops_with_one_polite_reply(db_session, tmp_path) -> None:
    clock = [0.0]
    limiter = ChatRateLimiter(per_minute=5, clock=lambda: clock[0])
    bot = Bot(db_session, tmp_path / "pfa", rate_limiter=limiter)
    await bot.onboard(ANA)  # 4 updates
    assert (await bot.text(ANA, "laptop 1")).action == "saved"  # the 5th
    before = len(bot.telegram.texts(ANA))

    first = await bot.text(ANA, "laptop 2")
    assert (first.ignored, first.action) == (True, "rate_limited")
    assert bot.telegram.last_text(ANA) == (
        "Prea multe mesaje într-un minut. Te rog așteaptă puțin și trimite din nou."
    )
    for _ in range(10):
        assert (await bot.text(ANA, "laptop 3")).action == "rate_limited"
    assert len(bot.telegram.texts(ANA)) == before + 1  # one polite reply, then silence
    assert count(bot, PfaRecord) == 1
    # Dropped updates are not claimed, other chats are not affected, payments always pass.
    assert count(bot, PfaTelegramUpdate) == 5
    await bot.text(BOB, "/start")
    assert "1/3" in bot.telegram.last_text(BOB)
    assert (await bot.pay(ANA)).action == "payment_recorded"

    clock[0] = 61.0
    assert (await bot.text(ANA, "laptop 4")).action == "saved"


async def test_end_to_end_new_user_to_export_round_trips(bot: Bot) -> None:
    """A brand-new user: /start, three taps, three entries, one photo, /export."""
    await bot.text(ANA, "/start")
    await bot.tap(ANA, "ob:regime:sistem_real")
    await bot.tap(ANA, "ob:vat:0")
    await bot.tap(ANA, "ob:insurance:0")
    await bot.text(ANA, "laptop 4200 factura 1234")
    await bot.text(ANA, "incasat 1500 factura 12")
    await bot.text(ANA, "licenta 100 EUR")
    await bot.photo(ANA, b"\xff\xd8 receipt")
    await bot.text(ANA, "/export")

    # Nine things the user does; each gets its answer in the same round trip.
    assert bot.updates_sent == 9
    assert count(bot, PfaRecord) == 4
    xlsx, pdf = bot.telegram.of("sendDocument")
    assert xlsx["data"] == b"XLSX Ana Pop ['4', '1', '2', '3']"  # by date, then number
    assert pdf["filename"] == "registre-2026.pdf"
    methods = [name for name, _ in bot.telegram.calls]
    assert {m: methods.count(m) for m in sorted(set(methods))} == {
        "answerCallbackQuery": 3,
        "download": 1,
        "getFile": 1,
        "sendDocument": 2,
        "sendMessage": 8,
    }
