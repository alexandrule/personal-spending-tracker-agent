"""The unrecognised-expense fallback and the rules that came with it (Romania).

"For the activity" on an item the rules did not recognise never becomes a full deduction
by itself: the user names the category, whose own rule applies, or files it as "something
else" with the deduction held back, flagged and listed in the year summary.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa.classifier import CATEGORY_PREFIX, NOT_EXPENSE, OTHER, apply_answer, classify
from app.pfa.reader import read_message
from app.pfa.register import build_fiscal_register, estimate_taxes
from app.pfa.summary import year_summary_text
from app.pfa.types import Entry, Profile, Record

PROFILE = Profile(tax_year=2026)
TODAY = date(2026, 12, 30)


def expense(description: str, amount: str = "100", **kwargs) -> Entry:
    kwargs.setdefault("doc_type", "factura")
    kwargs.setdefault("date", date(2026, 6, 15))
    return Entry(kind="expense", amount=Decimal(amount), description=description, **kwargs)


def treat(text: str):
    """Read a message with the real reader and classify what it found."""
    result = read_message(text, TODAY, "RON")
    assert result.entries, text
    return [classify(entry, PROFILE) for entry in result.entries]


@pytest.mark.parametrize("text", ["flanșă zincată", "widget galvanised", "qwerty frobnicator"])
def test_for_the_activity_on_an_unrecognised_item_asks_the_category(text):
    asked = classify(expense(text, "340"), PROFILE)
    assert asked.category == "neclasificat" and asked.deductibility == "none"
    business = apply_answer(asked, "business", profile=PROFILE)
    assert (business.deductibility, business.share) == ("none", 0)
    answers = [choice[0] for choice in business.choices]
    assert answers[-2:] == [OTHER, NOT_EXPENSE]
    assert 3 <= len(answers) - 2 <= 6  # a short list of common categories
    assert all(answer.startswith(CATEGORY_PREFIX) for answer in answers[:-2])
    assert business.question_ro and business.question_en


def test_the_chosen_category_applies_its_own_rule():
    business = apply_answer(classify(expense("flanșă zincată", "340"), PROFILE), "business")
    supplies = apply_answer(business, f"{CATEGORY_PREFIX}consumabile", profile=PROFILE)
    assert supplies.category == "consumabile"
    assert (supplies.deductibility, supplies.share) == ("full", 1)
    assert supplies.question_ro is None and not supplies.held_back
    # A category that asks about business use asks its own question; nothing deducted yet.
    trip = apply_answer(business, f"{CATEGORY_PREFIX}deplasare", profile=PROFILE)
    assert trip.category == "deplasare" and trip.question_ro
    assert trip.share == 0
    with pytest.raises(ValueError):
        apply_answer(business, f"{CATEGORY_PREFIX}pensie_facultativa", profile=PROFILE)


def test_something_else_is_filed_with_the_deduction_held_back_and_flagged():
    business = apply_answer(classify(expense("flanșă zincată", "340"), PROFILE), "business")
    held = apply_answer(business, OTHER, profile=PROFILE)
    assert held.category == "alte_cheltuieli"
    assert (held.deductibility, held.share) == ("none", 0)
    assert held.held_back and held.needs_review and held.question_ro is None
    assert any("Deducere reținută" in note for note in held.reply_notes_ro)
    assert any("held back" in note for note in held.reply_notes_en)


def test_a_personal_word_said_to_be_for_the_activity_also_asks_the_category():
    looks_personal = classify(expense("geacă de ploaie", "400"), PROFILE)
    assert looks_personal.personal_use
    business = apply_answer(looks_personal, "business", profile=PROFILE)
    assert business.deductibility == "none"
    assert OTHER in [choice[0] for choice in business.choices]


def record(n: int, description: str, amount: str, **kwargs) -> Record:
    values = {
        "id": str(n),
        "kind": "expense",
        "date": date(2026, 5, n),
        "amount": Decimal(amount),
        "payment": "bank",
        "doc_type": "factura",
        "doc_number": str(n),
        "description": description,
        "category": "consumabile",
        "deductibility": "full",
        "share": Decimal(1),
    }
    values.update(kwargs)
    return Record(**values)


def test_held_back_expenses_are_listed_with_their_amounts_in_the_summary():
    held = {"category": "alte_cheltuieli", "deductibility": "none", "share": Decimal(0)}
    records = [
        record(1, "Site client", "5000", kind="income", category="", doc_number="F1"),
        record(2, "hârtie", "100"),
        record(3, "flanșă zincată", "340", **held),
        record(4, "piesă strung", "210.50", **held),
    ]
    register = build_fiscal_register(records, PROFILE)
    assert register.total_deductible == Decimal(100)
    assert [(item.record_id, item.amount) for item in register.held_back] == [
        ("3", Decimal(340)),
        ("4", Decimal("210.50")),
    ]
    assert any(flag.code == "held_back" for flag in register.flags)
    taxes = estimate_taxes(register, PROFILE)
    ro = year_summary_text(register, taxes, "ro")
    assert "De verificat — deducere reținută" in ro
    assert "nr. 3 · flanșă zincată: 340,00 lei" in ro
    assert "nr. 4 · piesă strung: 210,50 lei" in ro
    en = year_summary_text(register, taxes, "en")
    assert "deduction held back" in en and "no. 3 · flanșă zincată: 340.00 lei" in en


def test_no_held_back_block_when_nothing_is_held_back():
    register = build_fiscal_register([record(2, "hârtie", "100")], PROFILE)
    assert register.held_back == ()
    assert "reținută" not in year_summary_text(register, estimate_taxes(register, PROFILE), "ro")


# ------------------------------------------------------------------ specific rules


@pytest.mark.parametrize(
    "text",
    [
        "am sponsorizat echipa de handbal cu 800 lei",
        "am sponsorizat festivalul local, 1500 lei",
        "sponsorizare concurs 600 lei",
        "eveniment sponsorizat de mine 900 lei",
        "sponsored a school robotics club 400 lei",
        "I sponsored the marathon with 700 lei",
    ],
)
def test_sponsorship_is_not_deductible_in_any_grammatical_form(text):
    (treatment,) = treat(text)
    assert treatment.category == "sponsorizare", text
    assert (treatment.deductibility, treatment.share) == ("none", 0)
    assert "k³" in treatment.source
    assert apply_answer(treatment, "business", profile=PROFILE).deductibility == "none"


@pytest.mark.parametrize(
    "text",
    [
        "pensie facultativă 250 lei",
        "pensie facultativa 250 lei",
        "contribuție pilon 3 180 lei",
        "am plătit pilonul 3, 220 lei",
        "pillar 3 contribution 90 lei",
        "voluntary pension 310 lei",
    ],
)
def test_a_voluntary_pension_contribution_is_capped_in_euro(text):
    (treatment,) = treat(text)
    assert treatment.category == "pensie_facultativa", text
    assert treatment.deductibility == "limited" and treatment.cap_key == "pensie_facultativa"
    assert "alin. (5) lit. g)" in treatment.source


@pytest.mark.parametrize(
    "text",
    ["dobândă la credit 310 lei", "am plătit dobânda creditului, 310 lei", "interest on the loan 120 lei"],
)
def test_interest_on_a_loan_is_a_deductible_expense(text):
    (treatment,) = treat(text)
    assert treatment.category == "dobanzi_bancare", text
    assert (treatment.deductibility, treatment.share) == ("full", 1)
    assert "pct. 7 alin. (5) lit. e)" in treatment.source


@pytest.mark.parametrize(
    "text",
    [
        "rată credit 1400 lei din care dobândă 350 lei",
        "loan instalment 1400 lei of which interest 350 lei",
    ],
)
def test_a_split_instalment_deducts_the_interest_and_not_the_principal(text):
    by_amount = {
        entry.amount: classify(entry, PROFILE)
        for entry in read_message(text, TODAY, "RON").entries
    }
    principal, interest = by_amount[Decimal(1050)], by_amount[Decimal(350)]
    assert principal.category == "in_afara_cheltuielilor" and principal.deductibility == "none"
    assert principal.question_ro is None  # the interest was stated: nothing more to ask
    assert "lit. g)" in principal.source
    assert interest.category == "dobanzi_bancare" and interest.deductibility == "full"


@pytest.mark.parametrize(
    "text", ["rata la credit 1500 lei", "am plătit rata la bancă 1500 lei", "loan instalment 900 lei"]
)
def test_an_instalment_without_its_interest_asks_for_the_interest_part(text):
    (treatment,) = treat(text)
    assert treatment.category == "in_afara_cheltuielilor" and treatment.deductibility == "none"
    assert treatment.asks_interest and "dobândă" in treatment.question_ro
    whole = apply_answer(treatment, "no_interest", profile=PROFILE)
    assert whole.deductibility == "none" and whole.question_ro is None


@pytest.mark.parametrize(
    "text",
    ["diurnă 200 lei conferință Cluj", "diurna 3 zile deplasare 450 lei", "per diem 150 lei work trip"],
)
def test_a_per_diem_asks_whose_it_is_and_the_owners_is_not_deducted(text):
    (treatment,) = treat(text)
    assert treatment.category == "diurna", text  # never the training or the travel rule
    assert (treatment.deductibility, treatment.share) == ("none", 0)
    assert [choice[0] for choice in treatment.choices] == [
        f"{CATEGORY_PREFIX}diurna_angajat",
        f"{CATEGORY_PREFIX}diurna",
    ]
    own = apply_answer(treatment, f"{CATEGORY_PREFIX}diurna", profile=PROFILE)
    assert own.deductibility == "none" and own.needs_review
    assert "lit. g), h)" in own.source
    staff = apply_answer(treatment, f"{CATEGORY_PREFIX}diurna_angajat", profile=PROFILE)
    assert staff.deductibility == "full" and staff.needs_review
    assert "lit. g)" in staff.source


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("diurna angajatului Stan 300 lei", "diurna_angajat"),
        ("employee per diem 300 lei", "diurna_angajat"),
        ("am plătit diurna mea 100 lei", "diurna"),
    ],
)
def test_a_per_diem_that_says_whose_it_is_needs_no_question(text, category):
    (treatment,) = treat(text)
    assert treatment.category == category and treatment.question_ro is None
