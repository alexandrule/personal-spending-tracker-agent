"""The rule data: it loads, it is validated, and the review document is in step with it."""

import copy
import json
from datetime import date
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
    """OMFP 170/2015, anexa 3: Registrul-jurnal de încasări și plăți (cod 14-1-1/b)."""
    rules = load_rules(2026)
    assert rules.journal_columns == (
        "Nr. crt.",
        "Data operațiunii de încasare/plată",
        "Documentul (fel, număr)",
        "Explicații",
        "Încasări – Numerar",
        "Încasări – Bancă",
        "Plăți – Numerar",
        "Plăți – Bancă",
    )
    journal = rules.raw["journal"]
    assert journal["column_numbers"] == ["0", "1", "2", "3", "4", "5", "6", "7"]
    assert journal["page_label"] == "Nr. pagină"
    assert journal["confidence"] == "CONFIRMED"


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


def test_rules_the_verifier_confirmed_are_not_flagged():
    rules = load_rules(2026)
    assert "CONFIRMED" in CONFIDENCE_LEVELS
    for item in (
        rules.rates["cas"],
        rules.rates["cass"],
        rules.rates["income_tax"],
        rules.thresholds["cass_floor"],
        rules.depreciation_start,
        rules.eur_info,
        rules.contributions["loss_carry_forward"],
        rules.contributions["cass_floor_difference"],
        rules.contributions["cass_loss_year"],
        rules.contributions["other_insurance"],
        rules.categories["contabilitate"],
        rules.categories["deplasare"],
        rules.categories["combustibil"],
        rules.categories["sponsorizare"],
        rules.caps["protocol"],
        rules.caps["pepp"],
        rules.caps["burse_private"],
    ):
        assert item.confirmed and not item.needs_review, item.legal_ref
    # The exact references the verifier quoted.
    assert rules.rates["cas"].legal_ref == "Cod fiscal art. 138 lit. a)"
    assert "art. 174 alin. (2)" in rules.contributions["cass_loss_year"].legal_ref
    assert "art. 150 alin. (1)" in rules.contributions["other_insurance"].legal_ref
    assert "art. 28 alin. (12) lit. a)" in rules.depreciation_start.legal_ref
    assert "pct. 7 alin. (6)" in rules.eur_info.legal_ref
    assert "art. 118 alin. (4)" in rules.contributions["loss_carry_forward"].legal_ref


def test_rules_still_unverified_keep_their_flag():
    rules = load_rules(2026)
    assert rules.eur_rate is None  # the 2026 annual average is not published: none is invented
    for asset in rules.asset_classes.values():
        assert asset.needs_review  # HG 2139/2004 was not read
    assert rules.documents["payment_proof_only"].needs_review
    assert rules.categories["imbracaminte"].needs_review  # work-clothing exception
    assert rules.categories["alte_cheltuieli"].needs_review  # nature not recognised
    assert rules.raw["fixed_assets"]["entry_value_non_vat_payer"]["confidence"] == "UNCONFIRMED"
    assert rules.raw["rounding"]["confidence"] == "UNCONFIRMED"
    flagged = [c.key for c in rules.categories.values() if c.needs_review]
    # Per diem: the owner's rests on what art. 68 (4) g)-h) lists; the employee limit is
    # not computed here. Both stay flagged.
    assert sorted(flagged) == ["alte_cheltuieli", "diurna", "diurna_angajat", "imbracaminte"]


def test_caps_changed_by_the_verified_text():
    """Cod fiscal art. 68 alin. (5): lit. a) private scholarships 5%; lit. g¹), g²), s)
    400 euro each for payments from 1 March 2026 (OUG 8/2026 art. 10 alin. (10));
    art. 68 alin. (7) lit. k³): sponsorship and mecenat are not deductible."""
    rules = load_rules(2026)
    assert rules.caps["burse_private"].rate == Decimal("0.05")
    assert "art. 68 alin. (5) lit. a)" in rules.caps["burse_private"].legal_ref
    for key in ("pepp", "pensie_ocupationala", "etf"):
        cap = rules.caps[key]
        assert cap.amount_eur == Decimal(400)
        assert cap.valid_from == date(2026, 3, 1)
    assert rules.caps["sanatate"].valid_from is None
    assert "k³" in rules.caps["sponsorizare"].legal_ref
    assert "burs" in rules.caps["protocol"].note_ro.lower()  # base excludes scholarships


def test_fx_day_and_retention_are_in_the_data():
    """OMFP 170/2015 cap. II pct. 18 (rate of the last banking day before the operation);
    cap. IV pct. 1¹ via OMF 1447/2023 (5 years from 1 July of the following year)."""
    rules = load_rules(2026)
    assert rules.fx_rate_day == "previous_banking_day"
    assert "OMFP 170/2015" in rules.fx_info.legal_ref
    assert rules.retention_years == 5
    assert rules.retention_until() == date(2032, 7, 1)


def test_annual_eur_rate_can_be_configured(monkeypatch, raw):
    rules = load_rules(2026)
    monkeypatch.delenv("PFA_EUR_AVERAGE_RATE_2026", raising=False)
    assert rules.annual_eur_rate() is None
    monkeypatch.setenv("PFA_EUR_AVERAGE_RATE_2026", "5.0912")
    assert rules.annual_eur_rate() == Decimal("5.0912")
    for bad in ("0", "-1", "abc", ""):
        monkeypatch.setenv("PFA_EUR_AVERAGE_RATE_2026", bad)
        assert rules.annual_eur_rate() is None
    # A value in the rules file wins over the environment.
    raw["euro"]["annual_average_rate"] = "5.05"
    monkeypatch.setenv("PFA_EUR_AVERAGE_RATE_2026", "4")
    assert parse_rules(raw).annual_eur_rate() == Decimal("5.05")


def test_utilities_in_the_owners_name_stay_deductible():
    """Norme metodologice, Titlul IV, pct. 7 alin. (5): utilities of a rented or lent space
    are deductible even with the bill in the owner's name."""
    rules = load_rules(2026)
    assert "proprietarului" in rules.categories["utilitati"].note_ro
    assert "deductibile și când factura este pe numele proprietarului" in (
        rules.categories["utilitati"].note_ro
    )
    assert rules.categories["utilitati"].confirmed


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
    assert "CONFIRMAT (verificat pe textul oficial)" in text
    assert "NECONFIRMAT – de verificat" in text
    assert "48.600,00" in text and "291.600,00" in text
    assert "OMFP 170/2015 cap. II pct. 18" in text  # the exchange-rate day
    assert "01.03.2026" in text  # caps that start on 1 March 2026
    review = text.split("## 9.")[1]
    for label in ("Durată de amortizare", "Rotunjirea sumelor", "Cursul mediu anual al euro"):
        assert label in review
    assert "Servicii de contabilitate" not in review  # confirmed: not in the review list
