"""The rule data: it loads, it is validated, and the review document is in step with it."""

import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.pfa.rules import (
    CONFIDENCE_LEVELS,
    RULES_DIR,
    RulesError,
    available_years,
    load_rules,
    normalize_text,
    parse_rules,
)
from app.pfa.rules.doc import render_markdown
from app.pfa.rules_money import fmt_en, fmt_percent, fmt_plain_ro, fmt_ro, round_lei

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def raw() -> dict:
    return copy.deepcopy(json.loads((RULES_DIR / "2026.json").read_text(encoding="utf-8")))


def test_2026_loads_with_the_values_from_the_notes():
    rules = load_rules(2026)
    assert rules.tax_year == 2026
    assert rules.minimum_wage == Decimal(4050)
    assert rules.rates["income_tax"].rate == Decimal("0.10")
    assert rules.rates["cas"].rate == Decimal("0.25")
    assert rules.rates["cass"].rate == Decimal("0.10")
    assert rules.thresholds["cas_lower"].amount == Decimal(48600)
    assert rules.thresholds["cas_upper"].amount == Decimal(97200)
    assert rules.thresholds["cass_floor"].amount == Decimal(24300)
    assert rules.thresholds["cass_cap"].amount == Decimal(291600)
    assert rules.fixed_asset_threshold == Decimal(5000)
    assert rules.car_monthly_cap == Decimal(1500)
    assert rules.caps["protocol"].rate == Decimal("0.02")
    assert rules.caps["sanatate"].amount_eur == Decimal(400)
    assert rules.caps["pensie_facultativa"].amount_eur == Decimal(400)
    assert rules.caps["abonament_sportiv"].amount_eur == Decimal(100)
    assert rules.caps["cotizatii_profesionale"].amount_eur == Decimal(4000)
    assert rules.caps["contributie_profesionala"].rate == Decimal("0.05")
    assert rules.d212_deadline.isoformat() == "2027-05-25"


def test_journal_columns_are_the_official_eight_in_order():
    assert load_rules(2026).journal_columns == (
        "Nr. crt.",
        "Data",
        "Documentul (fel, număr)",
        "Felul operațiunii (explicații)",
        "Încasări – Numerar",
        "Încasări – Bancă",
        "Plăți – Numerar",
        "Plăți – Bancă",
    )


def test_every_money_rule_has_reference_and_confidence():
    rules = load_rules(2026)
    groups = [
        rules.rates.values(),
        rules.thresholds.values(),
        rules.caps.values(),
        rules.categories.values(),
        rules.asset_classes.values(),
        rules.contributions.values(),
        rules.documents.values(),
        rules.vat.values(),
        [rules.minimum_wage_info, rules.fixed_asset_info, rules.depreciation_start, rules.eur_info],
    ]
    for group in groups:
        for item in group:
            assert item.legal_ref.strip()
            assert item.confidence in CONFIDENCE_LEVELS


def test_unconfirmed_rules_are_flagged_for_review():
    rules = load_rules(2026)
    # Marked UNCONFIRMED in the notes.
    assert rules.depreciation_start.needs_review
    assert rules.eur_info.needs_review
    assert rules.eur_rate is None  # the notes give no euro rate: none is invented
    assert rules.asset_classes["telefon"].needs_review
    assert rules.asset_classes["mobilier"].needs_review
    assert rules.contributions["loss_carry_forward"].needs_review
    assert rules.categories["contabilitate"].needs_review  # Norme list not seen
    assert rules.categories["deplasare"].needs_review
    # Conflicting sources or missing limit: verify.
    assert rules.categories["sponsorizare"].needs_review
    assert rules.caps["pepp"].needs_review
    # Confirmed by two sources.
    assert not rules.categories["combustibil"].needs_review
    assert not rules.caps["protocol"].needs_review
    assert not rules.rates["cas"].needs_review


def test_categories_the_product_needs_exist_with_both_languages():
    rules = load_rules(2026)
    for key in (
        "combustibil",
        "telefon_internet",
        "utilitati",
        "chirie",
        "masa",
        "protocol",
        "alimente",
        "amenzi",
        "echipamente_it",
        "software",
        "neclasificat",
        "alte_cheltuieli",
    ):
        category = rules.categories[key]
        assert category.label_ro and category.label_en
    for category in rules.categories.values():
        if category.ask_business_use:
            assert category.question_ro and category.question_en


def test_missing_year_is_an_error_not_a_silent_fallback():
    assert 2026 in available_years()
    with pytest.raises(RulesError, match="2031"):
        load_rules(2031)


def test_validation_rejects_missing_legal_ref(raw):
    del raw["rates"]["cas"]["legal_ref"]
    with pytest.raises(RulesError, match="legal_ref"):
        parse_rules(raw)


def test_validation_rejects_bad_confidence(raw):
    raw["caps"]["protocol"]["confidence"] = "sure"
    with pytest.raises(RulesError, match="confidence"):
        parse_rules(raw)


def test_validation_rejects_threshold_not_derived_from_wage(raw):
    raw["thresholds"]["cas_lower"]["amount"] = "50000"
    with pytest.raises(RulesError, match="minimum wage"):
        parse_rules(raw)


def test_validation_rejects_unknown_cap_and_duplicate_keyword(raw):
    broken = copy.deepcopy(raw)
    broken["categories"][0]["cap_key"] = "nu_exista"
    with pytest.raises(RulesError, match="cap_key"):
        parse_rules(broken)
    raw["categories"][0]["keywords_ro"].append("Benzină")
    with pytest.raises(RulesError, match="keyword"):
        parse_rules(raw)


def test_validation_rejects_float_numbers(raw):
    raw["rates"]["cas"]["rate"] = 0.25
    with pytest.raises(RulesError, match="strings"):
        parse_rules(raw)


def test_a_new_year_is_only_a_new_file(raw):
    raw["tax_year"] = 2027
    raw["minimum_wage"]["amount"] = "4325"
    for key, wages in (("cas_lower", 12), ("cas_upper", 24), ("cass_floor", 6), ("cass_cap", 72)):
        raw["thresholds"][key]["amount"] = str(4325 * wages)
    rules = parse_rules(raw)
    assert rules.thresholds["cas_lower"].amount == Decimal(51900)
    assert rules.thresholds["cas_upper"].amount == Decimal(103800)
    assert rules.thresholds["cass_floor"].amount == Decimal(25950)


def test_normalize_text_strips_diacritics():
    assert normalize_text("Benzină, MOTORINĂ și Țuică!") == "benzina motorina si tuica"


def test_rounding_and_romanian_formats():
    assert round_lei(Decimal("2.345")) == Decimal("2.35")
    assert round_lei(Decimal("2.344")) == Decimal("2.34")
    assert fmt_ro(Decimal("1234567.5")) == "1.234.567,50"
    assert fmt_ro(Decimal(0)) == "0,00"
    assert fmt_en(Decimal("1234567.5")) == "1,234,567.50"
    assert fmt_plain_ro(Decimal("1234.5")) == "1234,50"
    assert fmt_percent(Decimal("0.02")) == "2%"
    assert fmt_percent(Decimal("0.125")) == "12,5%"
    with pytest.raises(TypeError):
        round_lei(1.5)  # floats are refused


def test_review_document_is_in_step_with_the_data():
    path = REPO / "docs" / "pfa-tax-rules.md"
    assert path.read_text(encoding="utf-8") == render_markdown(load_rules(2026)), (
        "docs/pfa-tax-rules.md is stale: run "
        "`.venv/bin/python -m app.pfa.rules.doc 2026 > docs/pfa-tax-rules.md`"
    )


def test_review_document_lists_every_rule_with_reference_and_confidence():
    rules = load_rules(2026)
    text = render_markdown(rules)
    for category in rules.categories.values():
        assert category.label_ro in text
        assert category.legal_ref in text
    for cap in rules.caps.values():
        assert cap.label_ro in text
    assert "NECONFIRMAT – de verificat" in text
    assert "48.600,00" in text and "291.600,00" in text
