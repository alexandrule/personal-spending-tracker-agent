"""Moldovan rule data: every rule is sourced, unknown figures are null, the document is fresh."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.pfa.md.rules import (
    REGIMES,
    RULES_DIR,
    available_years,
    has_year,
    load_rules,
    parse_rules,
)
from app.pfa.md.rules.doc import render_markdown
from app.pfa.rules import CONFIDENCE_LEVELS, RulesError

REPO = Path(__file__).resolve().parents[2]


def test_two_years_are_loaded_and_no_other_year_is_guessed() -> None:
    assert available_years() == (2026, 2027)
    assert has_year(2026) and not has_year(2028)
    with pytest.raises(RulesError):
        load_rules(2028)
    with pytest.raises(RulesError):
        load_rules(2025)


@pytest.mark.parametrize("year", [2026, 2027])
def test_every_rule_has_a_reference_a_confidence_and_both_languages(year: int) -> None:
    rules = load_rules(year)
    assert rules.year == year and len(rules.rules) > 50
    for rule in rules.rules.values():
        assert rule.legal_ref.strip() and rule.confidence in CONFIDENCE_LEVELS
        assert rule.label_ro.strip() and rule.label_en.strip()
        if rule.confidence == "UNCONFIRMED":
            assert rule.needs_review
            assert "de verificat" in rule.ref("ro") and "to be checked" in rule.ref("en")
        if rule.value is None and rule.unit in ("lei", "rate", "day"):
            assert rule.confidence == "UNCONFIRMED", rule.key
    assert {key.split(".")[0] for key in rules.rules} >= set(REGIMES)


def test_the_2026_figures_are_the_ones_in_the_notes() -> None:
    rules = load_rules(2026)
    expected = {
        "antreprenor.rate": "0.15",
        "antreprenor.ceiling": "1200000",
        "antreprenor.upper_rate": "0.35",
        "antreprenor.split_bass": "0.533",
        "antreprenor.payment_day": "25",
        "antreprenor.notice_day": "10",
        "activ_indep.rate": "0.01",
        "activ_indep.minimum": "3000",
        "income_tax.rate": "0.12",
        "exemption.personal": "29700",
        "cnas.fixed_annual": "22878",
        "cnas.fixed_monthly": "1906.50",
        "aoam.full": "12636",
        "aoam.reduced_retail": "2527",
        "vat.threshold": "1500000",
    }
    for key, value in expected.items():
        assert rules.number(key) == Decimal(value), key
    assert rules.rule("antreprenor.rate").legal_ref == "CF art. 69^25"
    assert rules.rule("cet18.deadline").month_day == (4, 30)
    assert rules.rule("aoam.reduced_deadline").month_day == (3, 31)
    assert rules.rule("fx.receipt_date_rate").confidence == "UNCONFIRMED"
    assert rules.rule("activ_indep.ceiling").confidence == "UNCONFIRMED"
    # The split shares other than BASS: one source, and sources differ.
    assert rules.rule("antreprenor.split_aoam").needs_review
    assert not rules.rule("antreprenor.split_bass").needs_review


def test_2027_drafts_and_unknowns_are_null_not_copies_of_2026() -> None:
    rules = load_rules(2027)
    for key in (
        "antreprenor.ceiling",
        "antreprenor.upper_rate",
        "activ_indep.rate",
        "activ_indep.minimum",
        "activ_indep.ceiling",
        "cnas.fixed_annual",
        "cnas.fixed_monthly",
        "vat.threshold",
    ):
        rule = rules.rule(key)
        assert rule.value is None and rule.number is None and rule.needs_review, key
    # Adopted or kept figures the notes do give for 2027.
    assert rules.number("exemption.personal") == Decimal(40020)
    assert rules.number("aoam.full") == Decimal(12636)
    assert rules.number("aoam.reduced_retail") == Decimal(3160)
    assert rules.number("income_tax.rate") == Decimal("0.12")
    # The base rate is kept by the draft but the adopted law was not read: flagged.
    assert rules.number("antreprenor.rate") == Decimal("0.15")
    assert rules.rule("antreprenor.rate").confidence == "UNCONFIRMED"
    assert rules.package["confidence"] == "UNCONFIRMED"


def test_validation_refuses_unsourced_or_wrong_data() -> None:
    good = json.loads((RULES_DIR / "2026.json").read_text(encoding="utf-8"))

    def broken(**change) -> dict:
        data = json.loads(json.dumps(good))
        data["rules"]["antreprenor.rate"].update(change)
        return data

    parse_rules(good)
    for change in (
        {"legal_ref": ""},
        {"confidence": "SURE"},
        {"value": 0.15},  # a float is never accepted for money or rates
        {"value": "1.5"},  # a rate above 100%
        {"value": None},  # a confirmed figure cannot be missing
        {"unit": "percent"},
        {"label_en": " "},
    ):
        with pytest.raises(RulesError):
            parse_rules(broken(**change))
    with pytest.raises(RulesError):
        parse_rules({**good, "country": "RO"})


def test_rules_document_is_in_step_with_the_data() -> None:
    path = REPO / "docs" / "md-tax-rules.md"
    assert path.read_text(encoding="utf-8") == render_markdown(), (
        "docs/md-tax-rules.md is stale: run "
        "`.venv/bin/python -m app.pfa.md.rules.doc > docs/md-tax-rules.md`"
    )


def test_rules_document_lists_every_rule_with_reference_and_confidence() -> None:
    text = render_markdown()
    for year in (2026, 2027):
        for rule in load_rules(year).rules.values():
            assert rule.label_ro.replace("|", "\\|") in text
            assert rule.legal_ref in text
    assert "UNCONFIRMED (de verificat)" in text and "**neconfirmat** (null)" in text
    assert "1 200 000.00 lei" in text and "evidență de lucru" in text
