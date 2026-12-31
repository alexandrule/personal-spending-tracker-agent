"""The bot routes every user through their own country and never mixes two countries."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.pfa.countries import Regime
from app.pfa.types import Entry, Treatment
from app.services.pfa.core import PfaCore
from tests.pfa_platform.conftest import (
    Bot,
    fake_read_message,
    fake_read_receipt_image,
    make_core,
    make_country,
)

ANA, BOB = 1001, 2002  # Ana works in Romania, Bob in the made-up second country


def zed_classify(entry: Entry, profile) -> Treatment:
    assert profile.country == "ZZ" and profile.regime == "simplu"
    assert entry.currency == "ZZD"
    return Treatment(
        category="zz_cat",
        label_ro="categorie zed",
        deductibility="limited",
        share=Decimal("0.4"),
        source="Zed Tax Code s. 1",
    )


def ro_classify(entry: Entry, profile) -> Treatment:
    assert profile.country == "RO" and entry.currency == "RON"
    return Treatment(category="ro_cat", label_ro="categorie ro", deductibility="full", share=Decimal(1))


def two_countries() -> tuple[PfaCore, list[tuple[str, str]]]:
    rate_calls: list[tuple[str, str]] = []

    async def rate(currency: str, on_date: date, base: str) -> Decimal | None:
        rate_calls.append((currency, base))
        return {"RON": Decimal(5), "ZZD": Decimal(2)}[base]

    romania = make_country(classify=ro_classify)
    zedland = make_country(
        "ZZ",
        name_ro="Zedlanda",
        name_en="Zedland",
        book_currency="ZZD",
        lei_means="ZZD",
        fx_base="ZZD",
        regimes=(Regime("simplu", "Regim simplu", "Simple regime"),),
        regime_question_ro="Ce regim ai în Zedlanda?",
        regime_question_en="",
        currency_label_ro=None,
        currency_label_en=None,
        onboarding=("regime",),
        classify=zed_classify,
        build_journal=lambda records, year: ("zz-journal", year, list(records)),
        build_fiscal_register=lambda records, profile: ("zz-register", list(records), profile),
        estimate_taxes=lambda register, profile: ("zz-taxes", profile),
        export_xlsx=lambda journal, register, taxes, holder: b"ZZ-XLSX " + journal[0].encode(),
        export_pdf=lambda journal, register, taxes, holder: b"ZZ-PDF",
        year_summary_text=lambda register, taxes, lang: (
            f"ZZ SUMMARY {register[2].country} {[r.amount for r in register[1]]}"
        ),
    )
    core = PfaCore(
        read_message=fake_read_message,
        read_receipt_image=fake_read_receipt_image,
        rate=rate,
        countries={"RO": romania, "ZZ": zedland},
    )
    return core, rate_calls


async def onboard_both(bot: Bot) -> None:
    await bot.text(ANA, "/start")
    await bot.tap(ANA, "ob:country:RO")
    await bot.tap(ANA, "ob:regime:sistem_real")
    await bot.tap(ANA, "ob:vat:0")
    await bot.tap(ANA, "ob:insurance:0")
    await bot.text(BOB, "/start")
    await bot.tap(BOB, "ob:country:ZZ")
    await bot.tap(BOB, "ob:regime:simplu")


def user(bot: Bot, chat_id: int) -> PfaUser:
    return bot.db.scalar(select(PfaUser).where(PfaUser.telegram_chat_id == chat_id))


def records_of(bot: Bot, chat_id: int) -> list[PfaRecord]:
    owner = user(bot, chat_id)
    return list(
        bot.db.scalars(select(PfaRecord).where(PfaRecord.user_id == owner.id).order_by(PfaRecord.seq))
    )


async def test_one_country_skips_the_country_question(bot: Bot) -> None:
    await bot.text(ANA, "/start")
    assert "1/3 · Cum este impozitat PFA-ul tău?" in bot.telegram.last_text()
    assert "țară" not in bot.telegram.last_text()
    assert user(bot, ANA).country == "RO"


async def test_two_countries_ask_the_country_first_then_that_countrys_questions(
    db_session: Session, tmp_path: Path
) -> None:
    core, _ = two_countries()
    bot = Bot(db_session, tmp_path / "pfa", core=core)
    await bot.text(ANA, "/start")
    assert "1/4 · În ce țară îți desfășori activitatea?" in bot.telegram.last_text()
    assert [b["text"] for b in bot.telegram.last_buttons()] == ["România", "Zedlanda"]
    # Nothing can be filed before the country is known.
    await bot.text(ANA, "hartie 45 lei")
    assert db_session.scalar(select(PfaRecord)) is None
    await bot.tap(ANA, "ob:country:RO")
    assert bot.telegram.last_text() == "2/4 · Cum este impozitat PFA-ul tău?"

    await bot.text(BOB, "/start", lang="en")
    assert [b["text"] for b in bot.telegram.last_buttons(BOB)] == ["Romania", "Zedland"]
    await bot.tap(BOB, "ob:country:ZZ", lang="en")
    # Zedland asks only for the regime, with its own regimes (and the generic question in
    # English, because it gave no English wording).
    assert bot.telegram.last_text(BOB) == "2/2 · How is your activity taxed?"
    assert [b["text"] for b in bot.telegram.last_buttons(BOB)] == ["Simple regime", "I don't know"]
    # A regime of another country is refused.
    await bot.tap(BOB, "ob:regime:sistem_real", lang="en")
    assert user(bot, BOB).onboarding_state == "regime"
    await bot.tap(BOB, "ob:regime:simplu", lang="en")
    bob = user(bot, BOB)
    assert (bob.country, bob.regime, bob.onboarding_state) == ("ZZ", "simplu", "done")
    assert bot.telegram.last_text(BOB).startswith("Done!")


async def test_each_user_is_read_classified_converted_and_exported_by_their_own_country(
    db_session: Session, tmp_path: Path
) -> None:
    core, rate_calls = two_countries()
    bot = Bot(db_session, tmp_path / "pfa", core=core)
    await onboard_both(bot)

    await bot.text(ANA, "hartie 45 lei")
    await bot.text(BOB, "hartie 45 lei")
    (ana_record,) = records_of(bot, ANA)
    (bob_record,) = records_of(bot, BOB)
    assert (ana_record.book_currency, ana_record.category, ana_record.share) == ("RON", "ro_cat", 1)
    assert (bob_record.book_currency, bob_record.category) == ("ZZD", "zz_cat")
    assert bob_record.share == Decimal("0.4")
    assert "45,00 lei · categorie ro" in bot.telegram.last_text(ANA)
    assert "45,00 ZZD · categorie zed · deductibil 40%" in bot.telegram.last_text(BOB)
    assert "Temei: Zed Tax Code s. 1" in bot.telegram.last_text(BOB)

    # The same foreign amount is converted with each country's own rate base.
    await bot.text(ANA, "licenta 100 EUR")
    await bot.text(BOB, "licenta 100 EUR")
    assert rate_calls == [("EUR", "RON"), ("EUR", "ZZD")]
    assert records_of(bot, ANA)[1].amount == Decimal("500.00")
    assert records_of(bot, BOB)[1].amount == Decimal("200.00")
    # Romanian lei are a foreign currency for Bob, and the other way round.
    await bot.text(BOB, "taxi 10 RON")
    assert rate_calls[-1] == ("RON", "ZZD")
    assert records_of(bot, BOB)[2].original_currency == "RON"

    await bot.text(ANA, "/registru")
    await bot.text(BOB, "/registru")
    assert bot.telegram.last_text(ANA).startswith("SUMMARY ro 2026 ids=['1', '2']")
    assert bot.telegram.last_text(BOB).startswith(
        "ZZ SUMMARY ZZ [Decimal('45.00'), Decimal('200.00'), Decimal('20.00')]"
    )
    await bot.text(ANA, "/export")
    await bot.text(BOB, "/export")
    ana_files = [d["data"] for d in bot.telegram.of("sendDocument", ANA)]
    bob_files = [d["data"] for d in bot.telegram.of("sendDocument", BOB)]
    assert ana_files[0].startswith(b"XLSX ") and ana_files[1].startswith(b"PDF ")
    assert bob_files == [b"ZZ-XLSX zz-journal", b"ZZ-PDF"]


async def test_a_user_of_a_country_without_rules_gets_nothing_filed(
    db_session: Session, tmp_path: Path
) -> None:
    core, _ = two_countries()
    bot = Bot(db_session, tmp_path / "pfa", core=core)
    await onboard_both(bot)
    await bot.text(BOB, "hartie 45 lei")

    # The same database served by a build that only knows Romania.
    bot.service.core = make_core()
    for message in ("hartie 45 lei", "/registru", "/export"):
        response = await bot.text(BOB, message)
        assert response.action == "country_unavailable"
        assert bot.telegram.last_text(BOB).startswith(
            "Regulile pentru țara ta nu sunt disponibile acum"
        )
    assert len(records_of(bot, BOB)) == 1  # never filed under Romania's rules
    assert bot.telegram.of("sendDocument", BOB) == []
    # The user can still take the data out and delete the account.
    assert (await bot.text(BOB, "/datele_mele")).action == "my_data"
    # Ana is not affected.
    assert (await bot.text(ANA, "hartie 45 lei")).action == "saved"
