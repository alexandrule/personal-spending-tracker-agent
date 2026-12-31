"""The countries the bookkeeping core can keep books for, and how to reach each one's rules.

One ``Country`` object per country code. The bot never imports a country's modules: it
looks the user's country up here and calls the functions on the object, so the books of
one country are never built with another country's rules.

Adding a country (for example Moldova):

1. write its modules next to the Romanian ones (do not move the Romanian files), with
   functions that have the same signatures as the fields of ``Country`` below;
2. build a ``Country(code="MD", ...)`` in a ``_moldova()`` function in this file, with the
   imports inside the function (as ``_romania`` does);
3. add that function to ``_BUILTIN`` at the end of this file. Nothing else has to change:
   with two countries registered the bot asks "România / Moldova" first at sign-up.

Everything a country's functions receive and return uses the shared types in
``app.pfa.types``: ``Entry``, ``Profile`` (``profile.country`` and ``profile.regime`` are
filled in), ``Record`` (amounts in the country's book currency) and ``Treatment``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.pfa.types import Entry, Profile, Record, Treatment

# Onboarding questions the bot knows how to ask, in the order they are asked.
ONBOARDING_STEPS = ("regime", "vat", "insurance")


@dataclass(frozen=True)
class Regime:
    """One tax regime offered at sign-up."""

    key: str  # stored in ``pfa_users.regime`` and passed as ``Profile.regime`` (max 16 chars)
    label_ro: str
    label_en: str
    # Shown once after sign-up when this regime is chosen (for example: "the registers
    # here are built for another regime"). Empty: nothing is shown.
    note_ro: str = ""
    note_en: str = ""


@dataclass(frozen=True)
class Country:
    code: str  # ISO 3166-1 alpha-2, upper case: "RO", "MD"
    name_ro: str
    name_en: str
    book_currency: str  # ISO 4217 code the books are kept in: "RON", "MDL"
    lei_means: str  # what the bare word "lei"/"leu" means for a user of this country
    fx_base: str  # base passed to ``app.pfa.fx.rate`` (normally the book currency)
    regimes: tuple[Regime, ...]  # offered at sign-up, in this order

    # classify(entry, profile) -> Treatment. ``entry`` is already in the book currency.
    classify: Callable[[Entry, Profile], Treatment]
    # apply_answer(treatment, answer, share=None, *, profile=None) -> Treatment, where
    # answer is "business", "mixed" or "personal". When "mixed" has no statutory
    # percentage the result has ``needs_share=True``, share 0 and a follow-up question;
    # the bot then calls again with ``share`` (0..1) stated by the user.
    apply_answer: Callable[..., Treatment]
    # build_journal(records, year) -> journal object (opaque to the bot)
    build_journal: Callable[[Sequence[Record], int], Any]
    # build_fiscal_register(records, profile) -> register object (opaque to the bot).
    # ``records`` holds ALL the user's active records, earlier years included.
    build_fiscal_register: Callable[[Sequence[Record], Profile], Any]
    # estimate_taxes(register, profile) -> taxes object (opaque to the bot)
    estimate_taxes: Callable[[Any, Profile], Any]
    # export_xlsx / export_pdf (journal, register, taxes, holder_name) -> bytes
    export_xlsx: Callable[[Any, Any, Any, str], bytes]
    export_pdf: Callable[[Any, Any, Any, str], bytes]
    # export_csv(journal, holder_name) -> bytes
    export_csv: Callable[[Any, str], bytes]
    # year_summary_text(register, taxes, lang) -> str, lang is "ro" or "en"
    year_summary_text: Callable[[Any, Any, str], str]

    # Which of ONBOARDING_STEPS are asked after the country question.
    onboarding: tuple[str, ...] = ONBOARDING_STEPS
    # parse_share("30%") -> Decimal("0.30") or None; None here: the bot's own parser.
    parse_share: Callable[[str], Decimal | None] | None = None
    # How the bot names the book currency after an amount: ("lei", "RON") -> "45,00 lei"
    # in Romanian, "45.00 RON" in English. None: the ISO code in both languages.
    currency_label_ro: str | None = None
    currency_label_en: str | None = None

    # The sign-up question above the regime buttons; empty: the bot's generic wording.
    regime_question_ro: str = ""
    regime_question_en: str = ""

    def regime(self, key: str) -> Regime | None:
        return next((regime for regime in self.regimes if regime.key == key), None)

    def currency_label(self, lang: str) -> str:
        label = self.currency_label_en if lang == "en" else self.currency_label_ro
        return label or self.book_currency


class UnknownCountry(KeyError):
    """No country is registered under this code."""


_REGISTRY: dict[str, Country] = {}
_loaded = False


def register(country: Country) -> None:
    """Add (or replace) a country. Codes are upper case."""
    code = country.code.strip().upper()
    if code != country.code or len(code) != 2:
        raise ValueError(f"Country code must be two upper-case letters, got {country.code!r}")
    known = {regime.key for regime in country.regimes}
    if not known or any(len(key) > 16 for key in known):
        raise ValueError(f"{code}: at least one regime, each key at most 16 characters")
    if any(step not in ONBOARDING_STEPS for step in country.onboarding):
        raise ValueError(f"{code}: unknown onboarding step in {country.onboarding!r}")
    _REGISTRY[code] = country


def _ensure_loaded() -> None:
    global _loaded
    if not _loaded:
        _loaded = True
        for build in _BUILTIN:
            country = build()
            _REGISTRY.setdefault(country.code, country)


def get(code: str) -> Country:
    """The country registered under ``code``; raises ``UnknownCountry`` (never falls back)."""
    _ensure_loaded()
    try:
        return _REGISTRY[(code or "").strip().upper()]
    except KeyError:
        raise UnknownCountry(code) from None


def all_countries() -> tuple[Country, ...]:
    """Every registered country, in registration order."""
    _ensure_loaded()
    return tuple(_REGISTRY.values())


def codes() -> tuple[str, ...]:
    return tuple(country.code for country in all_countries())


# --------------------------------------------------------------------------- Romania


def _romania() -> Country:
    from app.pfa import classifier, export, summary
    from app.pfa import register as ro_register

    def build_fiscal_register(records: Sequence[Record], profile: Profile) -> Any:
        return ro_register.build_fiscal_register(records, profile)

    def estimate_taxes(fiscal_register: Any, profile: Profile) -> Any:
        return ro_register.estimate_taxes(fiscal_register, profile)

    return Country(
        code="RO",
        name_ro="România",
        name_en="Romania",
        book_currency="RON",
        lei_means="RON",
        fx_base="RON",
        regimes=(
            Regime("sistem_real", "Sistem real", "Real income (sistem real)"),
            Regime(
                "norma",
                "Normă de venit",
                "Income norm (normă de venit)",
                note_ro="Notă: la normă de venit, venitul net se stabilește prin normă (art. 69 "
                "Cod fiscal), deci cheltuielile nu se scad. Registrele de aici sunt făcute "
                "pentru sistem real.",
                note_en="Note: under the income norm, net income is set by the norm (art. 69 of "
                "the Fiscal Code), so expenses are not deducted. The registers here are built "
                "for the real-income system.",
            ),
        ),
        classify=classifier.classify,
        apply_answer=classifier.apply_answer,
        build_journal=ro_register.build_journal,
        build_fiscal_register=build_fiscal_register,
        estimate_taxes=estimate_taxes,
        export_xlsx=export.export_xlsx,
        export_pdf=export.export_pdf,
        export_csv=export.export_csv,
        year_summary_text=summary.year_summary_text,
        parse_share=classifier.parse_share,
        regime_question_ro="Cum este impozitat PFA-ul tău?",
        regime_question_en="How is your PFA taxed?",
        currency_label_ro="lei",
        currency_label_en="RON",
    )


# SLOT FOR MOLDOVA: add ``_moldova`` (a function like ``_romania`` returning
# ``Country(code="MD", book_currency="MDL", lei_means="MDL", fx_base="MDL", ...)``) here.
_BUILTIN: tuple[Callable[[], Country], ...] = (_romania,)
