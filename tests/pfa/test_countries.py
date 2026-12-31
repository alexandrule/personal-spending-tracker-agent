"""The country registry: Romania is registered with the real modules; nothing falls back."""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa import classifier, countries, export, fx, register, summary
from app.pfa.reader import read_message
from app.pfa.types import Entry, Profile, Record

TODAY = date(2026, 3, 14)


def test_romania_is_registered_with_the_existing_modules() -> None:
    ro = countries.get("RO")
    assert "RO" in countries.codes()
    assert (ro.book_currency, ro.lei_means, ro.fx_base) == ("RON", "RON", "RON")
    assert [r.key for r in ro.regimes] == ["sistem_real", "norma"]
    assert all(r.label_ro and r.label_en for r in ro.regimes)
    assert ro.onboarding == ("regime", "vat", "insurance")
    assert ro.classify is classifier.classify
    assert ro.apply_answer is classifier.apply_answer
    assert ro.build_journal is register.build_journal
    assert ro.export_xlsx is export.export_xlsx
    assert ro.export_pdf is export.export_pdf
    assert ro.export_csv is export.export_csv
    assert ro.year_summary_text is summary.year_summary_text
    assert ro.currency_label("ro") == "lei" and ro.currency_label("en") == "RON"


def test_an_unknown_country_is_an_error_not_a_fallback() -> None:
    with pytest.raises(countries.UnknownCountry):
        countries.get("XX")
    with pytest.raises(countries.UnknownCountry):
        countries.get("")


def test_registration_checks_the_shape() -> None:
    ro = countries.get("RO")
    with pytest.raises(ValueError):
        countries.register(countries.Country(**{**ro.__dict__, "code": "ro"}))
    with pytest.raises(ValueError):
        countries.register(countries.Country(**{**ro.__dict__, "code": "QQ", "regimes": ()}))
    with pytest.raises(ValueError):
        countries.register(
            countries.Country(**{**ro.__dict__, "code": "QQ", "onboarding": ("shoe_size",)})
        )
    assert "QQ" not in countries.codes()


def test_romania_runs_end_to_end_through_the_registry() -> None:
    ro = countries.get("RO")
    profile = Profile(tax_year=2026, country="RO", regime="sistem_real")
    entry = Entry(kind="expense", amount=Decimal(300), description="curent", doc_type="factura")
    asked = ro.classify(entry, profile)
    assert asked.question_ro and asked.question_en
    needs = ro.apply_answer(asked, "mixed", profile=profile)
    assert needs.needs_share and needs.share == 0 and needs.question_ro
    mixed = ro.apply_answer(asked, "mixed", ro.parse_share("30%"), profile=profile)
    assert (mixed.deductibility, mixed.share, mixed.needs_share) == ("limited", Decimal("0.3"), False)

    records = [
        Record(
            id="1",
            kind="income",
            date=date(2026, 2, 1),
            amount=Decimal(1000),
            payment="bank",
            doc_type="factura",
            doc_number="1",
            description="servicii",
        ),
        Record(
            id="2",
            kind="expense",
            date=date(2026, 2, 2),
            amount=Decimal(300),
            payment="cash",
            doc_type="factura",
            doc_number="9",
            description="curent",
            category=mixed.category,
            deductibility=mixed.deductibility,
            share=mixed.share,
            cap_key=mixed.cap_key,
        ),
    ]
    fiscal = ro.build_fiscal_register(records, profile)
    taxes = ro.estimate_taxes(fiscal, profile)
    assert fiscal.gross_income == Decimal(1000)
    assert fiscal.total_deductible == Decimal(90)
    journal = ro.build_journal(records, 2026)
    assert ro.export_csv(journal, "Ana Pop")
    assert "2026" in ro.year_summary_text(fiscal, taxes, "ro")


def test_carried_losses_come_from_the_profile_unless_passed() -> None:
    ro = countries.get("RO")
    income = Record(
        id="1",
        kind="income",
        date=date(2026, 2, 1),
        amount=Decimal(100000),
        payment="bank",
        doc_type="factura",
        doc_number="1",
        description="servicii",
    )
    plain = Profile(tax_year=2026)
    with_losses = Profile(tax_year=2026, carried_losses=Decimal(5000))
    fiscal = ro.build_fiscal_register([income], plain)
    assert register.estimate_taxes(fiscal, plain).carried_losses_used == 0
    assert register.estimate_taxes(fiscal, with_losses).carried_losses_used == Decimal(5000)
    assert register.estimate_taxes(
        fiscal, with_losses, carried_losses=Decimal(0)
    ).carried_losses_used == 0


@pytest.mark.parametrize(
    ("text", "kwargs", "currency"),
    [
        ("hârtie 45 lei bon", {}, "RON"),
        ("hârtie 45 lei bon", {"lei_means": "MDL"}, "MDL"),
        ("paper 45 lei receipt", {"lei_means": "MDL"}, "MDL"),
        ("paper 45 lei receipt", {"default_currency": "MDL", "lei_means": "MDL"}, "MDL"),
        ("hârtie 45 lei bon", {"default_currency": "MDL", "lei_means": "RON"}, "RON"),
        ("hârtie 45 ron bon", {"lei_means": "MDL"}, "RON"),
        ("paper 45 EUR receipt", {"lei_means": "MDL"}, "EUR"),
    ],
)
def test_the_bare_word_lei_means_what_the_caller_says(text, kwargs, currency) -> None:
    result = read_message(text, TODAY, **kwargs)
    assert result.entries[0].currency == currency
    assert result.entries[0].amount == Decimal(45)


async def test_fx_rate_uses_the_provider_of_the_base_and_never_crosses() -> None:
    assert await fx.rate("MDL", TODAY, base="MDL") == Decimal(1)
    assert await fx.rate("EUR", TODAY, base="QQQ") is None  # no provider: no guess
    assert "RON" in fx.provider_bases()

    async def provider(currency: str, on_date: date) -> Decimal | None:
        return {"EUR": Decimal("19.5")}.get(currency)

    fx.register_provider("qqq", provider)
    try:
        assert await fx.rate("eur", TODAY, base="QQQ") == Decimal("19.5")
        assert await fx.rate("USD", TODAY, base="QQQ") is None
    finally:
        fx._PROVIDERS.pop("QQQ")


def test_asset_life_and_put_into_use_come_from_the_record() -> None:
    profile = Profile(tax_year=2026)
    base = {
        "id": "1",
        "kind": "expense",
        "date": date(2026, 1, 10),
        "amount": Decimal(12000),
        "payment": "bank",
        "doc_type": "factura",
        "doc_number": "1",
        "description": "laptop",
        "category": "echipamente_it",
        "deductibility": "depreciation",
    }
    default = register.build_fiscal_register([Record(**base)], profile).assets[0]
    chosen = register.build_fiscal_register(
        [Record(**base, useful_life_years=default.life_months // 12 + 1)], profile
    ).assets[0]
    assert chosen.life_months == default.life_months + 12
    later = register.build_fiscal_register(
        [Record(**base, put_into_use=date(2026, 6, 20))], profile
    ).assets[0]
    assert later.put_into_use == date(2026, 6, 20)
    assert later.months_in_year < default.months_in_year
