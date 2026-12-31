"""The bot with the real core for an IT Park resident: sign-up with the headcount,
/angajati, invoices and receipts (never counted twice), notes, dividends, a
foreign-currency invoice at the saved BNM rate, and other users left as they were."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.pfa import fx
from app.services.pfa.core import load_core
from tests.pfa_platform.conftest import Bot

ANA, ION, VERA = 1001, 2002, 3003  # Ana: Romania; Ion: IT Park resident; Vera: antreprenor
TODAY = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, 9, 30, tzinfo=UTC)
BNM = Path(__file__).parent / "fixtures" / "bnm_2026-12-30.xml"
BNR = Path(__file__).parents[1] / "pfa" / "fixtures" / "nbrfxrates2026.xml"
D = Decimal
REGIME = "rezident_it_park"


@pytest.fixture()
def bot(db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bot:
    async def bnm(url: str) -> str:
        return BNM.read_text(encoding="utf-8")

    async def bnr(url: str) -> str:
        return BNR.read_text(encoding="utf-8")

    monkeypatch.setattr(fx, "_bnm_default", fx.BnmRates(bnm, today=lambda: TODAY))
    monkeypatch.setattr(fx, "_default", fx.BnrRates(bnr, today=lambda: TODAY))
    made = Bot(db_session, tmp_path / "pfa", core=load_core())
    made.now = NOW
    return made


def user(bot: Bot, chat_id: int) -> PfaUser:
    return bot.db.scalar(select(PfaUser).where(PfaUser.telegram_chat_id == chat_id))


def records_of(bot: Bot, chat_id: int) -> list[PfaRecord]:
    owner = user(bot, chat_id)
    return list(
        bot.db.scalars(
            select(PfaRecord).where(PfaRecord.user_id == owner.id).order_by(PfaRecord.seq)
        )
    )


async def sign_up(bot: Bot, chat_id: int = ION, employees: str = "2", lang: str = "ro") -> None:
    await bot.text(chat_id, "/start", lang)
    await bot.tap(chat_id, "ob:country:MD", lang)
    await bot.tap(chat_id, f"ob:regime:{REGIME}", lang)
    await bot.tap(chat_id, f"ob:employees:{employees}", lang)


def taxes_of(bot: Bot, chat_id: int = ION, year: int = 2026):
    return bot.service._books(user(bot, chat_id), year)[2]


async def test_sign_up_offers_the_regime_and_asks_the_headcount_once(bot: Bot) -> None:
    await bot.text(ION, "/start")
    await bot.tap(ION, "ob:country:MD")
    labels = [b["text"] for b in bot.telegram.last_buttons(ION)]
    assert "Rezident Moldova IT Park" in labels and len(labels) == 7
    response = await bot.tap(ION, f"ob:regime:{REGIME}")
    assert response.action == "onboarding"
    question = bot.telegram.last_text(ION)
    assert question.startswith("3/3 · Câți angajați au lucrat cel puțin o zi luna aceasta")
    assert "Te numeri și tu, dacă ești angajat al societății" in question
    assert [b["callback_data"] for b in bot.telegram.last_buttons(ION)][:3] == [
        "ob:employees:0",
        "ob:employees:1",
        "ob:employees:2",
    ]
    response = await bot.tap(ION, "ob:employees:2")
    assert response.action == "onboarding_done"
    done = bot.telegram.last_text(ION)
    assert done.startswith("Gata! Trimite prima factură emisă")
    # Said once, plainly: the company still keeps its accounting and files the IU17.
    assert done.count("IU17") == 1
    assert "își ține în continuare contabilitatea și depune singură IU17" in done
    assert "evidență de lucru și o estimare" in done and "/angajati" in done
    ion = user(bot, ION)
    assert (ion.regime, ion.employees, ion.onboarding_state) == (REGIME, {"2026-12": 2}, "done")
    assert bot.service._profile(ion, 2026).headcount == (("2026-12", 2),)


async def test_the_headcount_can_be_typed_and_the_question_is_in_english_too(bot: Bot) -> None:
    await bot.text(ION, "/start", "en")
    await bot.tap(ION, "ob:country:MD", "en")
    await bot.tap(ION, f"ob:regime:{REGIME}", "en")
    assert "How many employees worked at least one day this month" in bot.telegram.last_text(ION)
    response = await bot.text(ION, "12", "en")  # more than the buttons offer
    assert response.action == "onboarding_done"
    assert user(bot, ION).employees == {"2026-12": 12}
    done = bot.telegram.last_text(ION)
    assert "still keeps its accounting and files the IU17 itself" in done
    assert done.startswith("Done! Send your first invoice issued")


async def test_angajati_changes_the_headcount_from_a_month_or_for_one_month(bot: Bot) -> None:
    await sign_up(bot)
    response = await bot.text(ION, "/angajati")
    assert response.action == "employees" and "• din 12.2026: 2" in bot.telegram.last_text(ION)
    response = await bot.text(ION, "/angajati 2026-03 3")
    assert response.action == "employees_set"
    assert "3 angajați în luna 03.2026 (doar în această lună)" in bot.telegram.last_text(ION)
    response = await bot.text(ION, "/angajati 1")
    assert "1 angajat începând cu luna 12.2026" in bot.telegram.last_text(ION)
    assert user(bot, ION).employees == {"2026-12": 1, "=2026-03": 3}
    response = await bot.text(ION, "/angajati doi")
    assert response.action == "employees_usage"
    assert "/angajati 2026-03 2" in bot.telegram.last_text(ION)
    assert "/angajati" in (await _help(bot, ION))
    # The minimum follows the month's own number.
    await bot.text(ION, "factura 1 către Acme 10000 lei pe 10 martie")
    await bot.text(ION, "factura 2 către Acme 10000 lei pe 10 aprilie")
    rows = {row.month: row for row in taxes_of(bot).itp_months}
    assert (rows[3].employees, rows[3].tax) == (3, D("15660.00"))
    assert (rows[4].employees, rows[4].tax, rows[4].employees_assumed) == (1, D("5220.00"), True)
    assert (rows[12].employees, rows[12].tax) == (1, D("5220.00"))


async def _help(bot: Bot, chat_id: int) -> str:
    await bot.text(chat_id, "/ajutor")
    return bot.telegram.last_text(chat_id)


async def test_angajati_is_not_a_command_for_other_regimes_or_for_romania(bot: Bot) -> None:
    await bot.text(VERA, "/start")
    await bot.tap(VERA, "ob:country:MD")
    await bot.tap(VERA, "ob:regime:antreprenor")
    response = await bot.text(VERA, "/angajati 2")
    assert response.action == "unknown_command" and user(bot, VERA).employees is None
    assert "/angajati" not in await _help(bot, VERA)
    await bot.text(ANA, "/start")
    for tap in ("ob:country:RO", "ob:regime:sistem_real", "ob:vat:0", "ob:insurance:none"):
        await bot.tap(ANA, tap)
    response = await bot.text(ANA, "/angajati 2")
    assert response.action == "unknown_command"
    assert "/angajati" not in await _help(bot, ANA)
    assert bot.service._profile(user(bot, ANA), 2026).headcount == ()


async def test_an_invoice_is_revenue_and_its_payment_is_not_counted_again(bot: Bot) -> None:
    await sign_up(bot, employees="1")
    response = await bot.text(ION, "factura 12 către Acme 150000 lei")
    assert response.action == "saved"
    reply = bot.telegram.last_text(ION)
    assert reply.startswith("Trecut în registru: venit din vânzări 150.000,00 lei · factură 12")
    assert "CF art. 369" in reply and "⚠ de verificat" in reply and "presupus" not in reply
    assert taxes_of(bot).total == D("10500.00")

    response = await bot.text(ION, "am primit 150000 lei de la Acme")
    assert response.action == "question"
    assert bot.telegram.last_text(ION).startswith("Ce este această sumă?")
    assert [b["text"] for b in bot.telegram.last_buttons(ION)] == [
        "Factură nouă (venit din vânzări)",
        "Încasarea unei facturi deja trecute (nu schimbă impozitul)",
        "Nu este venit (împrumut, bani proprii, restituire)",
        "Renunță",
    ]
    pending = records_of(bot, ION)[-1]
    assert pending.status == "pending"
    assert taxes_of(bot).total == D("10500.00")  # nothing counted while the question is open
    response = await bot.tap(ION, f"rc:{pending.seq}:c1")
    assert response.action == "saved"
    reply = bot.telegram.last_text(ION)
    assert "încasarea unei facturi deja trecute, nu schimbă impozitul 150.000,00 lei" in reply
    assert "nu se mai adună" in reply
    paid = records_of(bot, ION)[-1]
    assert (paid.status, paid.kind, paid.category) == ("active", "income", "md_itp_incasare")
    taxes = taxes_of(bot)
    assert taxes.total == D("10500.00") and taxes.itp_months[-1].revenue == D("150000.00")

    # The other answer, in English: money for an invoice not recorded yet is revenue.
    await bot.text(ION, "/limba en")
    await bot.text(ION, "payment received 50000 MDL from Globex")
    fresh = records_of(bot, ION)[-1]
    assert bot.telegram.last_text(ION).startswith("What is this amount?")
    assert [b["text"] for b in bot.telegram.last_buttons(ION)][:2] == [
        "New invoice (sales revenue)",
        "Payment of an invoice already recorded (does not change the tax)",
    ]
    await bot.tap(ION, f"rc:{fresh.seq}:c0")
    assert "sales revenue 50,000.00 MDL" in bot.telegram.last_text(ION)
    assert taxes_of(bot).total == D("14000.00")  # 7% × 200,000
    await bot.text(ION, "/limba ro")

    # "Renunță" files nothing.
    await bot.text(ION, "am primit 7000 lei de la Initech")
    dropped = records_of(bot, ION)[-1]
    response = await bot.tap(ION, f"rc:{dropped.seq}:no")
    assert response.action == "dropped" and taxes_of(bot).total == D("14000.00")


async def test_a_foreign_currency_invoice_uses_the_bnm_rate_of_the_invoice_day(bot: Bot) -> None:
    await sign_up(bot, employees="1")
    await bot.text(ION, "am facturat 5000 EUR către Acme")
    reply = bot.telegram.last_text(ION)
    assert reply.startswith("Trecut în registru: venit din vânzări 100.125,00 lei")
    assert "5.000,00 EUR × 20,0250" in reply  # the saved BNM document of 30.12.2026
    assert "Curs oficial BNM din ziua facturii" in reply and "SNC „Diferențe de curs" in reply
    assert "⚠ de verificat" in reply and "plătită în avans" in reply
    assert "CF art. 21 alin. (4)" not in reply  # the rule for an individual's receipts
    invoice = records_of(bot, ION)[-1]
    assert (invoice.amount, invoice.fx_rate, invoice.original_currency) == (
        D("100125.00"),
        D("20.0250"),
        "EUR",
    )
    await bot.text(ION, "/limba en")
    await bot.text(ION, "invoice #14 to Initech 2500 USD")
    reply = bot.telegram.last_text(ION)
    assert "sales revenue 46,879.50 MDL" in reply  # 2500 × 18.7518
    assert "BNM official rate of the invoice day" in reply and "to be checked" in reply
    taxes = taxes_of(bot)
    december = taxes.itp_months[-1]
    assert december.revenue == D("147004.50")
    assert (december.percent_tax, december.tax) == (D("10290.32"), D("10290.32"))
    assert any(note.code == "fx" and note.review for note in taxes.notes)


async def test_salaries_expenses_and_dividends_do_not_change_the_single_tax(bot: Bot) -> None:
    await sign_up(bot, employees="2")
    await bot.text(ION, "am facturat 200000 lei către Acme")
    before = taxes_of(bot).total
    assert before == D("14000.00")
    await bot.text(ION, "am plătit salariile 40000 lei")
    reply = bot.telegram.last_text(ION)
    assert "salarii plătite: notă, nu schimbă impozitul unic" in reply
    assert "incluse în impozitul unic" in reply and "CF art. 372 alin. (1)" in reply
    await bot.text(ION, "am plătit chiria biroului 8000 lei")
    assert "plată notată, nu schimbă impozitul unic" in bot.telegram.last_text(ION)
    await bot.text(ION, "am scos dividende 50000 lei")
    reply = bot.telegram.last_text(ION)
    assert "dividende (în afara impozitului unic)" in reply
    assert "Impozit reținut la dividende: 6% = 3.000,00 lei" in reply and "CF art. 90^1" in reply
    assert "nu intră în impozitul unic" in reply
    kinds = [(r.kind, r.category) for r in records_of(bot, ION)]
    assert kinds == [
        ("income", "md_itp_venit"),
        ("expense", "md_itp_salarii"),
        ("expense", "md_itp_nota"),
        ("expense", "md_itp_dividend"),
    ]
    taxes = taxes_of(bot)
    assert taxes.total == before
    assert taxes.figure("dividend_withholding").amount == D("3000.00")
    await bot.text(ION, "/registru")
    text = bot.telegram.last_text(ION)
    assert "Impozit unic, total pe lunile arătate" in text and "14.000,00 lei" in text
    assert "impozit reținut 6% = 3.000,00 lei" in text
    assert "salarii 40.000,00 lei, alte plăți 8.000,00 lei" in text
    assert "presupus" not in text  # cash or bank changes nothing here


async def test_other_activity_revenue_is_tracked_against_the_70_percent(bot: Bot) -> None:
    await sign_up(bot, employees="0")
    await bot.text(ION, "factura 1 către Acme 60000 lei")
    await bot.text(ION, "factura 2 către Beta SRL 40000 lei altă activitate")
    reply = bot.telegram.last_text(ION)
    assert "venit din vânzări (altă activitate) 40.000,00 lei" in reply and "70%" in reply
    await bot.text(ION, "/registru")
    text = bot.telegram.last_text(ION)
    assert "Venit din activitățile eligibile: 60% din vânzări (condiția: cel puțin 70%)" in text
    assert "sub pragul de 70%" in text and "7.000,00 lei" in text  # 7% × 100,000


async def test_export_sends_excel_pdf_and_csv_and_other_regimes_keep_two_files(bot: Bot) -> None:
    await sign_up(bot)
    await bot.text(ION, "am facturat 200000 lei către Acme")
    response = await bot.text(ION, "/export")
    assert response.action == "export"
    names = [d["filename"] for d in bot.telegram.of("sendDocument", ION)]
    assert names == ["registre-2026.xlsx", "registre-2026.pdf", "registre-2026.csv"]
    csv_text = bot.telegram.of("sendDocument", ION)[-1]["data"].decode("utf-8-sig")
    assert (
        "Impozit unic pe luni / Single tax by month" in csv_text and "12.2026;200000,00" in csv_text
    )
    await bot.text(VERA, "/start")
    await bot.tap(VERA, "ob:country:MD")
    await bot.tap(VERA, "ob:regime:antreprenor")
    await bot.text(VERA, "am primit 500 EUR de la Acme prin Payoneer")
    assert bot.telegram.last_text(VERA).startswith("Trecut în registru: încasare 10.012,50 lei")
    assert "CF art. 21 alin. (4)" in bot.telegram.last_text(VERA)  # unchanged for others
    await bot.text(VERA, "/export")
    assert len(bot.telegram.of("sendDocument", VERA)) == 2


async def test_scadente_and_my_data_for_a_resident(bot: Bot) -> None:
    await sign_up(bot)
    await bot.text(ION, "am facturat 100000 lei către Acme")
    response = await bot.text(ION, "/scadente")
    assert response.action == "deadlines"
    text = bot.telegram.last_text(ION)
    assert "Rezident Moldova IT Park" in text and "25 ianuarie 2027" in text
    assert "minim 2 × 5.220,00 = 10.440,00: se aplică minimul" in text and "— 10.440,00 lei" in text
    await bot.text(ION, "/datele_mele")
    mine = json.loads(bot.telegram.of("sendDocument", ION)[-1]["data"])
    assert mine["user"]["regime"] == REGIME and mine["user"]["employees"] == {"2026-12": 2}


async def test_changing_to_the_regime_later_asks_the_headcount(bot: Bot) -> None:
    await bot.text(ION, "/start")
    await bot.tap(ION, "ob:country:MD")
    await bot.tap(ION, "ob:regime:antreprenor")
    await bot.text(ION, "/regim")
    response = await bot.tap(ION, f"ob:regime:{REGIME}")
    assert response.action == "onboarding"
    assert "Câți angajați" in bot.telegram.last_text(ION)
    await bot.tap(ION, "ob:employees:3")
    assert user(bot, ION).employees == {"2026-12": 3}


async def test_a_message_naming_only_a_company_and_an_amount_is_asked_not_filed(bot: Bot) -> None:
    """"factura 16 Acme 2000 EUR" may be an invoice issued or a supplier's bill: filing it as
    a payment would understate the month's base, so the bot asks which it is."""
    await sign_up(bot, employees="0")
    for text in ("factura 16 Acme 20000 lei", "Payoneer 20000 lei", "invoice 21 Globex 20000 MDL"):
        response = await bot.text(ION, text)
        assert response.action == "question", text
        pending = records_of(bot, ION)[-1]
        assert pending.status == "pending", text
        assert taxes_of(bot).total == D("0.00"), text  # nothing counted while it is open
        await bot.tap(ION, f"rc:{pending.seq}:no")
    assert "factură emisă de tine" in itpark_question()

    # What was bought, or who paid, settles it without a question.
    for text in ("hosting 2000 lei invoice 77 card", "am plătit factura 5 Acme 900 lei"):
        response = await bot.text(ION, text)
        assert response.action == "saved", text
    assert taxes_of(bot).total == D("0.00")

    # Answered as money in, it becomes revenue and enters the month's base.
    await bot.text(ION, "factura 16 Acme 20000 lei")
    asked = records_of(bot, ION)[-1]
    await bot.tap(ION, f"rc:{asked.seq}:inc")
    followup = records_of(bot, ION)[-1]
    if followup.status == "pending":  # new invoice, or the payment of one already recorded
        await bot.tap(ION, f"rc:{followup.seq}:c0")
    assert taxes_of(bot).total == D("1400.00")  # 7% × 20,000, no employees, no minimum


def itpark_question() -> str:
    from app.pfa.md import itpark

    return itpark.NAME_ONLY_Q[0]
