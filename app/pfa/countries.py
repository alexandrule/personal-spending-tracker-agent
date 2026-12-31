"""The countries the bookkeeping core can keep books for, and how to reach each one's rules.

One ``Country`` object per country code. The bot never imports a country's modules: it
looks the user's country up here and calls the functions on the object, so the books of
one country are never built with another country's rules.

Registered: Romania ("RO", modules in ``app/pfa``) and the Republic of Moldova ("MD",
package ``app/pfa/md``, six regimes including the IT Park resident).

Adding a country:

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

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from app.pfa.types import Entry, Profile, ReadResult, Record, Treatment

# Onboarding questions the bot knows how to ask, in the order they are asked.
ONBOARDING_STEPS = ("regime", "vat", "insurance")
# Questions a country may ask after the regime, for some regimes only
# (``Country.onboarding_by_regime``): "employee" and "insured" store
# ``has_other_insurance`` (they differ in the wording of the question), "pensioner" stores
# ``pensioner``, and "exemption" (a personal exemption already used at a workplace) stores
# ``exemption_used_at_work``. "employees" asks a number (how many employees worked this
# month under an employment contract) and stores the user's headcount.
REGIME_STEPS = ("employee", "pensioner", "insured", "exemption", "employees")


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
    # Shown when the user taps "Nu știu" at the regime question (a short description of
    # the regimes, never advice); the question is then asked again. Empty: "Nu știu" is
    # stored as the regime "unknown" straight away.
    regime_help_ro: str = ""
    regime_help_en: str = ""
    # Extra questions asked right after the regime, by regime key; each is one of
    # REGIME_STEPS. Only questions whose answer changes a figure belong here.
    onboarding_by_regime: Mapping[str, tuple[str, ...]] | None = None
    # Regime keys under which an expense does not change the tax: after sign-up the bot
    # invites the first income instead of the first expense.
    income_first: tuple[str, ...] = ()
    # A line shown under a filed record that was converted from another currency (the
    # conversion rule and its legal reference). Empty: nothing is shown.
    fx_note_ro: str = ""
    fx_note_en: str = ""
    # deadlines_text(records, profile, today, lang) -> the next payment and filing dates
    # for /scadente. ``records`` holds all the user's active records. None: not available.
    deadlines_text: Callable[[Sequence[Record], Profile, date, str], str] | None = None
    # fx_day(operation_date) -> the day whose official rate converts a foreign-currency
    # operation (Romania: the last banking day before it). None: the operation date itself.
    fx_day: Callable[[date], date] | None = None
    # classify_income(entry, profile) -> Treatment or None. A regime whose income needs a
    # treatment (a category, a one-tap question) returns one; None: income is filed as read.
    classify_income: Callable[[Entry, Profile], Treatment | None] | None = None
    # reread(text, result, profile) -> ReadResult: the shared reader's result as the user's
    # regime means it (a company owner's "factura 12 către Acme" is revenue, not a payment).
    # None, or a regime the country does not single out: the result is used as read.
    reread: Callable[[str, ReadResult, Profile], ReadResult] | None = None
    # Regime key -> (Romanian, English): the conversion line under a converted record where
    # the regime has its own rule; other regimes use ``fx_note_ro`` / ``fx_note_en``.
    fx_note_by_regime: Mapping[str, tuple[str, str]] | None = None
    # Regime key -> (Romanian, English): the first message suggested after sign-up, with a
    # ``{days}`` placeholder; other regimes get the bot's generic invitation.
    first_entry_by_regime: Mapping[str, tuple[str, str]] | None = None
    # Regime key -> text key -> (Romanian, English): texts a regime words for itself in
    # place of the bot's generic ones: "help" (/ajutor), "not_understood" (a message with
    # nothing to file) and "zero_headcount" (said after a headcount of zero).
    texts_by_regime: Mapping[str, Mapping[str, tuple[str, str]]] | None = None
    # Regime keys whose /export also sends a CSV; ``export_csv`` is then called with a
    # third argument, the taxes object (the month-by-month table follows the journal).
    csv_regimes: tuple[str, ...] = ()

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
    for key, extra in (country.onboarding_by_regime or {}).items():
        if key not in known or any(step not in REGIME_STEPS for step in extra):
            raise ValueError(f"{code}: bad onboarding_by_regime entry {key!r}: {extra!r}")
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
        deadlines_text=_romania_deadlines_text,
        fx_day=ro_register.fx_day,
    )


def _romania_deadlines_text(
    records: Sequence[Record], profile: Profile, today: date, lang: str
) -> str:
    """/scadente for Romania: the Declarația unică date held in the rule data, with the
    estimate for that income year. Years without rule data are left out."""
    from dataclasses import replace

    from app.pfa import register as ro_register
    from app.pfa.rules import RulesError
    from app.pfa.rules_money import fmt_date_long, fmt_money

    english = (lang or "ro").lower().startswith("en")
    lines: list[str] = []
    for year in (today.year - 1, today.year):
        scoped = replace(profile, tax_year=year)
        try:
            fiscal = ro_register.build_fiscal_register(records, scoped)
            taxes = ro_register.estimate_taxes(fiscal, scoped)
        except RulesError:
            continue
        if taxes.deadline is None or taxes.deadline < today:
            continue
        when = fmt_date_long(taxes.deadline, "en" if english else "ro")
        if english:
            lines.append(
                f"• {when}: Declarația unică (D212) for income of {year}, filing and "
                f"payment — estimate {fmt_money(taxes.total, 'en')} RON"
            )
        else:
            lines.append(
                f"• {when}: Declarația unică (D212) pentru veniturile din {year}, depunere "
                f"și plată — estimare {fmt_money(taxes.total, 'ro')} lei"
            )
    if not lines:
        return (
            "No dates in the rule data for this period."
            if english
            else "Nu am termene în datele de reguli pentru această perioadă."
        )
    head = "Next dates · Romania" if english else "Următoarele termene · România"
    tail = (
        "The amount is an estimate from your records: check before filing."
        if english
        else "Suma este o estimare din înregistrările tale: de verificat înainte de depunere."
    )
    return "\n".join([head, *lines, tail])


# --------------------------------------------------------------------------- Moldova


def _moldova() -> Country:
    from app.pfa.md import books, regimes, summary
    from app.pfa.md import export as md_export

    return Country(
        code="MD",
        name_ro="Moldova",
        name_en="Moldova",
        book_currency="MDL",
        lei_means="MDL",
        fx_base="MDL",
        regimes=tuple(Regime(*row) for row in regimes.REGIME_TABLE),
        classify=books.classify,
        apply_answer=books.apply_answer,
        build_journal=books.build_journal,
        build_fiscal_register=books.build_fiscal_register,
        estimate_taxes=books.estimate_taxes,
        export_xlsx=md_export.export_xlsx,
        export_pdf=md_export.export_pdf,
        export_csv=md_export.export_csv,
        year_summary_text=summary.year_summary_text,
        # No VAT question: the notes give only the registration threshold, shown as a
        # warning. The other questions depend on the regime (onboarding_by_regime).
        onboarding=("regime",),
        onboarding_by_regime=regimes.FOLLOW_UP,
        income_first=regimes.INCOME_FIRST,
        regime_question_ro=regimes.REGIME_QUESTION_RO,
        regime_question_en=regimes.REGIME_QUESTION_EN,
        regime_help_ro=regimes.REGIME_HELP_RO,
        regime_help_en=regimes.REGIME_HELP_EN,
        currency_label_ro="lei",
        currency_label_en="MDL",
        # Which day's BNM rate the law requires is not confirmed (CF art. 21 alin. (4),
        # UNCONFIRMED): no ``fx_day`` is set, and every converted record says so.
        fx_note_ro=regimes.FX_NOTE_RO,
        fx_note_en=regimes.FX_NOTE_EN,
        deadlines_text=summary.deadlines_text,
        classify_income=books.classify_income,
        reread=books.reread,
        fx_note_by_regime=regimes.FX_NOTE_BY_REGIME,
        first_entry_by_regime=regimes.FIRST_ENTRY,
        texts_by_regime=regimes.TEXTS_BY_REGIME,
        csv_regimes=("rezident_it_park",),
    )


_BUILTIN: tuple[Callable[[], Country], ...] = (_romania, _moldova)
