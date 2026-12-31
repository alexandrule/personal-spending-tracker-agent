"""National Bank of Moldova rates: parsed from a saved document, never from the network."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.pfa import fx

FIXTURE = Path(__file__).parent / "fixtures" / "bnm_2026-12-30.xml"
DAY = date(2026, 12, 30)
XML = FIXTURE.read_text(encoding="utf-8")


def bnm(calls: list[str] | None = None, today: date = DAY, body: str | None = XML) -> fx.BnmRates:
    async def fetcher(url: str) -> str | None:
        if calls is not None:
            calls.append(url)
        return body

    return fx.BnmRates(fetcher, today=lambda: today)


def test_parse_gives_mdl_per_one_unit_with_the_nominal_applied() -> None:
    day, rates = fx.parse_bnm(XML)
    assert day == DAY and len(rates) == 40
    assert rates["EUR"] == Decimal("20.0250")
    assert rates["USD"] == Decimal("18.7518")
    assert rates["RON"] == Decimal("3.7427")
    assert rates["UAH"] == Decimal("0.4156")
    assert rates["ALL"] == Decimal("2.2458") / 10  # quoted per 10 units
    assert all(value > 0 for value in rates.values())
    assert fx.parse_bnm(XML.encode("utf-8"))[1]["EUR"] == Decimal("20.0250")


@pytest.mark.parametrize(
    "body",
    [
        "",
        "not xml",
        "<ValCurs Date='31.02.2026'><Valute><CharCode>EUR</CharCode></Valute></ValCurs>",
        "<Other Date='30.12.2026'/>",
        '<!DOCTYPE x [<!ENTITY a "b">]><ValCurs Date="30.12.2026"/>',
    ],
)
def test_parse_refuses_what_it_cannot_read(body: str) -> None:
    assert fx.parse_bnm(body) == (None, {})


def test_bad_values_are_skipped_not_guessed() -> None:
    body = (
        '<ValCurs Date="30.12.2026">'
        "<Valute><CharCode>EUR</CharCode><Nominal>1</Nominal><Value>x</Value></Valute>"
        "<Valute><CharCode>USD</CharCode><Nominal>0</Nominal><Value>18</Value></Valute>"
        "<Valute><CharCode>GBP</CharCode><Nominal>1</Nominal><Value>25.1</Value></Valute>"
        "</ValCurs>"
    )
    assert fx.parse_bnm(body) == (DAY, {"GBP": Decimal("25.1")})


async def test_rate_asks_for_the_day_once_and_caches_it() -> None:
    calls: list[str] = []
    rates = bnm(calls)
    assert await rates.rate("eur", DAY) == Decimal("20.0250")
    assert await rates.rate("USD", DAY) == Decimal("18.7518")
    assert await rates.rate("XXX", DAY) is None  # not published: no guess
    assert calls == ["https://www.bnm.md/en/official_exchange_rates?get_xml=1&date=30.12.2026"]
    assert await rates.rate("MDL", DAY) == 1 and await rates.rate("lei", DAY) == 1


async def test_another_days_document_a_future_date_or_no_answer_give_none() -> None:
    # The feed answered with the document of the 30th: it is not the rate of the 29th.
    assert await bnm().rate("EUR", date(2026, 12, 29)) is None
    assert await bnm(today=date(2026, 12, 29)).rate("EUR", DAY) is None  # future date
    assert await bnm(body=None).rate("EUR", DAY) is None
    assert await bnm(body="garbage").rate("EUR", DAY) is None

    async def failing(url: str) -> str:
        raise OSError("network down")

    assert await fx.BnmRates(failing, today=lambda: DAY).rate("EUR", DAY) is None


async def test_the_mdl_provider_is_registered_and_bases_never_cross(monkeypatch) -> None:
    monkeypatch.setattr(fx, "_bnm_default", bnm())
    assert {"RON", "MDL"} <= set(fx.provider_bases())
    assert await fx.rate("EUR", DAY, base="MDL") == Decimal("20.0250")
    assert await fx.rate("RON", DAY, base="MDL") == Decimal("3.7427")
    assert await fx.rate("MDL", DAY, base="MDL") == 1

    async def no_bnr(url: str) -> None:
        return None

    monkeypatch.setattr(fx, "_default", fx.BnrRates(no_bnr, today=lambda: DAY))
    # Base RON is answered by the BNR provider only: with BNR unreachable there is no
    # rate, and the BNM figure is never used in its place.
    assert await fx.rate("EUR", DAY, base="RON") is None
    assert await fx.rate_to_ron("MDL", DAY) is None
