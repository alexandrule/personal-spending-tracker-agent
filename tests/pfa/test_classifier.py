"""Classifier: category and treatment of an expense from its text, Romanian and English."""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.pfa.classifier import (
    CATEGORY_PREFIX,
    DROP,
    LIFE_PREFIX,
    PAID_FROM_BUSINESS,
    ClassifiedTreatment,
    apply_answer,
    classify,
    parse_share,
    share_in_text,
    stated_life_years,
    stated_put_into_use,
)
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
def test_clearly_personal_spending_is_not_filed_silently(text):
    """Personal spending is not an operation of the business (Cod fiscal art. 68 alin. (7)
    lit. a)): nothing is deducted and the user is offered "for the activity" / "do not file"."""
    result = classify(expense(text, doc_type="bon"), PROFILE)
    assert result.deductibility == "none"
    assert result.share == 0
    assert result.personal_use
    assert "personală" in result.question_ro and "personal" in result.question_en
    # Three answers: for the activity / personal but paid from the PFA's money (filed in
    # the journal, OMFP 170/2015 cap. V) / personal and paid privately (not filed).
    assert [choice[0] for choice in result.choices] == ["business", PAID_FROM_BUSINESS, DROP]
    assert [choice[1] for choice in result.choices] == [
        "E pentru activitate",
        "Personală, plătită din banii PFA",
        "Personală, plătită din bani personali",
    ]
    assert "art. 68 alin. (7) lit. a)" in result.source
    assert "CUI" not in result.explanation_ro  # nothing to deduct, no document advice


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


def test_threshold_of_5000_lei_applies_to_the_whole_of_2026_without_a_flag():
    """Cod fiscal art. 28 alin. (2) lit. b) as amended, in force from 1 January 2026 (the
    verifier confirmed it: no "disputed window" in January and February)."""
    for day in (date(2026, 1, 5), date(2026, 2, 10), date(2026, 3, 10)):
        result = classify(expense("laptop", "4200", date=day), PROFILE)
        assert result.deductibility == "full" and not result.needs_review
        assert "art. 28 alin. (2) lit. b)" in result.source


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
    # "For the activity" never deducts an unrecognised item in full by itself: the user
    # names the category (its own rule then applies) or files it with the deduction held.
    business = apply_answer(result, "business")
    assert business.category == "alte_cheltuieli"
    assert (business.deductibility, business.share) == ("none", 0)
    assert business.question_ro and business.question_en
    offered = [choice[0] for choice in business.choices]
    assert offered[-2:] == ["other", "not_expense"]
    assert f"{CATEGORY_PREFIX}servicii_terti" in offered
    chosen = apply_answer(business, f"{CATEGORY_PREFIX}servicii_terti")
    assert chosen.category == "servicii_terti"
    assert (chosen.deductibility, chosen.share) == ("full", 1) and chosen.question_ro is None
    held = apply_answer(business, "other")
    assert held.category == "alte_cheltuieli" and held.held_back
    assert (held.deductibility, held.share) == ("none", 0)
    assert held.needs_review  # the nature was not recognised: listed for checking
    assert "De verificat" in held.explanation_ro and "Deducere reținută" in held.explanation_ro
    assert "art. 68 alin. (4)" in held.source
    personal = apply_answer(result, "personal")
    assert personal.deductibility == "none" and personal.personal_use
    # Whose money paid for it decides whether it is filed at all: one more tap.
    assert [choice[0] for choice in personal.choices] == [PAID_FROM_BUSINESS, DROP]


def test_fines_stay_non_deductible_whatever_the_answer():
    for text in ("amendă parcare", "speeding fine"):
        result = classify(expense(text), PROFILE)
        assert result.category == "amenzi"
        assert result.deductibility == "none"
        assert apply_answer(result, "business").deductibility == "none"


def test_confirmed_categories_carry_no_flag_and_no_internal_tag():
    """Ordinary expenses of the activity: Cod fiscal art. 68 alin. (4) and the list in
    Norme metodologice, Titlul IV, pct. 7 alin. (5), confirmed on the official text."""
    for text in ("contabil", "accountant fee", "coworking", "comision bancar"):
        result = classify(expense(text), PROFILE)
        assert result.deductibility == "full"
        assert not result.needs_review
        assert result.rule_confidence == "CONFIRMED"
        assert "art. 68 alin. (4)" in result.source and "pct. 7 alin. (5)" in result.source
        assert "De verificat" not in result.explanation_ro
        for text_shown in (result.source, result.explanation_ro, result.explanation_en):
            assert not re.search(r"\[(C1|C2|UNCONFIRMED|CONFIRMED)\]", text_shown)


def test_rules_that_are_not_confirmed_say_de_verificat():
    # The catalogue life of the asset class was not checked on the official text.
    asset = classify(expense("laptop Dell", "6500"), PROFILE)
    assert asset.deductibility == "depreciation" and asset.needs_review
    assert "De verificat" in asset.explanation_ro and "de verificat" in asset.explanation_en
    # Work clothes: the exception was not verified, so the flag stays.
    clothes = classify(expense("haine"), PROFILE)
    assert clothes.rule_confidence == "C1" and clothes.needs_review


def test_sponsorship_is_not_deductible_and_private_scholarships_are_capped():
    """Cod fiscal art. 68 alin. (7) lit. k³): sponsorship and mecenat are not deductible;
    art. 68 alin. (5) lit. a): private scholarships are deductible within 5% of the base."""
    for text in ("sponsorizare club sportiv", "mecenat", "sponsorship of a local team"):
        result = classify(expense(text), PROFILE)
        assert result.category == "sponsorizare"
        assert result.deductibility == "none" and not result.needs_review
        assert "art. 68 alin. (7) lit. k³)" in result.source
    for text in ("bursă privată student", "private scholarship"):
        result = classify(expense(text), PROFILE)
        assert (result.deductibility, result.cap_key) == ("limited", "burse_private")
        assert "art. 68 alin. (5) lit. a)" in result.source


def test_training_is_asked_when_the_text_does_not_say_it_is_for_the_activity():
    """Norme pct. 7 alin. (5) lit. q): training is deductible when it is related to the
    activity; a course that is a hobby is personal."""
    plain = classify(expense("curs online"), PROFILE)
    assert plain.category == "formare" and plain.share == 0 and plain.question_ro
    assert apply_answer(plain, "business").deductibility == "full"
    assert apply_answer(plain, "business").share == 1
    stated = classify(expense("conferință pentru activitate"), PROFILE)
    assert (stated.deductibility, stated.share, stated.question_ro) == ("full", 1, None)
    hobby = classify(expense("curs de gătit hobby"), PROFILE)
    assert hobby.deductibility == "none" and hobby.personal_use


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
    assert private.deductibility == "none" and private.personal_use
    assert [choice[0] for choice in private.choices] == ["business", PAID_FROM_BUSINESS, DROP]
    # A client trip does not prove the car is used only for the business.
    fuel = classify(expense("benzină drum la client"), PROFILE)
    assert fuel.share == Decimal("0.5") and fuel.question_ro


def test_a_personal_word_makes_any_expense_non_deductible():
    for text in ("laptop pentru copil", "abonament GitHub personal", "laptop for my kids"):
        result = classify(expense(text, "3000"), PROFILE)
        assert result.deductibility == "none" and result.share == 0
        assert result.personal_use and DROP in [choice[0] for choice in result.choices]
        # "E pentru activitate" brings back the category's own rule.
        business = apply_answer(result, "business", profile=PROFILE)
        assert (business.deductibility, business.share) == ("full", 1)
    # "home internet" is the typical mixed case: it is asked, not decided.
    for text in ("internet acasă", "home internet"):
        assert classify(expense(text), PROFILE).question_ro


@pytest.mark.parametrize(
    ("text", "share"),
    [
        ("motorină mașină, folosită și personal", "0.5"),
        ("benzină 50% personal", "0.5"),
        ("fuel, also personal use", "0.5"),
        ("reparație mașina folosită și personal", "0.5"),
    ],
)
def test_mixed_use_of_a_vehicle_is_half_not_personal(text, share):
    """Cod fiscal art. 68 alin. (7) lit. k): 50% for a vehicle not used exclusively for the
    activity. The word "personal" in a mixed-use sentence does not make it all personal."""
    result = classify(expense(text), PROFILE)
    assert (result.deductibility, result.share) == ("limited", Decimal(share))
    assert not result.personal_use and result.question_ro is None
    assert "art. 68 alin. (7) lit. k)" in result.source


@pytest.mark.parametrize(
    ("text", "share"),
    [
        ("factura telefonului 30% pentru activitate", "0.3"),
        ("phone bill 40% business", "0.4"),
        ("chirie apartament, jumătate pentru birou", "0.5"),
        ("curent 1/4 din suprafață pentru activitate", "0.25"),
    ],
)
def test_the_share_stated_in_the_message_is_used_without_a_question(text, share):
    """Cod fiscal art. 68 alin. (5) lit. i): the part used for the activity is deducted."""
    result = classify(expense(text), PROFILE)
    assert result.deductibility == "limited" and result.share == Decimal(share)
    assert result.question_ro is None and not result.needs_share


def test_mixed_use_without_a_stated_share_asks_for_it():
    for text in ("internet folosit și personal", "phone bill, work and personal"):
        result = classify(expense(text), PROFILE)
        assert result.needs_share and result.share == 0 and result.question_ro
        assert apply_answer(result, "mixed", Decimal("0.4")).share == Decimal("0.4")


def test_share_in_text():
    assert share_in_text("telefon 30% pentru activitate") == Decimal("0.3")
    assert share_in_text("internet 70% personal") == Decimal("0.3")
    assert share_in_text("chirie 1/3 pentru birou") == Decimal("0.3333")
    assert share_in_text("laptop cu TVA 21%") is None
    assert share_in_text("consumabile") is None


@pytest.mark.parametrize(
    "text",
    ["cadouri pentru clienți", "flori pentru clientă", "gift for a client", "masă cu clientul"],
)
def test_gifts_and_meals_for_clients_are_protocol_within_its_cap(text):
    """Cod fiscal art. 68 alin. (5) lit. b): protocol within 2% of the base in alin. (6)."""
    result = classify(expense(text), PROFILE)
    assert (result.category, result.deductibility, result.cap_key) == (
        "protocol",
        "limited",
        "protocol",
    )
    assert result.question_ro is None
    assert "art. 68 alin. (5) lit. b)" in result.source
    # A gift with no business word is personal spending, asked before filing.
    assert classify(expense("cadou soție"), PROFILE).personal_use


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("laptopul", "echipamente_it"),
        ("factura telefonului", "telefon_internet"),
        ("benzina", "combustibil"),
        ("consumabilele", "consumabile"),
        ("chiria", "chirie"),
        ("laptops", "echipamente_it"),
    ],
)
def test_articulated_and_plural_forms_find_the_category(text, category):
    assert classify(expense(text), PROFILE).category == category


@pytest.mark.parametrize(
    "text", ["toner imprimantă", "cartuș imprimantă", "hârtie imprimantă", "printer toner"]
)
def test_printer_consumables_are_consumables_not_equipment(text):
    result = classify(expense(text, "180"), PROFILE)
    assert result.category == "consumabile"
    assert (result.deductibility, result.share) == ("full", 1)
    # The printer itself stays equipment.
    assert classify(expense("imprimantă laser", "900"), PROFILE).category == "echipamente_it"


def test_a_short_keyword_does_not_beat_a_longer_deductible_match():
    result = classify(expense("mouse pad și toner"), PROFILE)
    assert result.category == "consumabile" and result.deductibility == "full"
    assert classify(expense("asigurare PAD locuință"), PROFILE).deductibility == "none"


@pytest.mark.parametrize(
    "text",
    [
        "consumabile birou, n-am factură",
        "servicii web fără factură",
        "hârtie fără bon",
        "office supplies, no receipt",
        "hosting without an invoice",
    ],
)
def test_an_expense_without_a_document_is_not_deducted(text):
    """Cod fiscal art. 68 alin. (4) lit. a) and c): deductible expenses are those proven
    with documents; the negation in the message is honoured."""
    result = classify(expense(text, doc_type=None), PROFILE)
    assert result.deductibility == "none" and result.share == 0
    assert result.no_document and result.needs_review
    assert result.question_ro is None
    assert "document" in result.explanation_ro


def test_no_document_survives_the_for_the_activity_answer():
    asked = classify(expense("ceva ciudat fără factură", doc_type=None), PROFILE)
    assert asked.question_ro
    answered = apply_answer(asked, "business", profile=PROFILE)
    assert answered.deductibility == "none" and answered.no_document


@pytest.mark.parametrize(
    ("text", "category", "ref"),
    [
        ("impozitul pe venit plătit", "impozit_contributii", "art. 68 alin. (7) lit. c)"),
        ("income tax paid", "impozit_contributii", "art. 68 alin. (7) lit. c)"),
        ("rata la credit", "in_afara_cheltuielilor", "art. 68 alin. (7) lit. g)"),
        ("rata creditului", "in_afara_cheltuielilor", "art. 68 alin. (7) lit. g)"),
        ("loan instalment", "in_afara_cheltuielilor", "art. 68 alin. (7) lit. g)"),
    ],
)
def test_barred_expenses_stay_barred_whatever_the_answer(text, category, ref):
    result = classify(expense(text), PROFILE)
    assert result.category == category and result.deductibility == "none"
    assert ref in result.source
    assert apply_answer(result, "business", profile=PROFILE).deductibility == "none"


def test_voluntary_health_insurance_goes_to_its_cap_not_to_other_expenses():
    """Cod fiscal art. 68 alin. (5) lit. h): within 400 euro a year."""
    for text in ("asigurare voluntară de sănătate", "asigurarea de sănătate privată"):
        result = classify(expense(text), PROFILE)
        assert (result.deductibility, result.cap_key) == ("limited", "sanatate")
        assert "art. 68 alin. (5) lit. h)" in result.source


def test_unrecognised_item_over_the_threshold_is_not_expensed_in_full_silently():
    """Cod fiscal art. 28 alin. (2): a durable good of at least 5.000 lei is a fixed asset
    (art. 68 alin. (7) lit. h)); "for the activity" asks whether it is a good or a service."""
    asked = classify(expense("strung industrial", "8000"), PROFILE)
    assert asked.category == "neclasificat"
    business = apply_answer(asked, "business", profile=PROFILE)
    assert business.deductibility == "none" and business.question_ro
    assert [choice[0] for choice in business.choices] == ["asset", "service"]
    asset = apply_answer(business, "asset", profile=PROFILE)
    assert asset.deductibility == "depreciation" and asset.needs_review
    assert asset.useful_life_years is None  # unknown class: no life is assumed
    # A service that was not recognised: its category is asked, nothing is deducted yet.
    service = apply_answer(business, "service", profile=PROFILE)
    assert (service.deductibility, service.share) == ("none", 0) and service.needs_review
    assert "other" in [choice[0] for choice in service.choices]
    # Below the threshold the category is asked straight away.
    small = apply_answer(classify(expense("strung mic", "800"), PROFILE), "business")
    assert small.deductibility == "none" and small.question_ro
    assert "other" in [choice[0] for choice in small.choices]


def test_fixed_asset_life_and_commissioning_date_come_from_the_message():
    """Cod fiscal art. 28 alin. (12) lit. a): depreciation starts the month after the
    commissioning date; the life is the one the user chose within the catalogue range."""
    stated = classify(
        expense("laptop Dell, amortizare 4 ani, pus în funcțiune 15.03.2026", "6500"), PROFILE
    )
    assert stated.deductibility == "depreciation"
    assert stated.useful_life_years == 4
    assert stated.put_into_use == date(2026, 3, 15)
    assert stated.question_ro is None
    english = classify(
        expense("laptop, useful life 3 years, put into use 2 March 2026", "6500"), PROFILE
    )
    assert (english.useful_life_years, english.put_into_use) == (3, date(2026, 3, 2))
    assert stated_life_years("garanție 2 ani") is None
    assert stated_put_into_use("cumpărat ieri", 2026) is None


def test_fixed_asset_life_is_asked_when_the_message_does_not_state_it():
    asked = classify(expense("laptop Dell", "6500"), PROFILE)
    assert asked.deductibility == "depreciation" and asked.question_ro
    lives = [choice[0] for choice in asked.choices]
    assert lives and all(value.startswith(LIFE_PREFIX) for value in lives)
    chosen = apply_answer(asked, lives[-1], profile=PROFILE)
    assert chosen.useful_life_years == int(lives[-1].removeprefix(LIFE_PREFIX))
    assert chosen.question_ro is None and chosen.deductibility == "depreciation"
    # A stated life outside the catalogue range is kept as stated and stays flagged (the
    # register lists it under "de verificat").
    odd = classify(expense("laptop Dell, amortizare 15 ani", "6500"), PROFILE)
    assert odd.useful_life_years == 15 and odd.needs_review


def test_pepp_before_1_march_2026_is_not_deductible():
    """Cod fiscal art. 68 alin. (5) lit. g²), in force for payments from 1 March 2026
    (OUG 8/2026 art. 10 alin. (10))."""
    early = classify(expense("contribuție PEPP", date=date(2026, 2, 20)), PROFILE)
    assert early.category == "pepp" and early.deductibility == "none"
    late = classify(expense("contribuție PEPP", date=date(2026, 3, 1)), PROFILE)
    assert (late.deductibility, late.cap_key) == ("limited", "pepp")
    assert "g²" in late.source


def test_utility_bill_in_the_owners_name_stays_deductible():
    """Norme metodologice, Titlul IV, pct. 7 alin. (5), final sentence: utilities of a
    rented or lent space are deductible even when the bill is in the owner's name."""
    result = classify(expense("factură curent pe numele proprietarului"), PROFILE)
    assert result.category == "utilitati"
    note = result.explanation_ro + " " + apply_answer(result, "business").explanation_ro
    assert "proprietarului" in note
    assert apply_answer(result, "business").deductibility != "none"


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


# ------------------------------------------------- round 2 of the scoring findings

VAT_PAYER_2026 = Profile(tax_year=2026, vat_payer=True)


@pytest.mark.parametrize(
    "text",
    [
        "cotizație obligatorie CECCAR",
        "cotizație CECCAR",
        "cotizație anuală barou",
        "taxă de membru Camera Consultanților Fiscali",
        "cotizație obligatorie prin lege la organismul profesional",
        "membership dues, mandatory by law",
    ],
)
def test_mandatory_professional_contribution_has_its_own_limit(text):
    """Cod fiscal art. 68 alin. (5) lit. q): mandatory contributions owed by law to the
    professional body, within 5% of gross income; not lit. p) (4,000 euro, associations).
    The body's name or "obligatorie" wins over the longer general word "cotizație"."""
    result = classify(expense(text), PROFILE)
    assert (result.category, result.cap_key) == (
        "contributie_profesionala",
        "contributie_profesionala",
    )
    assert result.question_ro is None
    assert "art. 68 alin. (5) lit. q)" in result.source


def test_voluntary_association_dues_keep_the_4000_euro_cap():
    """Cod fiscal art. 68 alin. (5) lit. p)."""
    for text in ("cotizație asociația programatorilor", "membership fee, voluntary association"):
        result = classify(expense(text), PROFILE)
        assert result.cap_key == "cotizatii_profesionale" and result.question_ro is None
        assert "art. 68 alin. (5) lit. p)" in result.source


def test_dues_that_say_neither_are_asked_not_guessed():
    asked = classify(expense("cotizație anuală"), PROFILE)
    assert asked.question_ro and "5%" in asked.question_ro and "4.000 euro" in asked.question_ro
    assert [choice[0] for choice in asked.choices] == [
        f"{CATEGORY_PREFIX}contributie_profesionala",
        f"{CATEGORY_PREFIX}cotizatii_profesionale",
    ]
    mandatory = apply_answer(asked, asked.choices[0][0], profile=PROFILE)
    assert mandatory.cap_key == "contributie_profesionala" and mandatory.question_ro is None
    assert mandatory.share == 1
    voluntary = apply_answer(asked, asked.choices[1][0], profile=PROFILE)
    assert voluntary.cap_key == "cotizatii_profesionale" and voluntary.share == 1
    with pytest.raises(ValueError):
        apply_answer(asked, f"{CATEGORY_PREFIX}software", profile=PROFILE)  # never offered


@pytest.mark.parametrize(
    "text",
    [
        "asigurare auto RCA pentru mașina folosită și, uneori, personal",
        "service auto, mașina e folosită pentru clienți și în weekend pentru familie",
        "car insurance, the car is used for work and sometimes for the family",
    ],
)
def test_personal_use_a_few_words_after_and_is_mixed_use(text):
    """Cod fiscal art. 68 alin. (7) lit. k): 50% when the vehicle is not used exclusively
    for the activity."""
    result = classify(expense(text), PROFILE)
    assert (result.deductibility, result.share) == ("limited", Decimal("0.5"))
    assert not result.personal_use and result.question_ro is None


def test_for_the_activity_after_looks_personal_keeps_the_category_rules():
    """ "E pentru activitate" is not 100% by default: a vehicle cost still gets the
    exclusive-or-mixed question (art. 68 alin. (7) lit. k)), a phone bill the share."""
    asked = classify(expense("rca mașină personală"), PROFILE)
    assert asked.personal_use
    business = apply_answer(asked, "business", profile=PROFILE)
    assert business.question_ro and not business.choices and not business.personal_use
    assert (business.deductibility, business.share) == ("limited", Decimal("0.5"))
    assert apply_answer(business, "mixed", profile=PROFILE).share == Decimal("0.5")
    assert apply_answer(business, "business", profile=PROFILE).share == 1
    phone = apply_answer(classify(expense("internet personal"), PROFILE), "business")
    assert phone.question_ro and phone.share == 0
    assert apply_answer(phone, "mixed", Decimal("0.3"), profile=PROFILE).share == Decimal("0.3")
    # A capped category goes back to its cap, never to 100%.
    gym = classify(expense("abonament înot pentru copil"), PROFILE)
    assert apply_answer(gym, "business", profile=PROFILE).cap_key == "abonament_sportiv"


@pytest.mark.parametrize(
    "text",
    [
        "am scos bani pentru mine",
        "retragere personală",
        "retragere numerar pentru familie",
        "transfer în contul personal",
        "personal withdrawal for myself",
        "owner withdrawal",
    ],
)
def test_owner_withdrawal_is_filed_as_non_deductible_without_asking(text):
    """OMFP 170/2015 cap. V: the journal holds every payment of the activity, also those
    that are not expenses; Cod fiscal art. 68 alin. (7) lit. a): never deductible."""
    result = classify(expense(text, "500", doc_type=None), PROFILE)
    assert result.category == "in_afara_cheltuielilor"
    assert result.deductibility == "none" and result.share == 0
    assert result.question_ro is None and not result.personal_use and not result.choices
    assert "OMFP 170/2015" in result.source
    assert apply_answer(result, "business", profile=PROFILE).deductibility == "none"


def test_personal_spending_paid_from_the_pfa_money_is_filed_as_non_deductible():
    """OMFP 170/2015 cap. V (journal); OMFP 3254/2017 art. 5 alin. (4) (not in the fiscal
    register); Cod fiscal art. 68 alin. (7) lit. a)."""
    asked = classify(expense("cumpărături Lidl", doc_type="bon"), PROFILE)
    filed = apply_answer(asked, PAID_FROM_BUSINESS, profile=PROFILE)
    assert (filed.deductibility, filed.share, filed.cap_key) == ("none", 0, None)
    assert filed.paid_from_business and not filed.personal_use and filed.question_ro is None
    assert "art. 68 alin. (7) lit. a)" in filed.source and "OMFP 170/2015" in filed.source
    assert "Registrul-jurnal" in filed.reply_notes_ro[0]
    assert "journal" in filed.reply_notes_en[0]
    # The same choice after "Personal" on a category question.
    fuel = apply_answer(classify(expense("benzină"), PROFILE), "personal", profile=PROFILE)
    assert fuel.personal_use and "PFA" in fuel.question_ro
    assert apply_answer(fuel, PAID_FROM_BUSINESS, profile=PROFILE).paid_from_business


@pytest.mark.parametrize(
    "text",
    [
        "abonament sală",
        "abonament la sală de sport",
        "abonament fitness personal",
        "abonament înot pentru mine",
        "abonament bazin",
        "yoga",
        "gym",
        "sports club membership for myself",
    ],
)
def test_sports_membership_wording_reaches_its_cap_even_when_called_personal(text):
    """Cod fiscal art. 68 alin. (5) lit. r): the taxpayer's sports membership, within 100
    euro a year; it is deductible although it is a personal expense."""
    result = classify(expense(text), PROFILE)
    assert (result.category, result.deductibility, result.cap_key) == (
        "abonament_sportiv",
        "limited",
        "abonament_sportiv",
    )
    assert result.question_ro is None and not result.personal_use
    assert "art. 68 alin. (5) lit. r)" in result.source


def test_capped_personal_deductions_are_for_the_taxpayer_only():
    """Cod fiscal art. 68 alin. (5) lit. h): "plătite în scopul personal al contribuabilului":
    a family member's subscription is asked, the taxpayer's own goes to the cap."""
    for text, cap in (
        ("abonament medical personal", "sanatate"),
        ("pensie facultativă pentru mine", "pensie_facultativa"),
    ):
        own = classify(expense(text), PROFILE)
        assert own.cap_key == cap and own.question_ro is None
    family = classify(expense("abonament medical pentru soție"), PROFILE)
    assert family.personal_use and "titular" in family.question_ro
    assert [choice[0] for choice in family.choices] == ["business", PAID_FROM_BUSINESS, DROP]
    assert family.choices[0][1] == "Este al meu (titular)"


def test_vat_payer_amount_with_vat_is_taken_net_at_the_standard_rate():
    """OMFP 3254/2017 art. 5 alin. (6): deducted VAT is not an expense; Cod fiscal art. 291
    alin. (1): standard rate 21%. Computed, so marked to be checked."""
    for text in (
        "hosting 121 lei cu TVA",
        "hosting 121 lei TVA inclus",
        "hosting 121 lei with VAT",
    ):
        result = classify(expense(text, "121", raw=text), VAT_PAYER_2026)
        assert result.vat_amount == Decimal("21.00") and result.vat_computed
        assert result.vat_rate == Decimal("0.21")
        assert result.entry_value == Decimal("100.00")
        assert result.deductibility == "full" and result.needs_review
        assert "21,00 lei" in result.reply_notes_ro[0] and "100,00 lei" in result.reply_notes_ro[0]
        assert "21.00 lei" in result.reply_notes_en[0]
    # The reduced rate stated in the message (art. 291 alin. (2)): 111 = 100 + 11%.
    reduced = "carte de specialitate 111 lei TVA inclus 11%"
    result = classify(expense(reduced, "111", raw=reduced), VAT_PAYER_2026)
    assert (result.vat_amount, result.vat_rate) == (Decimal("11.00"), Decimal("0.11"))
    # Someone who is not registered for VAT deducts the gross amount: nothing is taken out.
    plain = classify(expense("hosting 121 lei cu TVA", "121"), PROFILE)
    assert plain.vat_amount is None and not plain.needs_review


def test_vat_payer_fixed_asset_threshold_uses_the_net_amount():
    text = "laptop 6000 lei cu TVA"
    result = classify(expense(text, "6000", raw=text), VAT_PAYER_2026)
    assert result.entry_value == Decimal("4958.68")  # 6,000 / 1.21
    assert result.deductibility == "full"  # below 5,000 lei net: not a fixed asset


def test_vat_payer_without_a_word_about_vat_is_flagged_not_guessed():
    for text in ("hosting 121 lei", "hosting 100 lei + TVA"):
        result = classify(expense(text, "121", raw=text), VAT_PAYER_2026)
        assert result.vat_amount is None and result.vat_unknown and result.needs_review
        assert "plătitor de TVA" in result.reply_notes_ro[0]
        assert "registered for VAT" in result.reply_notes_en[0]
    # The VAT amount given by the user, or a supplier without VAT: nothing to flag.
    stated = classify(expense("hosting", "121", vat_amount=Decimal(21)), VAT_PAYER_2026)
    assert not stated.vat_unknown and not stated.needs_review
    no_vat = "hosting 121 lei furnizor neplătitor de TVA"
    assert not classify(expense(no_vat, "121", raw=no_vat), VAT_PAYER_2026).vat_unknown


def test_surface_fraction_is_read_as_the_share():
    assert share_in_text("chirie, 12 mp din 60 mp pentru birou") == Decimal("0.2000")
    assert share_in_text("rent, 15 sqm out of 75 used as office") == Decimal("0.2000")
    result = classify(expense("chirie apartament 12 mp din 60 mp folosiți pentru birou"), PROFILE)
    assert result.share == Decimal("0.2000") and result.question_ro is None


def test_asset_explanation_shows_the_life_the_user_stated():
    result = classify(expense("laptop Dell amortizare 4 ani", "6500"), PROFILE)
    assert "Amortizare liniară pe 4 ani" in result.explanation_ro
    assert "durata aleasă de tine" in result.explanation_ro
