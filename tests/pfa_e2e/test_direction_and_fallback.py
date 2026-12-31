"""The direction question and the unrecognised-expense fallback, with the REAL core.

The reader, the rules and the registers are the real ones; only Telegram is faked.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_record import PfaRecord
from app.services.pfa.core import load_core
from tests.pfa_platform.conftest import Bot

ANA = 5151
D = Decimal
DIRECTION_RO = [
    "Încasare din activitate",
    "Plată (cheltuială)",
    "Nu e o operațiune a activității (bani proprii, transfer, împrumut)",
]


@pytest.fixture()
def bot(db_session: Session, tmp_path: Path) -> Bot:
    return Bot(db_session, tmp_path / "pfa", core=load_core())


def live(bot: Bot) -> list[PfaRecord]:
    rows = bot.db.scalars(select(PfaRecord).order_by(PfaRecord.seq))
    return [row for row in rows if row.status == "active"]


def last(bot: Bot) -> PfaRecord:
    return bot.db.scalars(select(PfaRecord).order_by(PfaRecord.seq.desc())).first()


def labels(bot: Bot) -> list[str]:
    return [button["text"] for button in bot.telegram.last_buttons(ANA)]


def callbacks(bot: Bot) -> list[str]:
    return [button["callback_data"] for button in bot.telegram.last_buttons(ANA)]


async def romania(bot: Bot, lang: str = "ro") -> None:
    await bot.text(ANA, "/start", lang)
    for data in ("ob:country:RO", "ob:regime:sistem_real", "ob:vat:0", "ob:insurance:none"):
        await bot.tap(ANA, data, lang)


async def moldova(bot: Bot, regime: str = "antreprenor") -> None:
    await bot.text(ANA, "/start")
    await bot.tap(ANA, "ob:country:MD")
    await bot.tap(ANA, f"ob:regime:{regime}")
    for _ in range(4):
        if not any(data.startswith("ob:") for data in callbacks(bot)):
            break
        await bot.tap(ANA, callbacks(bot)[0])


async def test_unknown_direction_is_settled_as_income_in_one_tap(bot: Bot) -> None:
    await romania(bot)
    response = await bot.text(ANA, "mi-au pus 450 lei pe card")
    assert response.action == "question"
    assert labels(bot) == DIRECTION_RO
    assert live(bot) == []  # nothing is filed on a guess
    record = last(bot)
    response = await bot.tap(ANA, f"rc:{record.seq}:inc")
    assert response.action == "saved"
    (filed,) = live(bot)
    assert (filed.kind, filed.amount) == ("income", D("450.00"))
    assert "încasare 450,00 lei" in bot.telegram.last_text(ANA)


async def test_unknown_direction_answered_as_a_payment_is_classified_by_the_rules(bot: Bot) -> None:
    await romania(bot)
    await bot.text(ANA, "260 lei de la Vlad, hosting factura 8")
    record = last(bot)
    assert labels(bot) == DIRECTION_RO
    response = await bot.tap(ANA, f"rc:{record.seq}:exp")
    assert response.action == "saved"
    (filed,) = live(bot)
    assert (filed.kind, filed.category, filed.deductibility) == ("expense", "software", "full")


async def test_not_a_business_operation_files_nothing(bot: Bot) -> None:
    await romania(bot, "en")
    response = await bot.text(ANA, "put 700 lei of my own money into the business account", "en")
    assert response.action == "question"
    assert "art. 68 (3) a)" in bot.telegram.last_text(ANA)
    assert labels(bot)[0] == "Income from the business"
    record = last(bot)
    response = await bot.tap(ANA, f"rc:{record.seq}:none", "en")
    assert response.action == "not_an_operation"
    assert live(bot) == []
    assert "not an operation of the business" in bot.telegram.last_text(ANA)


async def test_interest_received_and_a_loan_received_are_never_filed_without_an_answer(
    bot: Bot,
) -> None:
    await romania(bot)
    for text in ("dobândă primită 14 lei", "am luat un împrumut de 6000 lei"):
        response = await bot.text(ANA, text)
        assert response.action == "question", text
        assert labels(bot) == DIRECTION_RO
        await bot.tap(ANA, f"rc:{last(bot).seq}:none")
    assert live(bot) == []


async def test_an_unrecognised_expense_goes_through_the_category_choice(bot: Bot) -> None:
    await romania(bot)
    await bot.text(ANA, "am plătit 340 lei flanșă zincată factura 12")
    record = last(bot)
    assert record.status == "pending"
    await bot.tap(ANA, f"rc:{record.seq}:full")  # "100% activitate"
    assert "Altceva, pentru activitate" in labels(bot)
    assert "Nu e o cheltuială (bani proprii, împrumut, transfer)" in labels(bot)
    assert live(bot) == []  # "for the activity" alone deducts nothing
    chosen = labels(bot).index("Materiale consumabile și obiecte de inventar")
    response = await bot.tap(ANA, f"rc:{record.seq}:c{chosen}")
    assert response.action == "saved"
    (filed,) = live(bot)
    assert (filed.category, filed.deductibility, filed.share) == ("consumabile", "full", D(1))


async def test_something_else_is_held_back_and_listed_in_the_summary(bot: Bot) -> None:
    await romania(bot)
    await bot.text(ANA, "am plătit 340 lei flanșă zincată factura 12")
    record = last(bot)
    await bot.tap(ANA, f"rc:{record.seq}:full")
    other = labels(bot).index("Altceva, pentru activitate")
    response = await bot.tap(ANA, f"rc:{record.seq}:c{other}")
    assert response.action == "saved"
    (filed,) = live(bot)
    assert (filed.category, filed.deductibility, filed.share) == ("alte_cheltuieli", "none", D(0))
    reply = bot.telegram.last_text(ANA)
    assert "Deducere reținută" in reply and "de verificat" in reply
    await bot.text(ANA, "/registru")
    summary = bot.telegram.last_text(ANA)
    assert "Cheltuieli deductibile: 0,00 lei" in summary
    assert "De verificat — deducere reținută" in summary
    assert f"nr. {filed.seq} · flanșă zincată: 340,00 lei" in summary


async def test_not_an_expense_at_the_category_choice_files_nothing(bot: Bot) -> None:
    await romania(bot)
    await bot.text(ANA, "am plătit 500 lei lui Sorin pentru ceva")
    record = last(bot)
    await bot.tap(ANA, f"rc:{record.seq}:full")
    index = labels(bot).index("Nu e o cheltuială (bani proprii, împrumut, transfer)")
    response = await bot.tap(ANA, f"rc:{record.seq}:c{index}")
    assert response.action == "not_an_operation"
    assert live(bot) == []


async def test_the_interest_part_of_an_instalment_can_be_typed(bot: Bot) -> None:
    await romania(bot)
    response = await bot.text(ANA, "rata la credit 1500 lei")
    assert response.action == "question"
    assert "Cât din rată este dobândă?" in bot.telegram.last_text(ANA)
    response = await bot.text(ANA, "320")
    assert response.action == "saved"
    filed = {record.category: record for record in live(bot)}
    assert filed["dobanzi_bancare"].amount == D("320.00")
    assert filed["dobanzi_bancare"].deductibility == "full"
    assert filed["in_afara_cheltuielilor"].amount == D("1180.00")
    assert filed["in_afara_cheltuielilor"].deductibility == "none"


async def test_an_instalment_can_be_filed_whole_as_non_deductible(bot: Bot) -> None:
    await romania(bot)
    await bot.text(ANA, "rata la credit 1500 lei")
    record = last(bot)
    response = await bot.tap(ANA, f"rc:{record.seq}:c0")
    assert response.action == "saved"
    (filed,) = live(bot)
    assert (filed.amount, filed.deductibility) == (D("1500.00"), "none")


async def test_moldova_money_received_with_an_unknown_verb_is_not_filed_as_an_expense(
    bot: Bot,
) -> None:
    await moldova(bot)
    response = await bot.text(ANA, "mi-au pus 900 lei pe card")
    assert response.action == "question"
    assert labels(bot) == DIRECTION_RO
    assert live(bot) == []
    await bot.tap(ANA, f"rc:{last(bot).seq}:inc")
    (filed,) = live(bot)
    assert (filed.kind, filed.amount, filed.book_currency) == ("income", D("900.00"), "MDL")


async def test_moldova_cash_taken_off_the_card_is_asked_about_not_filed(bot: Bot) -> None:
    await moldova(bot)
    response = await bot.text(ANA, "am luat 1000 lei cash de pe card")
    assert response.action == "question"
    assert "între conturile tale" in bot.telegram.last_text(ANA)
    assert live(bot) == []
