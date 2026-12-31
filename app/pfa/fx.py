"""Exchange rates into a book currency, one official provider per currency.

``rate(currency, on_date, base)`` looks up the provider registered for ``base`` (see the
provider registry at the end of the file). Base RON is served by the National Bank of
Romania (BNR) public XML feeds described below; base MDL by the National Bank of Moldova
(BNM) feed described in its own section.

Feeds (same XML shape, a ``Cube`` per banking day with ``Rate`` children):

- https://www.bnr.ro/nbrfxrates.xml            the latest banking day
- https://www.bnr.ro/nbrfxrates10days.xml      the last ten banking days
- https://www.bnr.ro/files/xml/years/nbrfxrates{YEAR}.xml   one whole year

``rate_to_ron`` returns how many RON one unit of the currency is worth, using the rate
published for that date or, on weekends and holidays, the last one published before it.
Which day's rate a tax rule requires is the caller's decision; this module only looks
rates up. It returns ``None`` when the rate cannot be fetched: it never guesses.
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

URL_LATEST = "https://www.bnr.ro/nbrfxrates.xml"
URL_TEN_DAYS = "https://www.bnr.ro/nbrfxrates10days.xml"
URL_YEAR = "https://www.bnr.ro/files/xml/years/nbrfxrates{year}.xml"
FIRST_YEAR = 2005  # yearly files exist from the 2005 redenomination onwards
MAX_GAP_DAYS = 10  # longest run without a published rate we accept (long holidays)
REFRESH_SECONDS = 900.0  # how often a file that still grows (current year) may be re-fetched

Fetcher = Callable[[str], Awaitable[str | bytes | None]]
Rates = dict[date, dict[str, Decimal]]


async def _http_fetch(url: str) -> str | None:
    """Default fetcher. Any failure (network, status, timeout) gives ``None``."""
    try:
        import httpx

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            response = await client.get(url, headers={"Accept": "application/xml"})
            if response.status_code != 200:
                return None
            return response.text
    except Exception:  # noqa: BLE001 - contract: never raise, return None
        return None


def parse_rates(xml_text: str | bytes) -> Rates:
    """Parse a BNR file into ``{date: {currency: RON per one unit}}``.

    The ``multiplier`` attribute is applied (HUF, JPY and others are quoted per 100 units).
    Tags are matched without their namespace, because the namespace differs between files.
    """
    if isinstance(xml_text, bytes):
        xml_text = xml_text.decode("utf-8", errors="replace")
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        return {}  # the BNR files have neither; refuse anything that could expand entities
    try:
        root = ET.fromstring(xml_text.lstrip("\ufeff \r\n\t"))
    except ET.ParseError:
        return {}
    out: Rates = {}
    for cube in root.iter():
        if cube.tag.rsplit("}", 1)[-1] != "Cube":
            continue
        try:
            day = date.fromisoformat((cube.get("date") or "").strip())
        except ValueError:
            continue
        rates = out.setdefault(day, {})
        for rate in cube:
            if rate.tag.rsplit("}", 1)[-1] != "Rate":
                continue
            currency = (rate.get("currency") or "").strip().upper()
            try:
                value = Decimal((rate.text or "").strip())
                multiplier = Decimal((rate.get("multiplier") or "1").strip())
            except InvalidOperation:
                continue
            if currency and value > 0 and multiplier > 0:
                rates[currency] = value / multiplier
    return out


class BnrRates:
    """Rate lookup with an injectable fetcher and an in-memory cache."""

    def __init__(
        self,
        fetcher: Fetcher | None = None,
        today: Callable[[], date] = date.today,
        refresh_seconds: float = REFRESH_SECONDS,
    ) -> None:
        self._fetcher = fetcher or _http_fetch
        self._today = today
        self._refresh = refresh_seconds
        self._rates: Rates = {}
        self._loaded: dict[str, float] = {}  # url -> monotonic time of the last good fetch

    def clear(self) -> None:
        self._rates.clear()
        self._loaded.clear()

    def _lookup(self, currency: str, on_date: date) -> Decimal | None:
        for back in range(MAX_GAP_DAYS + 1):
            day_rates = self._rates.get(on_date - timedelta(days=back))
            if day_rates is None:
                continue
            # The most recent published day decides, even if this currency is absent from it.
            return day_rates.get(currency)
        return None

    def _has_day(self, on_date: date) -> bool:
        return any(
            (on_date - timedelta(days=back)) in self._rates for back in range(MAX_GAP_DAYS + 1)
        )

    async def _load(self, url: str, final: bool) -> None:
        """Fetch one file into the cache. ``final`` files (past years) are fetched once."""
        fetched = self._loaded.get(url)
        now = time.monotonic()
        if fetched is not None and (final or now - fetched < self._refresh):
            return
        try:
            body = await self._fetcher(url)
        except Exception:  # noqa: BLE001 - contract: never raise, return None
            return
        if not body:
            return
        parsed = parse_rates(body)
        if not parsed:
            return
        for day, rates in parsed.items():
            self._rates.setdefault(day, {}).update(rates)
        self._loaded[url] = now

    async def rate(self, currency: str, on_date: date) -> Decimal | None:
        currency = (currency or "").strip().upper()
        if currency in ("RON", "LEI"):
            return Decimal(1)
        if not currency or not isinstance(on_date, date):
            return None
        today = self._today()
        if on_date > today or on_date.year < FIRST_YEAR:
            return None  # no rate exists yet for a future date
        if self._covers(on_date):
            return self._lookup(currency, on_date)

        age = (today - on_date).days
        sources: list[tuple[str, bool]] = []
        if age <= 1:
            sources.append((URL_LATEST, False))
        if age <= 12:
            sources.append((URL_TEN_DAYS, False))
        sources.append((URL_YEAR.format(year=on_date.year), on_date.year < today.year))
        if on_date.month == 1 and on_date.day <= MAX_GAP_DAYS and on_date.year > FIRST_YEAR:
            # Early January: the last published rate may be in the previous year's file.
            sources.append((URL_YEAR.format(year=on_date.year - 1), True))
        for url, final in sources:
            await self._load(url, final)
            if self._covers(on_date):
                return self._lookup(currency, on_date)
        return self._lookup(currency, on_date) if self._has_day(on_date) else None

    def _covers(self, on_date: date) -> bool:
        """True when the cache certainly holds the rate that applies to ``on_date``.

        That is the case when the day itself is cached, or when a later published day is
        cached too (so the gap before it is a weekend or holiday, not missing data).
        """
        if on_date in self._rates:
            return True
        if not self._has_day(on_date):
            return False
        return any(day > on_date for day in self._rates)


_default = BnrRates()


def set_fetcher(fetcher: Fetcher | None) -> None:
    """Replace the fetcher used for base RON (tests, or a shared HTTP client)."""
    global _default
    _default = BnrRates(fetcher)


async def _bnr_rate(currency: str, on_date: date) -> Decimal | None:
    return await _default.rate(currency, on_date)


# --------------------------------------------------------------------------- BNM (MDL)
#
# National Bank of Moldova, official exchange rates, one document per calendar day:
#   https://www.bnm.md/en/official_exchange_rates?get_xml=1&date=DD.MM.YYYY
# <ValCurs Date="30.12.2026"><Valute><CharCode>EUR</CharCode><Nominal>1</Nominal>
# <Value>20.0250</Value></Valute>...</ValCurs>: ``Value`` is lei for ``Nominal`` units,
# so MDL per one unit = Value / Nominal. Weekends are served with their own date, so
# there is no fallback to an earlier day: a document for another date is not used.
BNM_URL = "https://www.bnm.md/en/official_exchange_rates?get_xml=1&date={day}"
BNM_FIRST_YEAR = 1994  # the leu was introduced in November 1993


def bnm_url(on_date: date) -> str:
    return BNM_URL.format(day=on_date.strftime("%d.%m.%Y"))


def parse_bnm(xml_text: str | bytes) -> tuple[date | None, dict[str, Decimal]]:
    """Parse one BNM document into ``(its date, {currency: MDL per one unit})``.

    Anything unreadable gives ``(None, {})``; a currency with a bad value is skipped.
    """
    if isinstance(xml_text, bytes):
        xml_text = xml_text.decode("utf-8", errors="replace")
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        return None, {}  # the BNM feed has neither; refuse anything that could expand
    try:
        root = ET.fromstring(xml_text.lstrip("\ufeff \r\n\t"))
    except ET.ParseError:
        return None, {}
    if root.tag != "ValCurs":
        return None, {}
    try:
        day_text = (root.get("Date") or "").strip()
        day = date(int(day_text[6:10]), int(day_text[3:5]), int(day_text[0:2]))
    except ValueError:
        return None, {}
    rates: dict[str, Decimal] = {}
    for valute in root.iter("Valute"):
        code = (valute.findtext("CharCode") or "").strip().upper()
        try:
            value = Decimal((valute.findtext("Value") or "").strip())
            nominal = Decimal((valute.findtext("Nominal") or "1").strip())
        except InvalidOperation:
            continue
        if code and value > 0 and nominal > 0:
            rates[code] = value / nominal
    return day, rates


class BnmRates:
    """BNM rate lookup with an injectable fetcher and an in-memory cache per day."""

    def __init__(
        self, fetcher: Fetcher | None = None, today: Callable[[], date] = date.today
    ) -> None:
        self._fetcher = fetcher or _http_fetch
        self._today = today
        self._days: dict[date, dict[str, Decimal]] = {}

    def clear(self) -> None:
        self._days.clear()

    async def rate(self, currency: str, on_date: date) -> Decimal | None:
        currency = (currency or "").strip().upper()
        if currency in ("MDL", "LEI"):
            return Decimal(1)
        if not currency or not isinstance(on_date, date):
            return None
        if on_date > self._today() or on_date.year < BNM_FIRST_YEAR:
            return None  # no official rate exists yet for a future date
        if on_date not in self._days:
            try:
                body = await self._fetcher(bnm_url(on_date))
            except Exception:  # noqa: BLE001 - contract: never raise, return None
                return None
            if not body:
                return None
            day, rates = parse_bnm(body)
            if day != on_date or not rates:
                return None  # another day's document is not this day's official rate
            self._days[on_date] = rates
        return self._days[on_date].get(currency)


_bnm_default = BnmRates()


def set_bnm_fetcher(fetcher: Fetcher | None) -> None:
    """Replace the fetcher used for base MDL (tests, or a shared HTTP client)."""
    global _bnm_default
    _bnm_default = BnmRates(fetcher)


async def _bnm_rate(currency: str, on_date: date) -> Decimal | None:
    return await _bnm_default.rate(currency, on_date)


# --------------------------------------------------------------------------- providers
#
# One provider per book currency ("base"): an async callable ``(currency, on_date)`` that
# returns how many units of the base one unit of ``currency`` is worth, or ``None``.
# A provider answers for its own central bank only; rates are never crossed between banks.
Provider = Callable[[str, date], Awaitable[Decimal | None]]

_PROVIDERS: dict[str, Provider] = {
    "RON": _bnr_rate,  # National Bank of Romania (BNR), above
    "MDL": _bnm_rate,  # National Bank of Moldova (BNM), above
}


def register_provider(base: str, provider: Provider) -> None:
    """Set (or replace) the rate provider for one book currency."""
    _PROVIDERS[base.strip().upper()] = provider


def provider_bases() -> tuple[str, ...]:
    return tuple(sorted(_PROVIDERS))


async def rate(currency: str, on_date: date, base: str = "RON") -> Decimal | None:
    """Units of ``base`` per one unit of ``currency`` on ``on_date``.

    ``None`` when there is no provider for ``base`` or the rate cannot be fetched: it never
    guesses. The same currency as the base is always 1.
    """
    base = (base or "").strip().upper()
    currency = (currency or "").strip().upper()
    if not currency or not base:
        return None
    if currency == base:
        return Decimal(1)
    provider = _PROVIDERS.get(base)
    if provider is None:
        return None
    try:
        return await provider(currency, on_date)
    except Exception:  # noqa: BLE001 - contract: never raise, return None
        return None


async def rate_to_ron(currency: str, on_date: date) -> Decimal | None:
    """RON per one unit of ``currency`` on ``on_date``; ``None`` when it cannot be fetched."""
    return await rate(currency, on_date, "RON")
