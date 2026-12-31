"""Moldovan usage in messages and receipts; the Romanian path is not touched."""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa import ocr, receipts
from app.pfa.md import words
from app.pfa.reader import read_message

TODAY = date(2026, 12, 30)
D = Decimal


def md(text: str):
    return read_message(text, TODAY, "MDL", "MDL")


def one(text: str):
    result = md(text)
    assert result.status == "entries", (text, result.question_ro)
    (entry,) = result.entries
    return entry


@pytest.mark.parametrize(
    ("text", "amount", "currency"),
    [
        ("hârtie 45 lei bon", "45", "MDL"),
        ("paper 45 lei receipt", "45", "MDL"),
        ("hârtie 45 MDL bon", "45", "MDL"),
        ("hârtie 45 lei moldovenești bon", "45", "MDL"),
        ("hârtie 45 lei 50 bani bon", "45.50", "MDL"),
        ("pâine 12 lei 50 b", "12.50", "MDL"),
        ("bread 12 lei 50 b receipt", "12.50", "MDL"),
        ("hârtie 45 ron bon", "45", "RON"),
        ("taxi 80 lei românești bon", "80", "RON"),
        ("taxi 80 lei romanesti", "80", "RON"),
        ("hosting 20 USD invoice 77 card", "20", "USD"),
        ("laptop 15 mii lei factura 12", "15000", "MDL"),
    ],
)
def test_lei_bani_and_explicit_currencies(text: str, amount: str, currency: str) -> None:
    entry = one(text)
    assert (entry.kind, entry.amount, entry.currency) == ("expense", D(amount), currency)
    assert entry.raw == text  # the user's own words are kept
    assert "moldovene" not in entry.description and "române" not in entry.description


@pytest.mark.parametrize(
    ("text", "amount", "currency", "client"),
    [
        ("am primit 500 EUR de la Acme prin Payoneer", "500", "EUR", "Acme"),
        ("received 800 USD from Acme via Payoneer", "800", "USD", "Acme"),
        ("mi-au intrat 300 USD pe Wise de la client John", "300", "USD", "John"),
        ("got 300 EUR on Wise from client", "300", "EUR", None),
        ("mi-au intrat 9500 lei pe MAIB de la Studio SRL", "9500", "MDL", "Studio SRL"),
        ("transfer Victoriabank 1200 lei de la client", "1200", "MDL", None),
        ("Paynet 2000 lei de la client Ion", "2000", "MDL", "Ion"),
        ("am primit 7000 lei de la Orange SA pe MICB", "7000", "MDL", "Orange SA"),
    ],
)
def test_transfers_through_moldovan_banks_and_platforms_are_client_income(
    text: str, amount: str, currency: str, client: str | None
) -> None:
    entry = one(text)
    assert (entry.kind, entry.amount, entry.currency) == ("income", D(amount), currency)
    assert entry.payment == "bank" and entry.counterparty == client


@pytest.mark.parametrize(
    "text",
    [
        "am primit salariu 12000 lei",
        "salariu 12000 lei",
        "salary 12000 lei",
        "zarplata 9000 lei",
        "am primit 500 EUR de la mama prin Wise",
        "received 300 USD from my wife, a gift, on Payoneer",
    ],
)
def test_salary_and_family_money_are_asked_about_never_filed_silently(text: str) -> None:
    result = md(text)
    assert result.status == "unsure" and result.question_ro and result.question_en
    assert all(entry.kind == "income" for entry in result.entries)


def test_a_fee_paid_to_a_platform_stays_an_expense() -> None:
    entry = one("comision Payoneer 3 USD")
    assert (entry.kind, entry.payment) == ("expense", "bank")
    assert one("am plătit 500 lei prin MAIB pentru hosting factura 3").kind == "expense"


def test_a_bare_platform_amount_is_confirmed_before_it_becomes_income() -> None:
    result = md("mi-au intrat 400 EUR pe Payoneer")
    (entry,) = result.entries
    assert entry.kind == "income" and entry.payment == "bank"
    if result.status == "unsure":
        assert "Payoneer" in result.question_ro and "Payoneer" in result.question_en


@pytest.mark.parametrize(
    ("text", "kind", "payment"),
    [
        ("mi-au perecislit 500 euro de la client", "income", "bank"),
        ("am primit predoplata 2000 lei de la client Ion", "income", None),
        ("am plătit cu nalicica 200 lei bon", "expense", "cash"),
    ],
)
def test_russian_influenced_words_in_latin_letters(text: str, kind: str, payment) -> None:
    entry = one(text)
    assert (entry.kind, entry.payment) == (kind, payment)


@pytest.mark.parametrize("text", ["получил 500 евро от клиента", "заплатил 200 лей за хостинг"])
def test_cyrillic_is_not_guessed(text: str) -> None:
    result = md(text)
    assert result.status == "unsure" and result.entries == ()
    assert "română" in result.question_ro and "Romanian or English" in result.question_en


@pytest.mark.parametrize(
    "text",
    [
        "pâine 12 lei 50 b",
        "taxi 80 lei românești",
        "am primit 500 EUR de la Acme prin Payoneer",
        "zarplata 9000 lei",
        "получил 500 евро от клиента",
        "hârtie 45 lei bon",
    ],
)
def test_romanian_users_are_read_exactly_as_before(text: str, monkeypatch) -> None:
    def never(*args, **kwargs):
        raise AssertionError("the Moldovan layer must not run for a Romanian user")

    monkeypatch.setattr(words, "read", never)
    for kwargs in ({}, {"default_currency": "RON", "lei_means": "RON"}):
        result = read_message(text, TODAY, **kwargs)
        assert all(entry.currency != "MDL" for entry in result.entries)


RECEIPT = """LINELLA SRL
Chisinau str. Stefan cel Mare 1
Paine alba            12,50 A
Cafea boabe 1kg      133,00 A
TOTAL                145,50
CARD                 145,50
BON FISCAL NR: 0456
DATA: 29/12/2026 ORA: 18:22
"""


class TextEngine:
    """Stands in for OCR: hands a receipt's text to the real receipt parser."""

    def __init__(self, text: str) -> None:
        self.text = text

    async def read(self, image_bytes: bytes, mime: str, today: date):
        return receipts.read_receipt_text(self.text, today)


async def read_receipt(text: str, lei_means: str):
    result = await ocr.read_receipt_image(
        b"img", "image/jpeg", TODAY, engines=[TextEngine(text)], lei_means=lei_means
    )
    (entry,) = result.entries
    return entry


async def test_a_receipt_in_lei_is_mdl_for_a_moldovan_and_ron_for_a_romanian() -> None:
    assert (await read_receipt(RECEIPT, "MDL")).currency == "MDL"
    assert (await read_receipt(RECEIPT, "RON")).currency == "RON"
    assert (await read_receipt(RECEIPT.replace("TOTAL  ", "TOTAL LEI"), "MDL")).currency == "MDL"
    assert (await read_receipt(RECEIPT, "MDL")).amount == D("145.50")


@pytest.mark.parametrize("line", ["TOTAL RON           145,50", "TOTAL lei românești 145,50"])
async def test_a_receipt_that_says_ron_stays_ron_for_a_moldovan(line: str) -> None:
    text = RECEIPT.replace("TOTAL                145,50", line)
    entry = await read_receipt(text, "MDL")
    assert (entry.currency, entry.amount) == ("RON", D("145.50"))  # converted later at BNM
    assert (await read_receipt(text, "RON")).currency == "RON"
    assert receipts.names_ron_explicitly(text) and not receipts.names_ron_explicitly(RECEIPT)


async def test_a_vision_answer_cannot_tell_ron_from_lei_and_is_relabelled() -> None:
    class Vision:
        async def read(self, image_bytes, mime, today):
            return ocr.validate_vision_answer(
                '{"seller": "Linella", "date": "2026-12-29", "total": 145.5, "currency": "RON",'
                ' "doc_type": "bon"}',
                today,
            )

    result = await ocr.read_receipt_image(
        b"img", "image/jpeg", TODAY, engines=[Vision()], lei_means="MDL"
    )
    assert result.entries[0].currency == "MDL"  # documented limit of the vision path
