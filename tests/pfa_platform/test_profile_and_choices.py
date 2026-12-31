"""The tax profile (/profil and the sign-up question), the answers a country's rules offer
(``Treatment.choices``), personal spending that is not filed, and the exchange-rate day."""

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.pfa.types import Entry, Treatment
from tests.pfa_platform.conftest import Bot, fake_apply_answer, fake_classify, make_core

ANA = 1001
FLOOR = Decimal(24300)  # 6 minimum gross wages of 4.050 lei (Cod fiscal art. 174 alin. (7))


def records(bot: Bot) -> list[PfaRecord]:
    return list(bot.db.scalars(select(PfaRecord).order_by(PfaRecord.seq)))


def user_of(bot: Bot) -> PfaUser:
    return bot.db.scalar(select(PfaUser))


def labels(bot: Bot) -> list[str]:
    return [button["text"] for button in bot.telegram.last_buttons()]


def bot_with(db: Session, tmp_path: Path, **overrides: Any) -> Bot:
    salary = overrides.pop("salary_floors", {"RO": lambda year=None: FLOOR})
    core = replace(make_core(**overrides), salary_floors=salary)
    return Bot(db, tmp_path / "pfa", core=core)


async def sign_up_to_insurance(bot: Bot, lang: str = "ro") -> None:
    await bot.text(ANA, "/start", lang)
    await bot.tap(ANA, "ob:regime:sistem_real", lang)
    await bot.tap(ANA, "ob:vat:0", lang)


# ----------------------------------------------------------------- sign-up question


async def test_sign_up_asks_employee_or_pensioner_with_three_answers(
    db_session: Session, tmp_path: Path
) -> None:
    bot = bot_with(db_session, tmp_path)
    await sign_up_to_insurance(bot)
    assert bot.telegram.last_text() == "3/3 · Ești și angajat sau pensionar?"
    assert labels(bot) == ["Nu", "Angajat", "Pensionar"]
    response = await bot.tap(ANA, "ob:insurance:none")
    assert response.action == "onboarding_done"
    user = user_of(bot)
    assert (user.has_other_insurance, user.pensioner, user.salary_at_least_6_min_wages) == (
        False,
        False,
        None,
    )


async def test_pensioner_is_stored_in_one_tap(db_session: Session, tmp_path: Path) -> None:
    bot = bot_with(db_session, tmp_path)
    await sign_up_to_insurance(bot)
    response = await bot.tap(ANA, "ob:insurance:pen")
    assert response.action == "onboarding_done"
    user = user_of(bot)
    assert (user.has_other_insurance, user.pensioner) == (True, True)
    assert bot.service._profile(user, 2026).pensioner is True


async def test_employee_is_asked_the_salary_level_in_plain_words_with_the_lei_amount(
    db_session: Session, tmp_path: Path
) -> None:
    bot = bot_with(db_session, tmp_path)
    await sign_up_to_insurance(bot)
    response = await bot.tap(ANA, "ob:insurance:emp")
    assert response.action != "onboarding_done"
    question = bot.telegram.last_text()
    assert "24.300 lei" in question and "6 salarii minime" in question
    assert labels(bot) == ["Da, cel puțin 24.300 lei", "Nu, mai puțin"]
    assert user_of(bot).onboarding_state == "salary"
    response = await bot.tap(ANA, "ob:salary:1")
    assert response.action == "onboarding_done"
    user = user_of(bot)
    assert (user.has_other_insurance, user.pensioner, user.salary_at_least_6_min_wages) == (
        True,
        False,
        True,
    )
    profile = bot.service._profile(user, 2026)
    assert profile.salary_at_least_6_min_wages is True and profile.has_other_insurance


async def test_salary_question_in_english_and_the_answer_no(
    db_session: Session, tmp_path: Path
) -> None:
    bot = bot_with(db_session, tmp_path)
    await sign_up_to_insurance(bot, "en")
    assert labels(bot) == ["No", "Employee", "Pensioner"]
    await bot.tap(ANA, "ob:insurance:emp", "en")
    assert "at least 24,300 lei" in bot.telegram.last_text()
    await bot.tap(ANA, "ob:salary:0", "en")
    assert user_of(bot).salary_at_least_6_min_wages is False
    assert user_of(bot).onboarding_state == "done"


async def test_country_without_a_salary_level_is_not_asked_the_second_question(
    db_session: Session, tmp_path: Path
) -> None:
    bot = bot_with(db_session, tmp_path, salary_floors={})
    await sign_up_to_insurance(bot)
    response = await bot.tap(ANA, "ob:insurance:emp")
    assert response.action == "onboarding_done"
    assert user_of(bot).has_other_insurance is True
    assert user_of(bot).salary_at_least_6_min_wages is None


async def test_old_yes_no_buttons_still_work(bot: Bot) -> None:
    # A question sent before the change still carries "ob:insurance:1" / "ob:insurance:0".
    await sign_up_to_insurance(bot)
    response = await bot.tap(ANA, "ob:insurance:1")
    assert response.action == "onboarding_done"
    assert user_of(bot).has_other_insurance is True


# ----------------------------------------------------------------------- /profil


async def test_profil_shows_the_answers_and_changes_them(
    db_session: Session, tmp_path: Path
) -> None:
    bot = bot_with(db_session, tmp_path)
    await bot.onboard(ANA)
    response = await bot.text(ANA, "/profil")
    assert response.action == "profile"
    text = bot.telegram.last_text()
    assert "Profilul tău fiscal" in text
    assert "Plătitor de TVA: nu" in text
    assert "Angajat sau pensionar: nu" in text
    assert "Pierderi fiscale reportate din anii anteriori: 0,00 lei" in text
    assert labels(bot) == [
        "TVA: sunt plătitor",
        "TVA: nu sunt plătitor",
        "Nu",
        "Angajat",
        "Pensionar",
    ]

    response = await bot.tap(ANA, "pf:ins:pen")
    assert response.action == "profile_saved"
    assert "Angajat sau pensionar: pensionar" in bot.telegram.last_text()
    assert user_of(bot).pensioner is True

    # Employee: one more tap for the salary level.
    response = await bot.tap(ANA, "pf:ins:emp")
    assert response.action == "profile_question"
    assert "24.300 lei" in bot.telegram.last_text()
    user = user_of(bot)
    assert (user.pensioner, user.has_other_insurance, user.salary_at_least_6_min_wages) == (
        False,
        True,
        None,
    )
    response = await bot.tap(ANA, "pf:sal:1")
    assert response.action == "profile_saved"
    assert "angajat, salariu brut de cel puțin 24.300 lei pe an" in bot.telegram.last_text()
    assert user_of(bot).salary_at_least_6_min_wages is True

    await bot.tap(ANA, "pf:vat:1")
    assert user_of(bot).vat_payer is True
    await bot.tap(ANA, "pf:ins:none")
    user = user_of(bot)
    assert (user.has_other_insurance, user.pensioner, user.salary_at_least_6_min_wages) == (
        False,
        False,
        None,
    )


async def test_profil_sets_the_carried_losses(db_session: Session, tmp_path: Path) -> None:
    bot = bot_with(db_session, tmp_path)
    await bot.onboard(ANA)
    response = await bot.text(ANA, "/profil pierderi 1.234,50")
    assert response.action == "profile_saved"
    assert user_of(bot).carried_losses == Decimal("1234.50")
    assert "1.234,50 lei" in bot.telegram.last_text()
    assert bot.service._profile(user_of(bot), 2026).carried_losses == Decimal("1234.50")
    response = await bot.text(ANA, "/profile losses 99.5", "en")
    assert user_of(bot).carried_losses == Decimal("99.50")
    response = await bot.text(ANA, "/profil ceva")
    assert response.action == "profile_usage"
    assert "/profil pierderi 1234,50" in bot.telegram.last_text()
    response = await bot.text(ANA, "/profil pierderi -5")
    assert response.action == "profile_usage"
    assert user_of(bot).carried_losses == Decimal("99.50")


async def test_profil_is_in_the_help_text_and_unknown_taps_are_stale(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "/ajutor")
    assert "/profil" in bot.telegram.last_text()
    response = await bot.tap(ANA, "pf:ins:zzz")
    assert response.action == "stale"


async def test_profil_before_sign_up_continues_the_sign_up(bot: Bot) -> None:
    await bot.text(ANA, "/start")
    await bot.text(ANA, "/profil")
    assert "Cum este impozitat PFA-ul tău?" in bot.telegram.last_text()


# ------------------------------------------------- answers offered by the rules


@dataclass(frozen=True)
class Offered(Treatment):
    """A treatment with the optional fields Romania's rules add."""

    personal_use: bool = False
    choices: tuple[tuple[str, str, str], ...] = ()
    useful_life_years: int | None = None
    put_into_use: date | None = None


PERSONAL_CHOICES = (
    ("business", "E pentru activitate", "It is for the business"),
    ("drop", "Nu trece în registru", "Do not file it"),
)
LIFE_CHOICES = (("life:2", "2 ani", "2 years"), ("life:3", "3 ani", "3 years"))


def offering_classify(entry: Entry, profile: Any) -> Treatment:
    if entry.description == "lidl":
        return Offered(
            category="alimente",
            label_ro="alimente",
            label_en="groceries",
            deductibility="none",
            share=Decimal(0),
            personal_use=True,
            question_ro="Pare o cheltuială personală. A fost totuși pentru activitate?",
            question_en="This looks personal. Was it for the business after all?",
            choices=PERSONAL_CHOICES,
            source="art. test alin. (7) lit. a)",
        )
    if entry.description == "laptop":
        return Offered(
            category="echipamente_it",
            label_ro="echipamente IT",
            deductibility="depreciation",
            share=Decimal(1),
            question_ro="Pe câți ani îl amortizezi?",
            question_en="Over how many years do you depreciate it?",
            choices=LIFE_CHOICES,
            source="art. test 28",
        )
    return fake_classify(entry, profile)


def offering_apply_answer(treatment: Treatment, answer: str, share=None, *, profile=None):
    if answer.startswith("life:"):
        return replace(
            treatment,
            question_ro=None,
            question_en=None,
            choices=(),
            useful_life_years=int(answer.removeprefix("life:")),
            put_into_use=date(2026, 3, 15),
        )
    if isinstance(treatment, Offered) and answer == "business":
        return replace(
            treatment,
            deductibility="full",
            share=Decimal(1),
            personal_use=False,
            question_ro=None,
            question_en=None,
            choices=(),
        )
    if isinstance(treatment, Offered) and answer == "personal":
        return replace(
            treatment,
            deductibility="none",
            share=Decimal(0),
            personal_use=True,
            question_ro=None,
            question_en=None,
            choices=(),
        )
    return fake_apply_answer(treatment, answer, share, profile=profile)


def offering_bot(db: Session, tmp_path: Path) -> Bot:
    return bot_with(db, tmp_path, classify=offering_classify, apply_answer=offering_apply_answer)


async def test_personal_spending_is_not_filed_without_a_word(
    db_session: Session, tmp_path: Path
) -> None:
    bot = offering_bot(db_session, tmp_path)
    await bot.onboard(ANA)
    response = await bot.text(ANA, "lidl 80 factura 7 card")
    assert response.action == "question"
    assert bot.telegram.last_text().startswith("Pare o cheltuială personală")
    assert labels(bot) == ["E pentru activitate", "Nu trece în registru"]
    record = records(bot)[-1]
    assert record.status == "pending"  # nothing is in the register yet

    response = await bot.tap(ANA, f"rc:{record.seq}:c1")
    assert response.action == "personal_not_filed"
    assert bot.telegram.last_text().startswith("Nu am trecut-o în registru")
    assert records(bot)[-1].status == "deleted"
    await bot.text(ANA, "/registru")
    assert "ids=[]" in bot.telegram.last_text()


async def test_personal_looking_spending_is_filed_when_the_user_says_it_is_for_the_activity(
    db_session: Session, tmp_path: Path
) -> None:
    bot = offering_bot(db_session, tmp_path)
    await bot.onboard(ANA, "en")
    await bot.text(ANA, "lidl 80 factura 7 card", "en")
    assert labels(bot) == ["It is for the business", "Do not file it"]
    record = records(bot)[-1]
    response = await bot.tap(ANA, f"rc:{record.seq}:c0", "en")
    assert response.action == "saved"
    record = records(bot)[-1]
    assert (record.status, record.deductibility, record.share) == ("active", "full", Decimal(1))
    assert "Basis: art. test alin. (7) lit. a)" in bot.telegram.last_text()


async def test_a_tap_that_was_not_offered_is_stale(db_session: Session, tmp_path: Path) -> None:
    bot = offering_bot(db_session, tmp_path)
    await bot.onboard(ANA)
    await bot.text(ANA, "lidl 80 factura 7 card")
    record = records(bot)[-1]
    for data in (f"rc:{record.seq}:c7", f"rc:{record.seq}:business", f"rc:{record.seq}:cx"):
        response = await bot.tap(ANA, data)
        assert response.action == "stale"
    assert records(bot)[-1].status == "pending"


async def test_the_chosen_useful_life_and_commissioning_date_are_stored(
    db_session: Session, tmp_path: Path
) -> None:
    bot = offering_bot(db_session, tmp_path)
    await bot.onboard(ANA)
    response = await bot.text(ANA, "laptop 6500 factura 9 card")
    assert response.action == "question"
    assert labels(bot) == ["2 ani", "3 ani", "Renunță"]
    record = records(bot)[-1]
    response = await bot.tap(ANA, f"rc:{record.seq}:c1")
    assert response.action == "saved"
    record = records(bot)[-1]
    assert (record.status, record.deductibility) == ("active", "depreciation")
    assert record.useful_life_years == 3
    assert record.put_into_use == date(2026, 3, 15)


async def test_answering_personal_to_a_use_question_does_not_file_the_expense(
    db_session: Session, tmp_path: Path
) -> None:
    def classify(entry: Entry, profile: Any) -> Treatment:
        return Offered(
            category="combustibil",
            label_ro="combustibil",
            deductibility="limited",
            share=Decimal("0.5"),
            question_ro="Mașina este folosită doar pentru activitate?",
            question_en="Is the car used only for the business?",
        )

    bot = bot_with(db_session, tmp_path, classify=classify, apply_answer=offering_apply_answer)
    await bot.onboard(ANA)
    await bot.text(ANA, "benzina 200 factura 3 card")
    record = records(bot)[-1]
    response = await bot.tap(ANA, f"rc:{record.seq}:personal")
    assert response.action == "personal_not_filed"
    assert records(bot)[-1].status == "deleted"


async def test_a_country_that_keeps_personal_spending_in_its_books_is_not_changed(
    bot: Bot,
) -> None:
    # The scripted country returns a plain Treatment for "personal": it is filed at 0%.
    await bot.onboard(ANA)
    await bot.text(ANA, "benzina 200 factura 3 card")
    record = records(bot)[-1]
    response = await bot.tap(ANA, f"rc:{record.seq}:personal")
    assert response.action == "saved"
    assert (records(bot)[-1].status, records(bot)[-1].deductibility) == ("active", "none")


# ------------------------------------------------------------- exchange-rate day


async def test_the_rate_is_asked_for_the_day_the_country_names(
    db_session: Session, tmp_path: Path
) -> None:
    """Romania: the BNR rate of the last banking day before the operation (OMFP 170/2015
    cap. II pct. 18). The country states the day; the rate lookup returns the rate published
    on or before the day it is given."""
    asked: list[date] = []

    async def rate(currency: str, on_date: date) -> Decimal | None:
        asked.append(on_date)
        return Decimal(5)

    bot = bot_with(
        db_session, tmp_path, rate_to_ron=rate, fx_day=lambda day: day - timedelta(days=1)
    )
    await bot.onboard(ANA)
    response = await bot.text(ANA, "hosting 20 EUR factura 5 card")
    assert response.action == "saved"
    today = bot.now.date()
    assert asked == [today - timedelta(days=1)]
    assert records(bot)[-1].amount == Decimal("100.00")


async def test_without_a_rule_the_rate_of_the_operation_date_is_used(
    db_session: Session, tmp_path: Path
) -> None:
    asked: list[date] = []

    async def rate(currency: str, on_date: date) -> Decimal | None:
        asked.append(on_date)
        return Decimal(5)

    bot = bot_with(db_session, tmp_path, rate_to_ron=rate)
    await bot.onboard(ANA)
    await bot.text(ANA, "hosting 20 EUR factura 5 card")
    assert asked == [records(bot)[-1].date]


def test_the_real_countries_state_their_rate_day_and_salary_level() -> None:
    from app.services.pfa.core import load_core

    core = load_core()
    romania = core.country("RO")
    assert romania.fx_day(date(2026, 6, 16)) == date(2026, 6, 15)
    assert core.salary_floor("RO", 2026) == Decimal(24300)
    assert core.salary_floor("RO") == Decimal(24300)
    if "MD" in core.countries:
        assert core.country("MD").fx_day is None  # its rule is not confirmed: the same day
        assert core.salary_floor("MD") is None
