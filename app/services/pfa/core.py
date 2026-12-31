"""The bookkeeping core as the platform sees it: readers, exchange rates and countries.

The platform never imports ``app.pfa.reader`` and friends at import time; the real
functions are resolved inside ``load_core`` so tests can pass fakes and the app
still starts while the public bot is disabled.

Reading a message and looking up a rate are the same for every country (they take the
country's currency as an argument). Everything that depends on tax rules (classifying,
the registers, the tax estimate, the exports) is reached through the user's ``Country``
object from ``app.pfa.countries``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.pfa.countries import Country
    from app.pfa.types import ReadResult

DEFAULT_COUNTRY = "RO"


class UnknownCountry(RuntimeError):
    """A user's country has no rules registered: nothing may be filed or computed."""


@dataclass(frozen=True)
class PfaCore:
    # read_message(text, today, default_currency, lei_means) -> ReadResult
    read_message: Callable[[str, date, str, str], ReadResult]
    # read_receipt_image(data, mime, today, lei_means) -> ReadResult
    read_receipt_image: Callable[[bytes, str, date, str], Awaitable[ReadResult]]
    # rate(currency, on_date, base) -> units of base per one unit of currency, or None
    rate: Callable[[str, date, str], Awaitable[Decimal | None]]
    # Country code -> country object; the order is the order shown at sign-up.
    countries: Mapping[str, Country]
    # Country code -> salary_floor(year or None): the yearly gross salary from which an
    # employee no longer owes the health-contribution top-up (asked at sign-up and in
    # /profil). A country without such a level has no entry and is not asked.
    salary_floors: Mapping[str, Callable[[int | None], Decimal]] = field(default_factory=dict)

    def country(self, code: str) -> Country:
        """The rules of one country. Never falls back to another country."""
        try:
            return self.countries[code]
        except KeyError:
            raise UnknownCountry(code) from None

    def salary_floor(self, code: str, year: int | None = None) -> Decimal | None:
        rule = self.salary_floors.get(code)
        return rule(year) if rule is not None else None

    @property
    def default_country(self) -> str:
        if DEFAULT_COUNTRY in self.countries:
            return DEFAULT_COUNTRY
        return next(iter(self.countries))


def load_core() -> PfaCore:
    from app.pfa import countries, fx, ocr, reader
    from app.pfa import register as ro_register

    async def read_receipt_image(data: bytes, mime: str, today: date, lei_means: str):
        return await ocr.read_receipt_image(data, mime, today, lei_means=lei_means)

    return PfaCore(
        read_message=reader.read_message,
        read_receipt_image=read_receipt_image,
        rate=fx.rate,
        countries={country.code: country for country in countries.all_countries()},
        salary_floors={"RO": ro_register.cass_waiver_salary},
    )
