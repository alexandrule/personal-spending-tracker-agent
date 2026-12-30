from datetime import date
from decimal import Decimal

from sqlalchemy import select

from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from tests.pfa_platform.conftest import Bot

ANA = 1001


def records(bot: Bot) -> list[PfaRecord]:
    return list(bot.db.scalars(select(PfaRecord).order_by(PfaRecord.seq)))


async def test_onboarding_happy_path_in_romanian(bot: Bot) -> None:
    await bot.text(ANA, "/start")
    assert "1/3 · Cum este impozitat PFA-ul tău?" in bot.telegram.last_text()
    assert [b["text"] for b in bot.telegram.last_buttons()] == [
        "Sistem real",
        "Normă de venit",
        "Nu știu",
    ]
    await bot.tap(ANA, "ob:regime:sistem_real")
    assert bot.telegram.last_text() == "2/3 · Ești plătitor de TVA?"
    assert [b["text"] for b in bot.telegram.last_buttons()] == ["Da", "Nu"]
    await bot.tap(ANA, "ob:vat:1")
    assert bot.telegram.last_text() == "3/3 · Ești și angajat sau pensionar?"
    await bot.tap(ANA, "ob:insurance:1")
    assert bot.telegram.last_text().startswith("Gata! Trimite prima cheltuială, de exemplu:")
    assert "\n" not in bot.telegram.last_text()

    user = bot.db.scalar(select(PfaUser))
    assert (user.language, user.regime, user.vat_payer, user.has_other_insurance) == (
        "ro",
        "sistem_real",
        True,
        True,
    )
    assert user.onboarding_state == "done"
    assert user.display_name == "Ana Pop"
    # Three taps after /start: four updates in all, every tap acknowledged.
    assert bot.updates_sent == 4
    assert len(bot.telegram.of("answerCallbackQuery")) == 3


async def test_onboarding_happy_path_in_english(bot: Bot) -> None:
    await bot.text(ANA, "/start", lang="en-GB")
    assert "1/3 · How is your PFA taxed?" in bot.telegram.last_text()
    await bot.tap(ANA, "ob:regime:unknown")
    assert bot.telegram.last_text() == "2/3 · Are you registered for VAT?"
    assert [b["text"] for b in bot.telegram.last_buttons()] == ["Yes", "No"]
    await bot.tap(ANA, "ob:vat:0")
    await bot.tap(ANA, "ob:insurance:0")
    assert bot.telegram.last_text().startswith("Done! Send your first expense")
    assert "ask your accountant" in bot.telegram.last_text()  # the "I don't know" note
    user = bot.db.scalar(select(PfaUser))
    assert (user.language, user.regime, user.vat_payer) == ("en", "unknown", False)


async def test_first_message_of_any_kind_starts_onboarding_and_entries_wait(bot: Bot) -> None:
    await bot.text(ANA, "laptop 4200")
    assert "1/3" in bot.telegram.last_text()
    await bot.text(ANA, "laptop 4200")
    assert "Mai întâi răspunde" in bot.telegram.last_text()
    assert records(bot) == []
    # A stale or out-of-order tap changes nothing.
    await bot.tap(ANA, "ob:insurance:1")
    assert bot.db.scalar(select(PfaUser)).onboarding_state == "regime"


async def test_text_entry_is_saved_and_confirmed_in_one_line(bot: Bot) -> None:
    await bot.onboard(ANA)
    response = await bot.text(ANA, "laptop 4200 factura 1234")
    assert response.action == "saved"
    assert bot.telegram.last_text() == (
        "Trecut în registru: 4.200,00 lei · echipamente · deductibil integral · "
        "factură 1234 · 14.03.2026 · nr. 1"
    )
    (record,) = records(bot)
    assert record.status == "active"
    assert record.amount_ron == Decimal("4200.00")
    assert (record.kind, record.category, record.deductibility) == ("expense", "echipamente", "full")
    assert (record.doc_type, record.doc_number, record.date) == ("factura", "1234", date(2026, 3, 14))
    assert (record.source, record.raw_text, record.seq) == ("text", "laptop 4200 factura 1234", 1)


async def test_english_reply_uses_english_number_format(bot: Bot) -> None:
    await bot.onboard(ANA, lang="en")
    await bot.text(ANA, "laptop 4200 factura 1234", lang="en")
    assert bot.telegram.last_text() == (
        "Filed: 4,200.00 RON · echipamente · fully deductible · invoice 1234 · 2026-03-14 · no. 1"
    )


async def test_income_entry(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "incasat 1500 factura 12")
    assert bot.telegram.last_text() == (
        "Trecut în registru: încasare 1.500,00 lei · factură 12 · 14.03.2026 · nr. 1"
    )
    assert records(bot)[0].kind == "income"


async def test_several_entries_in_one_message_are_all_saved_and_listed(bot: Bot) -> None:
    await bot.onboard(ANA)
    before = len(bot.telegram.texts())
    await bot.text(ANA, "hartie 45.5; toner 120; incasat 1234.56")
    assert len(bot.telegram.texts()) == before + 1
    reply = bot.telegram.last_text()
    assert reply.startswith("Trecut în registru (3):")
    assert "• 45,50 lei · echipamente" in reply
    assert "• 120,00 lei" in reply
    assert "• încasare 1.234,56 lei" in reply
    assert [r.seq for r in records(bot)] == [1, 2, 3]
    assert all(r.status == "active" for r in records(bot))


async def test_chatter_is_not_filed(bot: Bot) -> None:
    await bot.onboard(ANA)
    response = await bot.text(ANA, "salut, ce faci?")
    assert response.action == "not_an_entry"
    assert "N-am găsit aici o sumă" in bot.telegram.last_text()
    assert records(bot) == []


async def test_unsure_entry_waits_for_the_button(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "? ceva 10")
    assert bot.telegram.last_text().startswith("Este o cheltuială a PFA-ului?")
    assert "nr. 1 · 10,00 lei · ceva" in bot.telegram.last_text()
    assert [b["callback_data"] for b in bot.telegram.last_buttons()] == ["rc:1:ok", "rc:1:no"]
    assert records(bot)[0].status == "pending"

    await bot.tap(ANA, "rc:1:ok")
    assert records(bot)[0].status == "active"
    assert records(bot)[0].pending is None
    assert bot.telegram.last_text().startswith("Trecut în registru: 10,00 lei · echipamente")
    # The same button pressed again does nothing.
    await bot.tap(ANA, "rc:1:ok")
    assert bot.telegram.of("answerCallbackQuery")[-1]["text"] == (
        "Întrebarea aceasta nu mai este activă."
    )


async def test_unsure_entry_can_be_dropped(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "? ceva 10")
    await bot.tap(ANA, "rc:1:no")
    assert bot.telegram.last_text() == "Am renunțat la nr. 1."
    assert records(bot)[0].status == "deleted"


async def test_business_use_question_full(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "telefon 100")
    assert bot.telegram.last_text().startswith("Folosești telefonul doar pentru activitate?")
    assert [b["text"] for b in bot.telegram.last_buttons()] == [
        "100% activitate",
        "Uz mixt",
        "Personal",
    ]
    await bot.tap(ANA, "rc:1:full")
    assert bot.telegram.last_text() == (
        "Trecut în registru: 100,00 lei · telefonie · deductibil integral · 14.03.2026 · nr. 1"
    )


async def test_business_use_question_mixed_asks_for_the_share(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "telefon 100")
    await bot.tap(ANA, "rc:1:mixed")
    assert bot.telegram.last_text().startswith("Ce parte este pentru activitate?")
    assert [b["text"] for b in bot.telegram.last_buttons()] == ["25%", "50%", "75%"]
    assert records(bot)[0].status == "pending"
    await bot.tap(ANA, "rc:1:p50")
    record = records(bot)[0]
    assert (record.status, record.deductibility, record.share) == (
        "active",
        "limited",
        Decimal("0.5000"),
    )
    assert "deductibil 50%" in bot.telegram.last_text()


async def test_business_use_question_personal_is_not_deductible(bot: Bot) -> None:
    await bot.onboard(ANA, lang="en")
    await bot.text(ANA, "telefon 100", lang="en")
    assert bot.telegram.last_text().startswith("Do you use the phone only for the business?")
    await bot.tap(ANA, "rc:1:personal", lang="en")
    record = records(bot)[0]
    assert (record.status, record.deductibility, record.share) == ("active", "none", Decimal(0))
    assert "not deductible" in bot.telegram.last_text()


async def test_unsure_then_business_use_are_asked_one_after_the_other(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "? telefon 100")
    assert records(bot)[0].pending["stages"] == ["confirm", "use"]
    await bot.tap(ANA, "rc:1:ok")
    assert bot.telegram.last_text().startswith("Folosești telefonul")
    await bot.tap(ANA, "rc:1:full")
    assert records(bot)[0].status == "active"


async def test_foreign_currency_with_a_rate_is_converted(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "licenta 100 EUR")
    record = records(bot)[0]
    assert record.status == "active"
    assert record.amount_ron == Decimal("500.00")
    assert (record.original_amount, record.original_currency) == (Decimal("100.00"), "EUR")
    assert record.fx_rate == Decimal("5.0000")
    assert bot.telegram.last_text() == (
        "Trecut în registru: 500,00 lei · echipamente · deductibil integral · 14.03.2026 · "
        "100,00 EUR × 5,0000 · nr. 1"
    )


async def test_foreign_currency_without_a_rate_asks_for_lei(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "licenta 100 USD")
    assert bot.telegram.last_text().startswith(
        "Nu am găsit cursul BNR pentru USD din 14.03.2026. Cât a fost în lei?"
    )
    assert "nr. 1 · 100,00 USD" in bot.telegram.last_text()
    record = records(bot)[0]
    assert (record.status, record.amount_ron) == ("pending", Decimal("0.00"))

    await bot.text(ANA, "1.234,50")
    record = records(bot)[0]
    assert record.status == "active"
    assert record.amount_ron == Decimal("1234.50")
    assert record.fx_rate == Decimal("12.345000")
    assert record.category == "echipamente"
    assert bot.telegram.last_text().startswith("Trecut în registru: 1.234,50 lei · echipamente")


async def test_unsupported_message_kinds_get_a_hint(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.send(bot.message_update(ANA, sticker={"file_id": "s"}))
    assert bot.telegram.last_text() == "Pot citi doar text, poze și PDF-uri."


async def test_group_chats_are_ignored(bot: Bot) -> None:
    update = bot.message_update(ANA, text="/start")
    update["message"]["chat"]["type"] = "group"
    response = await bot.send(update)
    assert response.ignored
    assert bot.telegram.calls == []
