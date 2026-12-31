"""FX tests against fixture XML written to the BNR format (made-up rate values;
bnr.ro is not reachable from the test environment)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from app.pfa import fx
from app.pfa.fx import BnrRates, parse_rates

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date(2026, 6, 17)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeBnr:
    """Serves the fixture files and records every URL asked for."""

    def __init__(self, latest: bool = True) -> None:
        self.calls: list[str] = []
        self.latest = latest

    async def __call__(self, url: str) -> str | None:
        self.calls.append(url)
        if url == fx.URL_LATEST:
            return _fixture("nbrfxrates.xml") if self.latest else None
        if url == fx.URL_TEN_DAYS:
            # the ten-day file is the tail of the year file; reuse it
            return _fixture("nbrfxrates2026.xml")
        if url.endswith("nbrfxrates2026.xml"):
            return _fixture("nbrfxrates2026.xml")
        if url.endswith("nbrfxrates2025.xml"):
            return _fixture("nbrfxrates2025.xml")
        return None


def _rates(fake: FakeBnr, today: date = TODAY) -> BnrRates:
    return BnrRates(fake, today=lambda: today)


def test_parse_handles_multiplier_and_both_namespaces():
    new = parse_rates(_fixture("nbrfxrates2026.xml"))
    old = parse_rates(_fixture("nbrfxrates2025.xml").encode("utf-8"))
    assert new[date(2026, 6, 16)]["EUR"] == Decimal("5.1016")
    assert new[date(2026, 6, 16)]["HUF"] == Decimal("0.013016")
    assert new[date(2026, 6, 16)]["JPY"] == Decimal("0.029016")
    assert old[date(2025, 12, 31)]["HUF"] == Decimal("0.013131")


def test_parse_rejects_garbage_and_entities():
    assert parse_rates("not xml at all") == {}
    assert parse_rates("<html><body>503</body></html>") == {}
    assert parse_rates('<!DOCTYPE x [<!ENTITY a "b">]><DataSet/>') == {}


async def test_ron_is_one_without_fetching():
    fake = FakeBnr()
    assert await _rates(fake).rate("RON", TODAY) == Decimal(1)
    assert await _rates(fake).rate("lei", TODAY) == Decimal(1)
    assert fake.calls == []


async def test_banking_day_rate():
    rates = _rates(FakeBnr())
    assert await rates.rate("EUR", date(2026, 6, 16)) == Decimal("5.1016")
    assert await rates.rate("eur", date(2026, 6, 12)) == Decimal("5.1012")
    assert await rates.rate("USD", TODAY) == Decimal("4.4017")


async def test_weekend_falls_back_to_last_published_rate():
    rates = _rates(FakeBnr())
    assert await rates.rate("EUR", date(2026, 6, 13)) == Decimal("5.1012")  # Saturday
    assert await rates.rate("EUR", date(2026, 6, 14)) == Decimal("5.1012")  # Sunday
    assert await rates.rate("HUF", date(2026, 6, 14)) == Decimal("0.013012")


async def test_new_year_holiday_falls_back_into_previous_year():
    rates = _rates(FakeBnr())
    assert await rates.rate("EUR", date(2026, 1, 2)) == Decimal("5.0831")
    assert await rates.rate("EUR", date(2026, 1, 5)) == Decimal("5.0901")


async def test_past_year_file():
    fake = FakeBnr()
    rates = _rates(fake)
    assert await rates.rate("USD", date(2025, 3, 10)) == Decimal("4.5912")
    assert fake.calls == [fx.URL_YEAR.format(year=2025)]


async def test_cache_avoids_refetching():
    fake = FakeBnr()
    rates = _rates(fake)
    await rates.rate("EUR", date(2026, 6, 12))
    first = len(fake.calls)
    for _ in range(5):
        assert await rates.rate("USD", date(2026, 6, 12)) == Decimal("4.4012")
        assert await rates.rate("EUR", date(2026, 6, 13)) == Decimal("5.1012")
    assert len(fake.calls) == first


async def test_today_before_publication_uses_previous_day():
    rates = _rates(FakeBnr(latest=False))
    assert await rates.rate("EUR", TODAY) == Decimal("5.1016")


async def test_unknown_currency_future_date_and_gap_give_none():
    rates = _rates(FakeBnr())
    assert await rates.rate("XXX", date(2026, 6, 16)) is None
    assert await rates.rate("EUR", date(2026, 6, 18)) is None  # tomorrow
    assert await rates.rate("EUR", date(2026, 3, 20)) is None  # nothing within 10 days
    assert await rates.rate("", TODAY) is None
    assert await rates.rate("GBP", date(2026, 1, 5)) is None  # not quoted that day


async def test_fetch_failure_gives_none_and_is_retried():
    calls = []

    async def broken(url):
        calls.append(url)
        raise OSError("network unreachable")

    rates = BnrRates(broken, today=lambda: TODAY)
    assert await rates.rate("EUR", date(2026, 6, 16)) is None
    assert await rates.rate("EUR", date(2026, 6, 16)) is None
    assert len(calls) >= 2  # a failure is not cached


async def test_module_level_function_uses_injected_fetcher():
    fx.set_fetcher(FakeBnr())
    try:
        assert await fx.rate_to_ron("RON", date(2025, 3, 10)) == Decimal(1)
        assert await fx.rate_to_ron("EUR", date(2025, 3, 10)) == Decimal("4.9771")
        assert await fx.rate_to_ron("EUR", date(2025, 3, 11)) == Decimal("4.9771")
    finally:
        fx.set_fetcher(None)
