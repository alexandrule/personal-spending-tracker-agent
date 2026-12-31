"""The bot with the real core: Moldovan sign-up per regime, /scadente, /regim, and a
Romanian and a Moldovan user side by side never sharing currency, rules or texts."""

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

ANA, ION = 1001, 2002  # Ana works in Romania, Ion in Moldova
TODAY = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, 9, 30, tzinfo=UTC)
BNM = Path(__file__).parent / "fixtures" / "bnm_2026-12-30.xml"
BNR = Path(__file__).parents[1] / "pfa" / "fixtures" / "nbrfxrates2026.xml"
D = Decimal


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


async def sign_up(bot: Bot, chat_id: int, regime: str, *answers: str, lang: str = "ro") -> None:
    await bot.text(chat_id, "/start", lang)
    await bot.tap(chat_id, "ob:country:MD", lang)
    await bot.tap(chat_id, f"ob:regime:{regime}", lang)
    for answer in answers:
        await bot.tap(chat_id, answer, lang)


@pytest.mark.parametrize("regime", ["antreprenor", "ii"])
async def test_one_tap_for_the_regime_and_no_question_that_changes_nothing(
    bot: Bot, regime
) -> None:
    await sign_up(bot, ION, regime)
    ion = user(bot, ION)
    assert (ion.country, ion.regime, ion.onboarding_state) == ("MD", regime, "done")
    assert bot.telegram.last_text(ION).startswith("Gata!")
    assert "TVA" not in " ".join(bot.telegram.texts(ION))  # no VAT question for Moldova


async def test_the_step_counter_never_shows_a_total_that_later_changes(bot: Bot) -> None:
    await bot.text(ION, "/start")
    assert "\n1 · În ce țară îți desfășori activitatea?" in bot.telegram.last_text(ION)
    await bot.tap(ION, "ob:country:MD")
    # The number of questions depends on the regime: no total until it is chosen.
    assert bot.telegram.last_text(ION) == "2 · Sub ce formă lucrezi?"
    await bot.tap(ION, "ob:regime:cet18")
    assert bot.telegram.last_text(ION).startswith("3/4 · ")
    await bot.tap(ION, "ob:insured:0")
    assert bot.telegram.last_text(ION).startswith("4/4 · ")
    # Romania's questions do not depend on the regime: the total shows from its first one.
    await bot.text(ANA, "/start")
    await bot.tap(ANA, "ob:country:RO")
    assert bot.telegram.last_text(ANA).startswith("2/4 · ")


@pytest.mark.parametrize(
    ("regime", "first"),
    [
        ("antreprenor", "prima încasare"),
        ("activ_indep", "prima încasare"),
        ("patenta", "prima încasare"),
        ("cet18", "prima încasare"),
        ("ii", "prima cheltuială"),  # the one regime where an expense changes the tax
    ],
)
async def test_after_sign_up_the_bot_invites_what_changes_the_tax(bot: Bot, regime, first) -> None:
    answers = {
        "activ_indep": ("ob:pensioner:0",),
        "patenta": ("ob:pensioner:0",),
        "cet18": ("ob:insured:0", "ob:exemption:0"),
    }.get(regime, ())
    await sign_up(bot, ION, regime, *answers)
    done = bot.telegram.last_text(ION)
    assert done.startswith(f"Gata! Trimite {first}")
    assert ("Payoneer" in done) is (regime != "ii")
    # Romania keeps its own invitation.
    await bot.text(ANA, "/start")
    for tap in ("ob:country:RO", "ob:regime:sistem_real", "ob:vat:0", "ob:insurance:none"):
        await bot.tap(ANA, tap)
    assert bot.telegram.last_text(ANA).startswith("Gata! Trimite prima cheltuială")


async def test_retail_asks_only_about_pension_or_disability(bot: Bot) -> None:
    await sign_up(bot, ION, "activ_indep")
    assert bot.telegram.last_text(ION).startswith("3/3 · Ești pensionar")
    await bot.tap(ION, "ob:pensioner:1")
    assert user(bot, ION).pensioner is True and user(bot, ION).onboarding_state == "done"
    await bot.text(ION, "/registru")
    assert "Contribuția fixă CNAS: scutit" in bot.telegram.last_text(ION)


async def test_cet18_asks_insurance_and_exemption_as_two_separate_questions(bot: Bot) -> None:
    await sign_up(bot, ION, "cet18")
    assert bot.telegram.last_text(ION).startswith("3/4 · Ești deja asigurat medical")
    assert "asigurat de stat (pensionar, student etc.)" in bot.telegram.last_text(ION)
    await bot.tap(ION, "ob:insured:1")
    assert bot.telegram.last_text(ION).startswith("4/4 · Ai folosit deja anul acesta scutirea")
    await bot.tap(ION, "ob:exemption:0")
    ion = user(bot, ION)
    assert (ion.has_other_insurance, ion.exemption_used_at_work) == (True, False)
    # The answer has its own field: Romania's salary-level fact stays untouched.
    assert ion.salary_at_least_6_min_wages is None
    assert bot.service._profile(ion, 2026).salary_at_least_6_min_wages is None
    assert bot.service._profile(ion, 2026).exemption_used_at_work is False
    assert ion.onboarding_state == "done"
    # State-insured and not an employee: the exemption applies and no premium is added.
    await bot.text(ION, "am primit 300000 lei de la Acme prin Payoneer")
    await bot.text(ION, "/registru")
    text = bot.telegram.last_text(ION)
    assert "Impozit pe venit: 32.436,00 lei" in text
    assert "Prima AOAM: nu se datorează (ești deja asigurat medical): 0,00 lei" in text
    assert "Total estimat pe an: 32.436,00 lei" in text  # a full total, nothing left out


async def test_cet18_employee_who_used_the_exemption_at_work(bot: Bot) -> None:
    await sign_up(bot, ION, "cet18", "ob:insured:1", "ob:exemption:1")
    ion = user(bot, ION)
    assert ion.exemption_used_at_work is True and ion.salary_at_least_6_min_wages is None
    await bot.text(ION, "am primit 300000 lei de la Acme prin Payoneer")
    await bot.text(ION, "/registru")
    text = bot.telegram.last_text(ION)
    assert "Impozit pe venit: 36.000,00 lei" in text and "Scutirea personală, pe an" not in text
    assert "Total estimat pe an: 36.000,00 lei" in text


async def test_cet18_uninsured_person_gets_a_partial_total_naming_the_premium(bot: Bot) -> None:
    await sign_up(bot, ION, "cet18", "ob:insured:0", "ob:exemption:0")
    await bot.text(ION, "am primit 300000 lei de la Acme prin Payoneer")
    await bot.text(ION, "/registru")
    text = bot.telegram.last_text(ION)
    assert "Total estimat pe an (parțial: fără prima AOAM, dacă nu ești asigurat" in text
    assert "32.436,00 lei" in text and "45.072,00" not in text  # 12,636 is not added
    for tag in ("[C1]", "[C2]", "UNCONFIRMED"):
        assert tag not in text


async def test_patent_asks_only_about_pension_or_disability(bot: Bot) -> None:
    await sign_up(bot, ION, "patenta", lang="en")
    assert bot.telegram.last_text(ION).startswith("3/3 · Are you a pensioner")
    await bot.tap(ION, "ob:pensioner:1", "en")
    assert user(bot, ION).pensioner is True
    await bot.text(ION, "/registru", "en")
    text = bot.telegram.last_text(ION)
    assert "CNAS fixed contribution: exempt" in text and "0.00 MDL" in text
    assert "to be checked (de verificat)" in text and "lei" not in text.split("(de verificat)")[0]


async def test_nu_stiu_describes_the_regimes_then_lets_the_user_continue_without_one(bot) -> None:
    await bot.text(ION, "/start")
    await bot.tap(ION, "ob:country:MD")
    response = await bot.tap(ION, "ob:regime:unknown")
    assert response.action == "onboarding_help"
    assert user(bot, ION).onboarding_state == "regime"  # nothing stored yet
    assert "descriere, nu sfat" in bot.telegram.last_text(ION)
    assert bot.telegram.last_buttons(ION)[-1]["callback_data"] == "ob:regime:skip"
    await bot.tap(ION, "ob:regime:skip")
    ion = user(bot, ION)
    assert (ion.regime, ion.onboarding_state) == ("unknown", "done")
    assert "nu calculez" in bot.telegram.last_text(ION) and "/regim" in bot.telegram.last_text(ION)
    # The record is kept, no tax is computed, and the bot says so.
    await bot.text(ION, "am primit 1000 lei de la Acme prin MAIB")
    await bot.text(ION, "/registru")
    assert "nu calculez niciun impozit" in bot.telegram.last_text(ION)
    await bot.text(ION, "/scadente")
    assert "Regimul tău nu este setat" in bot.telegram.last_text(ION)
    # /regim asks again; the chosen regime's own question follows.
    response = await bot.text(ION, "/regim")
    assert response.action == "onboarding"
    await bot.tap(ION, "ob:regime:cet18")
    await bot.tap(ION, "ob:insured:0")
    await bot.tap(ION, "ob:exemption:0")
    assert (user(bot, ION).regime, user(bot, ION).onboarding_state) == ("cet18", "done")
    await bot.text(ION, "/scadente")
    assert "30 aprilie 2027" in bot.telegram.last_text(ION)


async def test_a_romanian_regime_is_refused_for_a_moldovan_and_the_other_way(bot: Bot) -> None:
    await bot.text(ION, "/start")
    await bot.tap(ION, "ob:country:MD")
    await bot.tap(ION, "ob:regime:sistem_real")
    assert user(bot, ION).onboarding_state == "regime"
    await bot.text(ANA, "/start")
    await bot.tap(ANA, "ob:country:RO")
    await bot.tap(ANA, "ob:regime:antreprenor")
    assert user(bot, ANA).onboarding_state == "regime"
    # Romania keeps its own "Nu știu": stored straight away, no Moldovan description.
    await bot.tap(ANA, "ob:regime:unknown")
    assert (user(bot, ANA).regime, user(bot, ANA).onboarding_state) == ("unknown", "vat")


async def test_a_romanian_and_a_moldovan_user_never_mix(bot: Bot) -> None:
    await bot.text(ANA, "/start")
    for tap in ("ob:country:RO", "ob:regime:sistem_real", "ob:vat:0", "ob:insurance:0"):
        await bot.tap(ANA, tap)
    await sign_up(bot, ION, "antreprenor")

    for chat in (ANA, ION):
        await bot.text(chat, "încasat 1000 lei factura 12 de la Client SRL prin bancă")
        await bot.text(chat, "hosting 10 EUR invoice 77 card")
    ana, ion = records_of(bot, ANA), records_of(bot, ION)
    assert {r.book_currency for r in ana} == {"RON"} and {r.book_currency for r in ion} == {"MDL"}
    assert ion[1].fx_rate == D("20.0250") and ion[1].amount == D("200.25")  # BNM
    assert ana[1].fx_rate != ion[1].fx_rate and ana[1].amount < D(100)  # BNR
    assert ion[1].category == "md_evidenta" and not ana[1].category.startswith("md_")
    assert "CF art. 21 alin. (4) ⚠ de verificat" in bot.telegram.last_text(ION)
    assert "UNCONFIRMED" not in bot.telegram.last_text(ION)
    assert "[C" not in bot.telegram.last_text(ION)
    assert "CF art. 21" not in bot.telegram.last_text(ANA)

    await bot.text(ANA, "/registru")
    await bot.text(ION, "/registru")
    ro_text, md_text = bot.telegram.last_text(ANA), bot.telegram.last_text(ION)
    assert "Impozit unic" in md_text and "150,00 lei" in md_text and "Moldova" in md_text
    assert "CASS" in ro_text and "Impozit unic" not in ro_text and "Moldova" not in ro_text
    for romanian_only in ("CASS", "D212", "Declarația unică"):
        assert romanian_only not in md_text

    await bot.text(ANA, "/scadente")
    await bot.text(ION, "/scadente")
    assert "D212" in bot.telegram.last_text(ANA) and "25 mai 2027" in bot.telegram.last_text(ANA)
    assert "25 ianuarie 2027" in bot.telegram.last_text(ION)
    assert "D212" not in bot.telegram.last_text(ION)

    await bot.text(ANA, "/export")
    await bot.text(ION, "/export")
    from io import BytesIO

    from openpyxl import load_workbook

    ro_book = load_workbook(BytesIO(bot.telegram.of("sendDocument", ANA)[0]["data"]))
    md_book = load_workbook(BytesIO(bot.telegram.of("sendDocument", ION)[0]["data"]))
    assert md_book.sheetnames == ["Jurnal", "Estimare", "Reguli"]
    assert "Jurnal" not in ro_book.sheetnames and "Registru jurnal" in ro_book.sheetnames


async def test_a_message_in_russian_files_nothing(bot: Bot) -> None:
    await sign_up(bot, ION, "antreprenor")
    response = await bot.text(ION, "получил 500 евро от клиента")
    assert response.action == "not_an_entry" and records_of(bot, ION) == []


async def test_no_bnm_rate_means_the_bot_asks_for_the_amount_in_lei(bot: Bot, monkeypatch) -> None:
    async def down(url: str) -> None:
        return None

    monkeypatch.setattr(fx, "_bnm_default", fx.BnmRates(down, today=lambda: TODAY))
    await sign_up(bot, ION, "antreprenor")
    response = await bot.text(ION, "am primit 500 EUR de la Acme prin Payoneer")
    assert response.action == "question"
    assert "cursul oficial pentru EUR" in bot.telegram.last_text(ION)
    await bot.text(ION, "10012,50")
    (record,) = records_of(bot, ION)
    assert (record.status, record.amount, record.book_currency) == ("active", D("10012.50"), "MDL")


async def test_a_message_in_russian_gets_a_plain_request_for_romanian_or_english(bot: Bot) -> None:
    await sign_up(bot, ION, "antreprenor")
    await bot.text(ION, "заплатил 200 лей за хостинг")
    assert "în română sau în engleză" in bot.telegram.last_text(ION)
    assert records_of(bot, ION) == []
    john = 3003  # a Moldovan user whose Telegram is in English
    await sign_up(bot, john, "antreprenor", lang="en")
    await bot.text(john, "заплатил 200 лей за хостинг", "en")
    assert "Romanian or English" in bot.telegram.last_text(john)
    # A Romanian user's unreadable message keeps the usual reply.
    await bot.text(ANA, "/start")
    for tap in ("ob:country:RO", "ob:regime:sistem_real", "ob:vat:0", "ob:insurance:0"):
        await bot.tap(ANA, tap)
    await bot.text(ANA, "bună ziua")
    assert bot.telegram.last_text(ANA).startswith("N-am găsit aici o sumă")


async def test_changing_the_regime_forgets_the_exemption_answer(bot: Bot) -> None:
    await sign_up(bot, ION, "cet18", "ob:insured:1", "ob:exemption:1")
    await bot.text(ION, "/regim")
    await bot.tap(ION, "ob:regime:antreprenor")
    ion = user(bot, ION)
    assert (ion.regime, ion.exemption_used_at_work) == ("antreprenor", None)


def test_the_exemption_answer_has_its_own_column_in_the_model_and_the_migration() -> None:
    assert PfaUser.__table__.columns["exemption_used_at_work"].nullable
    migration = Path(__file__).parents[2] / "alembic/versions/20261230_0005_add_pfa_tables.py"
    assert 'sa.Column("exemption_used_at_work", sa.Boolean(), nullable=True)' in (
        migration.read_text(encoding="utf-8")
    )


async def test_a_romanian_employee_answer_never_reaches_the_moldovan_field(bot: Bot) -> None:
    await bot.text(ANA, "/start")
    for tap in ("ob:country:RO", "ob:regime:sistem_real", "ob:vat:0", "ob:insurance:emp"):
        await bot.tap(ANA, tap)
    if user(bot, ANA).onboarding_state != "done":
        await bot.tap(ANA, "ob:salary:1")
    ana = user(bot, ANA)
    assert ana.onboarding_state == "done" and ana.exemption_used_at_work is None
    assert bot.service._profile(ana, 2026).exemption_used_at_work is None
