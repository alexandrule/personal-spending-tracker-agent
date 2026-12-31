"""Classifier: category and treatment of an expense from its text, Romanian and English."""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa.classifier import ClassifiedTreatment, apply_answer, classify, parse_share
from app.pfa.types import Entry, Profile, Treatment

PROFILE = Profile(tax_year=2026)
VAT_PAYER = Profile(tax_year=2026, vat_payer=True)


def expense(description: str, amount: str = "100", **kwargs) -> Entry:
    kwargs.setdefault("doc_type", "factura")
    kwargs.setdefault("date", date(2026, 6, 15))
    return Entry(kind="expense", amount=Decimal(amount), description=description, **kwargs)


def test_result_is_a_treatment_and_deterministic():
    first = classify(expense("benzină OMV"), PROFILE)
    assert isinstance(first, Treatment)
    assert isinstance(first, ClassifiedTreatment)
    assert first == classify(expense("benzină OMV"), PROFILE)


@pytest.mark.parametrize(
    "text",
    [
        "cumpărături Lidl",
        "Kaufland alimente",
        "groceries at the supermarket",
        "Netflix",
        "haine Zara",
        "new shoes",
        "vacanță Grecia",
        "farmacie medicamente",
    ],
)
def test_clearly_personal_spending_is_not_deductible_and_not_asked(text):
    result = classify(expense(text, doc_type="bon"), PROFILE)
    assert result.deductibility == "none"
    assert result.share == 0
    assert result.question_ro is None and result.question_en is None
    assert "art. 68 alin. (7) lit. a)" in result.source


@pytest.mark.parametrize("text", ["benzină OMV", "motorină Petrom", "fuel at the gas station"])
def test_fuel_is_half_deductible_and_asks(text):
    result = classify(expense(text), PROFILE)
    assert result.category == "combustibil"
    assert result.deductibility == "limited"
    assert result.share == Decimal("0.5")
    assert result.question_ro and result.question_en
    assert "art. 68 alin. (7) lit. k)" in result.source
    assert not result.needs_review  # confirmed by two sources


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("factură Digi internet", "telefon_internet"),
        ("abonament telefon Orange", "telefon_internet"),
        ("phone bill", "telefon_internet"),
        ("home internet broadband", "telefon_internet"),
        ("factură curent Enel", "utilitati"),
        ("electricity bill", "utilitati"),
        ("chirie apartament", "chirie"),
        ("rent", "chirie"),
        ("restaurant", "masa"),
        ("lunch", "masa"),
        ("service auto", "auto_intretinere"),
        ("car insurance", "auto_intretinere"),
    ],
)
def test_typically_mixed_expenses_return_a_question_in_both_languages(text, category):
    result = classify(expense(text), PROFILE)
    assert result.category == category
    assert result.question_ro and result.question_en
    assert result.question_ro != result.question_en


@pytest.mark.parametrize("text", ["factură Digi internet", "chirie", "restaurant", "curent Enel"])
def test_nothing_is_deducted_before_the_answer_when_the_law_gives_no_share(text):
    result = classify(expense(text), PROFILE)
    assert result.share == 0
    assert "nu se deduce nimic" in result.explanation_ro
    assert "nothing is deducted" in result.explanation_en


def test_the_three_answers_for_fuel():
    pending = classify(expense("benzină"), PROFILE)
    business = apply_answer(pending, "business")
    assert (business.deductibility, business.share, business.question_ro) == ("full", 1, None)
    mixed = apply_answer(pending, "mixed")
    assert (mixed.deductibility, mixed.share) == ("limited", Decimal("0.5"))
    assert mixed.question_ro is None
    personal = apply_answer(pending, "personal")
    assert (personal.deductibility, personal.share, personal.cap_key) == ("none", 0, None)


def test_mixed_without_a_statutory_share_asks_for_the_percentage():
    pending = classify(expense("factură Digi internet"), PROFILE)
    mixed = apply_answer(pending, "mixed")
    assert mixed.share == 0 and mixed.needs_share
    assert "procent" in mixed.question_ro and "percentage" in mixed.question_en
    shared = apply_answer(pending, "mixed", Decimal("0.3"))
    assert (shared.deductibility, shared.share, shared.question_ro) == (
        "limited",
        Decimal("0.3"),
        None,
    )
    assert "30%" in shared.explanation_ro
    business = apply_answer(pending, "business")
    assert (business.deductibility, business.share) == ("full", 1)
    with pytest.raises(ValueError):
        apply_answer(pending, "mixed", Decimal("1.5"))


def test_meal_answers_and_client_meal():
    pending = classify(expense("restaurant La Mama", doc_type="bon"), PROFILE)
    assert pending.deductibility == "none"
    business = apply_answer(pending, "business")
    assert business.category == "protocol"
    assert (business.deductibility, business.cap_key, business.share) == ("limited", "protocol", 1)
    assert apply_answer(pending, "personal").deductibility == "none"

    for text in ("cină cu clientul la restaurant", "client dinner"):
        direct = classify(expense(text), PROFILE)
        assert direct.category == "protocol"
        assert direct.cap_key == "protocol"
        assert direct.question_ro is None
        assert "art. 68 alin. (5) lit. b)" in direct.source


@pytest.mark.parametrize(
    ("amount", "expected"),
    [("4999.99", "full"), ("5000", "depreciation"), ("5000.01", "depreciation")],
)
def test_fixed_asset_threshold_edges(amount, expected):
    result = classify(expense("laptop Lenovo", amount), PROFILE)
    assert result.category == "echipamente_it"
    assert result.deductibility == expected
    if expected == "depreciation":
        assert result.needs_review  # life and start month must be checked
        assert "amortizare" in result.explanation_ro
        assert "depreciation" in result.explanation_en
        assert result.cap_key is None


def test_fixed_asset_value_is_net_of_vat_for_a_vat_payer():
    entry = expense("laptop", "6000", vat_amount=Decimal("1041.32"))
    assert classify(entry, PROFILE).deductibility == "depreciation"  # 6,000 gross
    assert classify(entry, VAT_PAYER).deductibility == "full"  # 4,958.68 net


def test_threshold_dispute_window_is_marked_for_review():
    in_window = classify(expense("laptop", "4200", date=date(2026, 2, 10)), PROFILE)
    assert in_window.deductibility == "full"
    assert in_window.needs_review
    assert "de verificat" in in_window.explanation_ro.lower()
    later = classify(expense("laptop", "4200", date=date(2026, 3, 10)), PROFILE)
    assert later.deductibility == "full" and not later.needs_review
    small = classify(expense("mouse", "150", date=date(2026, 2, 10)), PROFILE)
    assert not small.needs_review


def test_asset_in_foreign_currency_is_not_decided_silently():
    result = classify(expense("laptop", "1500", currency="EUR"), PROFILE)
    assert result.needs_review
    assert "valută" in result.explanation_ro


def test_phone_device_above_threshold_is_an_asset_and_still_asks():
    result = classify(expense("iPhone 15 Pro", "5500"), PROFILE)
    assert result.category == "telefon_aparat"
    assert result.deductibility == "depreciation"
    assert result.question_ro
    business = apply_answer(result, "business")
    assert (business.deductibility, business.share) == ("depreciation", 1)
    assert apply_answer(result, "personal").deductibility == "none"


def test_document_notes():
    bon = classify(expense("toner imprimantă", doc_type="bon"), PROFILE)
    assert "CUI" in bon.explanation_ro and "100 euro" in bon.explanation_ro
    assert "fiscal code" in bon.explanation_en
    statement = classify(expense("toner imprimantă", doc_type="extras"), PROFILE)
    assert "dovedește doar plata" in statement.explanation_ro
    missing = classify(expense("toner imprimantă", doc_type=None), PROFILE)
    assert "justificată cu un document" in missing.explanation_ro
    invoice = classify(expense("toner imprimantă", doc_type="factura"), PROFILE)
    assert "CUI" not in invoice.explanation_ro
    personal = classify(expense("Lidl", doc_type="bon"), PROFILE)
    assert "CUI" not in personal.explanation_ro  # nothing to deduct, no document advice


def test_unknown_expense_is_asked_not_guessed():
    result = classify(expense("xyzzy plugh"), PROFILE)
    assert result.category == "neclasificat"
    assert result.deductibility == "none" and result.share == 0
    assert result.confidence < Decimal("0.6")
    assert result.question_ro and result.question_en
    business = apply_answer(result, "business")
    assert business.category == "alte_cheltuieli"
    assert (business.deductibility, business.share) == ("full", 1)
    assert business.needs_review
    assert "De verificat" in business.explanation_ro


def test_fines_stay_non_deductible_whatever_the_answer():
    for text in ("amendă parcare", "speeding fine"):
        result = classify(expense(text), PROFILE)
        assert result.category == "amenzi"
        assert result.deductibility == "none"
        assert apply_answer(result, "business").deductibility == "none"


def test_unconfirmed_rules_show_de_verificat():
    for text in ("contabil", "accountant fee", "coworking", "comision bancar", "curs online"):
        result = classify(expense(text), PROFILE)
        assert result.deductibility == "full"
        assert result.needs_review
        assert result.rule_confidence == "UNCONFIRMED"
        assert "De verificat" in result.explanation_ro
        assert "de verificat" in result.explanation_en
    sponsorship = classify(expense("sponsorizare club sportiv"), PROFILE)
    assert sponsorship.deductibility == "none" and sponsorship.needs_review


def test_software_subscription_is_deductible_in_both_languages():
    for text in ("abonament GitHub", "software subscription JetBrains", "hosting Hetzner"):
        result = classify(expense(text), PROFILE)
        assert result.category == "software"
        assert (result.deductibility, result.share) == ("full", 1)
        assert not result.needs_review


def test_capped_categories():
    health = classify(expense("abonament medical Regina Maria"), PROFILE)
    assert (health.deductibility, health.cap_key) == ("limited", "sanatate")
    pension = classify(expense("pensie facultativă Pilon 3"), PROFILE)
    assert pension.cap_key == "pensie_facultativa"
    gym = classify(expense("gym membership"), PROFILE)
    assert gym.cap_key == "abonament_sportiv"


def test_words_in_the_text_can_answer_the_question():
    assert classify(expense("uber la client"), PROFILE).deductibility == "full"
    assert classify(expense("taxi to a client meeting"), PROFILE).question_ro is None
    # Going to the office is commuting: still asked.
    assert classify(expense("taxi la birou"), PROFILE).question_ro
    plain = classify(expense("taxi"), PROFILE)
    assert plain.question_ro and plain.share == 0
    private = classify(expense("uber personal"), PROFILE)
    assert private.deductibility == "none" and private.question_ro is None
    # A client trip does not prove the car is used only for the business.
    fuel = classify(expense("benzină drum la client"), PROFILE)
    assert fuel.share == Decimal("0.5") and fuel.question_ro


def test_a_personal_word_makes_any_expense_non_deductible():
    for text in ("laptop pentru copil", "abonament GitHub personal", "laptop for my kids"):
        result = classify(expense(text, "3000"), PROFILE)
        assert result.deductibility == "none" and result.share == 0
        assert result.question_ro is None
    # "home internet" is the typical mixed case: it is asked, not decided.
    for text in ("internet acasă", "home internet"):
        assert classify(expense(text), PROFILE).question_ro


def test_document_note_survives_the_answer():
    pending = classify(expense("benzină", doc_type="bon"), PROFILE)
    assert "CUI" in apply_answer(pending, "mixed").explanation_ro
    assert "CUI" not in apply_answer(pending, "personal").explanation_ro
    meal = apply_answer(classify(expense("restaurant", doc_type="bon"), PROFILE), "business")
    assert "protocol" in meal.explanation_ro.lower() and "CUI" in meal.explanation_ro
    assert "Masa proprie" not in meal.explanation_ro  # the old category's note is gone


def test_counterparty_is_used_when_the_description_says_nothing():
    result = classify(expense("plată card", counterparty="OMV Petrom"), PROFILE)
    assert result.category == "combustibil"


def test_income_is_not_an_expense():
    entry = Entry(kind="income", amount=Decimal(5000), description="factura client")
    result = classify(entry, PROFILE)
    assert result.category == "venit"
    assert result.question_ro is None
    assert "TVA" in classify(entry, VAT_PAYER).explanation_ro


def test_apply_answer_accepts_a_plain_treatment_and_rejects_unknown_answers():
    plain = Treatment(
        category="combustibil",
        label_ro="Combustibil",
        deductibility="limited",
        share=Decimal("0.5"),
        question_ro="?",
        question_en="?",
    )
    assert apply_answer(plain, "business", profile=PROFILE).share == 1
    assert apply_answer(plain, "mixt").share == Decimal("0.5")
    assert apply_answer(plain, "Personal").deductibility == "none"
    with pytest.raises(ValueError):
        apply_answer(plain, "maybe")


def test_parse_share():
    assert parse_share("30%") == Decimal("0.3")
    assert parse_share("25") == Decimal("0.25")
    assert parse_share("0,2") == Decimal("0.2")
    assert parse_share("cam 12,5 %") == Decimal("0.125")
    assert parse_share("150%") is None
    assert parse_share("nu știu") is None
