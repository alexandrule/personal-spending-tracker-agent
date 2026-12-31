"""Moldova: each regime's arithmetic at, below and above every threshold in the notes."""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa.md import books, summary
from app.pfa.types import Entry, Profile, Record

D = Decimal


def income(amount, day: date = date(2026, 3, 5), n: int = 1, **more) -> Record:
    values = {
        "id": str(n),
        "kind": "income",
        "date": day,
        "amount": D(str(amount)),
        "payment": "bank",
        "doc_type": "factura",
        "doc_number": str(n),
        "description": "servicii",
        "counterparty": "Acme",
    }
    values.update(more)
    return Record(**values)


def expense(amount, profile: Profile, day: date = date(2026, 4, 1), n: int = 90, **entry) -> Record:
    """An expense filed the way the bot files it: through the regime's ``classify``."""
    made = Entry(
        kind="expense",
        amount=D(str(amount)),
        currency="MDL",
        date=day,
        description=entry.pop("description", "laptop"),
        doc_type=entry.pop("doc_type", "factura"),
        **entry,
    )
    treatment = books.classify(made, profile)
    return Record(
        id=str(n),
        kind="expense",
        date=day,
        amount=made.amount,
        payment="bank",
        doc_type=made.doc_type or "other",
        doc_number="9",
        description=made.description,
        category=treatment.category,
        deductibility=treatment.deductibility,
        share=treatment.share,
    )


def profile(regime: str, year: int = 2026, **more) -> Profile:
    return Profile(tax_year=year, country="MD", regime=regime, **more)


def estimate(records, who: Profile) -> books.MdTaxes:
    return books.estimate_taxes(books.build_fiscal_register(records, who), who)


def amount(taxes: books.MdTaxes, key: str):
    return taxes.figure(key).amount


# ------------------------------------------------------------------ antreprenor independent


@pytest.mark.parametrize(
    ("gross", "tax"),
    [
        ("0", "0.00"),
        ("300000", "45000.00"),  # worked example A
        ("1199999.99", "180000.00"),  # just below the ceiling: 179,999.9985 rounds half up
        ("1200000", "180000.00"),  # at the ceiling: still 15% on everything
        ("1200000.01", "180000.00"),  # one ban above: 0.35 × 0.01 rounds to nothing
        ("1200100", "180035.00"),  # 100 lei above the ceiling at 35%
        ("1500000", "285000.00"),  # 180,000 + 35% × 300,000
    ],
)
def test_single_tax_below_at_and_above_the_ceiling(gross: str, tax: str) -> None:
    who = profile("antreprenor")
    taxes = estimate([income(gross)] if D(gross) else [], who)
    assert amount(taxes, "single_tax") == D(tax)
    # The total is the single tax; it is labelled partial because the AOAM top-up, whose
    # amount is not confirmed, is left out of it.
    assert taxes.total == D(tax) and taxes.total_partial
    assert "diferența AOAM" in taxes.missing_ro[0] and "AOAM top-up" in taxes.missing_en[0]
    assert taxes.figure("single_tax").legal_ref == "CF art. 69^25"
    assert taxes.figure("single_tax").confidence == "C2"
    assert amount(taxes, "ceiling_left") == max(D("1200000") - D(gross), D(0))
    assert taxes.ceiling == D("1200000")


def test_single_tax_by_month_and_year_to_date_with_payment_dates() -> None:
    who = profile("antreprenor")
    records = [
        income(500000, date(2026, 1, 20), 1),
        income(600000, date(2026, 6, 3), 2),
        income(200000, date(2026, 6, 28), 3),  # crosses the ceiling inside June
        income(100000, date(2026, 12, 15), 4),
        income(999999, date(2025, 12, 31), 5),  # another year: not counted
    ]
    taxes = estimate(records, who)
    months = {m.month: m for m in taxes.months}
    assert sorted(months) == [1, 6, 12]
    assert (months[1].income, months[1].tax, months[1].due) == (
        D(500000),
        D("75000.00"),
        date(2026, 2, 25),
    )
    # June: 700,000 at 15% up to the ceiling, the next 100,000 at 35%.
    assert (months[6].income_ytd, months[6].tax) == (D(1300000), D("140000.00"))
    assert months[6].tax_ytd == D("215000.00") and months[6].due == date(2026, 7, 25)
    # December is all above the ceiling and is paid in January of the next year.
    assert (months[12].tax, months[12].due) == (D("35000.00"), date(2027, 1, 25))
    assert sum(m.tax for m in taxes.months) == amount(taxes, "single_tax") == D("250000.00")
    assert taxes.ceiling_used == D(1400000) / D(1200000)
    codes = {note.code for note in taxes.notes}
    assert "ceiling_over" in codes and "vat" in codes  # 1,400,000 is near the VAT threshold
    over = next(n for n in taxes.notes if n.code == "ceiling_over")
    assert "35%" in over.text_ro and "200.000,00" in over.text_ro


@pytest.mark.parametrize(
    ("gross", "near"), [("959999", False), ("960000", True), ("1200000", True)]
)
def test_ceiling_warning_starts_at_80_percent(gross: str, near: bool) -> None:
    taxes = estimate([income(gross)], profile("antreprenor"))
    assert ("ceiling_near" in {n.code for n in taxes.notes}) is near


def test_split_is_shown_and_the_aoam_top_up_is_not_computed() -> None:
    taxes = estimate([income(300000)], profile("antreprenor"))
    assert amount(taxes, "split_bass") == D("23985.00")  # 53.3% of 45,000
    assert amount(taxes, "split_aoam") == D("6930.00")  # 15.4%, one source: flagged
    assert taxes.figure("split_aoam").needs_review
    top_up = taxes.figure("aoam_topup")
    assert top_up.amount is None and top_up.needs_review and not top_up.in_total
    assert taxes.total == D("45000.00")  # neither 12,636 nor 2,527 is added
    assert any(n.code == "aoam_topup" and n.review for n in taxes.notes)


@pytest.mark.parametrize("regime", ["antreprenor", "activ_indep", "patenta", "cet18", "unknown"])
def test_expenses_are_recorded_but_do_not_change_the_tax(regime: str) -> None:
    who = profile(regime)
    without = estimate([income(300000)], who)
    spent = expense(50000, who)
    assert (spent.deductibility, spent.share) == ("none", D(0))
    with_expense = estimate([income(300000), spent], who)
    assert with_expense.total == without.total
    for key in ("single_tax", "tax", "income_tax"):
        if without.figure(key) is not None:
            assert amount(with_expense, key) == amount(without, key)
    book = books.build_fiscal_register([income(300000), spent], who)
    assert book.expenses_total == D(50000) and book.expenses_deducted == 0
    if regime != "unknown":
        said = next(n for n in with_expense.notes if n.code == "expenses_do_not_count")
        assert "Nu schimbă impozitul" in said.text_ro and "do not change the tax" in said.text_en
    treatment = books.classify(Entry(kind="expense", amount=D(1), doc_type="factura"), who)
    assert "nu schimbă impozitul" in treatment.label_ro


def test_2027_single_tax_says_the_ceiling_and_upper_rate_are_not_confirmed() -> None:
    who = profile("antreprenor", 2027)
    taxes = estimate([income(1500000, date(2027, 2, 1))], who)
    # Only the 15% rate is applied, flagged; 2026's ceiling and 35% are not reused.
    assert amount(taxes, "single_tax") == D("225000.00")
    assert taxes.figure("single_tax").needs_review
    assert taxes.ceiling is None and taxes.figure("ceiling_left") is None
    codes = {n.code for n in taxes.notes if n.review}
    assert {"unknown:antreprenor.ceiling", "unknown:antreprenor.upper_rate", "rate_only"} <= codes
    text = summary.year_summary_text(books.build_fiscal_register([], who), taxes, "ro")
    assert "nu este confirmată" in text and "de verificat" in text
    assert "1.200.000,00" not in text and "35%" not in text.replace("de la 35%", "")


# ------------------------------------------------------------------ activitate independentă


@pytest.mark.parametrize(
    ("gross", "tax"),
    [
        ("0", "3000"),
        ("200000", "3000"),  # worked example D: 2,000 is below the minimum
        ("299999", "3000"),
        ("300000", "3000.00"),  # exactly where 1% meets the minimum
        ("300001", "3000.01"),
        ("1000000", "10000.00"),
    ],
)
def test_retail_one_percent_with_the_yearly_minimum(gross: str, tax: str) -> None:
    taxes = estimate([income(gross)] if D(gross) else [], profile("activ_indep"))
    assert amount(taxes, "tax") == D(tax)
    assert amount(taxes, "aoam") == D("2527") and amount(taxes, "aoam_full") == D("12636")
    # The fixed social contribution is compulsory for retail traders (one source: flagged).
    cnas = taxes.figure("cnas")
    assert cnas.amount == D("22878") and cnas.in_total and cnas.needs_review
    assert taxes.total == D(tax) + D("2527") + D("22878")  # example D with CNAS: 28,405
    # The total counts the reduced premium and says what paying after 31 March adds.
    assert taxes.total_partial and "10.109,00 lei" in taxes.missing_ro[0]
    assert not taxes.figure("aoam_full").in_total
    assert taxes.figure("ceiling_left").needs_review  # the ceiling itself is unconfirmed


def test_retail_pensioner_owes_no_fixed_social_contribution() -> None:
    taxes = estimate([income(200000)], profile("activ_indep", pensioner=True))
    assert amount(taxes, "cnas") == 0 and not taxes.figure("cnas").in_total
    assert taxes.total == D("5527")  # 3,000 + 2,527


def test_retail_2027_rate_is_not_confirmed_so_no_tax_is_computed() -> None:
    taxes = estimate([income(200000, date(2027, 5, 1))], profile("activ_indep", 2027))
    assert taxes.figure("tax").amount is None and taxes.figure("cnas").amount is None
    assert amount(taxes, "aoam") == D("3160")
    assert taxes.total == D("3160") and taxes.total_partial
    assert "unknown:activ_indep.rate" in {n.code for n in taxes.notes}
    # The partial total names every figure it leaves out; nothing is reused from 2026.
    named = " ".join(taxes.missing_ro)
    assert "impozitul" in named and "contribuția fixă CNAS" in named and "prima AOAM" in named


# ------------------------------------------------------------------ patentă


def test_patent_total_is_partial_and_names_what_it_leaves_out() -> None:
    who = profile("patenta")
    fee = expense(600, who, description="patenta luna martie", doc_type="chitanta")
    assert fee.category == books.CAT_PATENT_FEE
    taxes = estimate([income(40000), fee], who)
    assert amount(taxes, "cnas_month") == D("1906.50")
    assert amount(taxes, "cnas_year") == D("22878")
    assert D("1906.50") * 12 == D(22878)
    assert amount(taxes, "patent_fees_paid") == D(600)
    assert taxes.figure("patent_fee_due").amount is None  # the fee table is not in the sources
    # Patent holders are in the reduced AOAM group (one source: flagged).
    aoam = taxes.figure("aoam")
    assert aoam.amount == D("2527") and aoam.needs_review and aoam.in_total
    assert amount(taxes, "aoam_full") == D("12636")
    # Fees the user recorded + CNAS for 12 months + the reduced premium, labelled partial.
    assert taxes.total == D(600) + D("22878") + D("2527") and taxes.total_partial
    named = " ".join(taxes.missing_ro)
    assert "taxa patentei" in named and "12 luni" in named and "10.109,00 lei" in named


def test_patent_pensioner_is_exempt_and_2027_amounts_are_unknown() -> None:
    exempt = estimate([income(40000)], profile("patenta", pensioner=True))
    assert amount(exempt, "cnas") == 0 and exempt.figure("cnas_year") is None
    assert exempt.total == D("2527") and exempt.total_partial
    later = estimate([], profile("patenta", 2027))
    assert later.figure("cnas_year").amount is None and later.figure("cnas_month").amount is None
    assert later.figure("aoam").amount is None  # 2027: not given for patent holders
    assert "unknown:cnas.fixed_annual" in {n.code for n in later.notes}
    assert later.total == 0 and later.total_partial
    named = " ".join(later.missing_ro)
    assert "contribuția fixă CNAS" in named and "prima AOAM" in named


# ------------------------------------------------------------------ întreprinzător individual


@pytest.mark.parametrize(
    ("gross", "spent", "tax"),
    [
        ("300000", "0", "32436.00"),  # worked example B: (300,000 − 29,700) × 12%
        ("300000", "50000", "26436.00"),  # falls by 12% of the expenses
        ("29700", "0", "0.00"),  # exactly the personal exemption
        ("29700.01", "0", "0.00"),  # 12% of one ban rounds to nothing
        ("29800", "0", "12.00"),
        ("20000", "0", "0.00"),  # below the exemption: never negative
        ("50000", "80000", "0.00"),  # a loss year
        ("359999.99", "0", "39636.00"),  # just under the cap: the exemption still applies
        ("360000", "0", "43200.00"),  # at the cap: no exemption, flagged
        ("360000.01", "0", "43200.00"),
        ("400000", "0", "48000.00"),  # above the cap: 12% of everything
        ("400000", "50000", "38436.00"),  # net 350,000 is under the cap again
    ],
)
def test_individual_entrepreneur_twelve_percent_of_net_after_the_exemption(
    gross, spent, tax
) -> None:
    who = profile("ii")
    records = [income(gross)]
    if D(spent):
        records.append(expense(spent, who))
    taxes = estimate(records, who)
    assert amount(taxes, "income_tax") == D(tax)
    assert amount(taxes, "cnas") == D("22878") and amount(taxes, "aoam") == D("2527")
    assert taxes.total == D(tax) + D("22878") + D("2527")
    assert not taxes.figure("cnas").needs_review  # founders are named by the CNAS sources
    assert ("loss" in {n.code for n in taxes.notes}) is (D(spent) > D(gross))


def test_example_b_with_the_reduced_premium_and_what_is_flagged() -> None:
    taxes = estimate([income(300000)], profile("ii"))
    # Example B's tax and CNAS, with the founder's reduced AOAM premium (2,527 by 31 March)
    # in place of the full 12,636, which is shown beside it and named on the total line.
    assert taxes.total == D("57841.00") and taxes.total_partial
    aoam, full = taxes.figure("aoam"), taxes.figure("aoam_full")
    assert aoam.needs_review and aoam.in_total and "31 martie" in aoam.label_ro
    assert full.amount == D("12636") and not full.in_total
    assert "10.109,00 lei" in taxes.missing_ro[0] and "31 March" in taxes.missing_en[0]
    codes = {n.code for n in taxes.notes if n.review}
    assert {"ivao", "accounting", "ii_exemption", "aoam_group"} <= codes


@pytest.mark.parametrize("regime", ["ii", "cet18"])
def test_the_personal_exemption_is_lost_from_the_360000_cap(regime: str) -> None:
    who = profile(regime, has_other_insurance=True)

    def tax_at(gross: str) -> books.MdTaxes:
        return estimate([income(gross)], who)

    under, at, over = tax_at("359999"), tax_at("360000"), tax_at("360001")
    assert amount(under, "exemption") == D("29700")
    assert amount(under, "income_tax") == D("39635.88")  # (359,999 − 29,700) × 12%
    for taxes, gross in ((at, "360000"), (over, "360001")):
        assert amount(taxes, "exemption") == 0 and taxes.figure("exemption").needs_review
        assert amount(taxes, "taxable") == D(gross)
        assert amount(taxes, "income_tax") == (D(gross) * D("0.12")).quantize(D("0.01"))
    # One leu more of income costs 12% of the whole exemption: 3,564 lei.
    assert amount(at, "income_tax") - amount(under, "income_tax") == D("3564.12")
    # Exactly at the cap the boundary wording is unread: said, with what it would change.
    at_cap = next(n for n in at.notes if n.code == "exemption_at_cap")
    assert at_cap.review and "3.564,00 lei" in at_cap.text_ro and "exactly" in at_cap.text_en
    assert {n.code for n in over.notes} >= {"exemption_lost"}
    assert "exemption_lost" not in {n.code for n in under.notes}


def test_2027_has_no_confirmed_cap_so_the_exemption_is_applied_and_flagged() -> None:
    taxes = estimate([income(500000, date(2027, 2, 2))], profile("cet18", 2027))
    assert amount(taxes, "exemption") == D("40020") and taxes.figure("exemption").needs_review
    assert any(n.code == "exemption_cap" and n.review for n in taxes.notes)


def test_only_documented_expenses_are_deducted_at_face_value_and_flagged() -> None:
    who = profile("ii")
    with_doc = books.classify(
        Entry(kind="expense", amount=D(1000), description="laptop", doc_type="factura"), who
    )
    no_doc = books.classify(Entry(kind="expense", amount=D(1000), description="laptop"), who)
    assert (with_doc.deductibility, with_doc.share, with_doc.needs_review) == ("full", D(1), True)
    assert (no_doc.deductibility, no_doc.share) == ("none", D(0))
    assert with_doc.question_ro is None and "CF art. 15" in with_doc.source
    records = [income(100000), expense(1000, who), expense(500, who, n=91, doc_type=None)]
    book = books.build_fiscal_register(records, who)
    assert (book.expenses_deducted, book.expenses_not_deducted) == (D(1000), D(500))
    # A part stated by the user is applied; personal use is never deducted.
    mixed = books.apply_answer(with_doc, "mixed", D("0.4"), profile=who)
    assert (mixed.deductibility, mixed.share) == ("limited", D("0.4"))
    assert books.apply_answer(with_doc, "mixed", profile=who).needs_share
    assert books.apply_answer(with_doc, "personal", profile=who).deductibility == "none"
    assert books.apply_answer(no_doc, "business", profile=who).deductibility == "none"


def test_individual_entrepreneur_2027_uses_the_new_exemption_and_leaves_cnas_out() -> None:
    taxes = estimate([income(300000, date(2027, 3, 1))], profile("ii", 2027))
    assert amount(taxes, "exemption") == D("40020")
    assert amount(taxes, "income_tax") == D("31197.60")  # (300,000 − 40,020) × 12%
    assert taxes.figure("cnas").amount is None
    assert amount(taxes, "aoam") == D("3160")  # the 2027 reduced premium, flagged
    assert taxes.total == D("31197.60") + D("3160") and taxes.total_partial
    assert "contribuția fixă CNAS" in taxes.missing_ro[0]


# ------------------------------------------------------------------ CET18


@pytest.mark.parametrize(
    ("gross", "used_at_work", "insured", "tax"),
    [
        ("300000", False, False, "32436.00"),  # worked example C's tax
        ("300000", True, True, "36000.00"),  # employee using the exemption at work
        ("300000", False, True, "32436.00"),  # State-insured, not an employee: exemption
        ("300000", True, False, "36000.00"),
        ("29700", False, True, "0.00"),
        ("29701", False, True, "0.12"),
        ("10000", False, False, "0.00"),
        ("10000", True, True, "1200.00"),
    ],
)
def test_cet18_keeps_the_exemption_and_the_insurance_apart(
    gross, used_at_work, insured, tax
) -> None:
    who = profile("cet18", has_other_insurance=insured, exemption_used_at_work=used_at_work or None)
    taxes = estimate([income(gross)], who)
    assert amount(taxes, "income_tax") == D(tax)
    assert (taxes.figure("exemption") is None) is used_at_work
    assert amount(taxes, "cnas") == 0
    aoam = taxes.figure("aoam")
    if insured:
        # Already insured (employee or State-insured): no premium, a full total.
        assert aoam.amount == 0 and not aoam.needs_review
        assert taxes.total == D(tax) and not taxes.total_partial
    else:
        # The premium of an uninsured person is not settled: never added as a figure.
        assert aoam.amount is None and aoam.needs_review and not aoam.in_total
        assert taxes.total == D(tax) and taxes.total_partial
        assert "prima AOAM" in taxes.missing_ro[0] and "AOAM premium" in taxes.missing_en[0]
        unsettled = next(n for n in taxes.notes if n.code == "aoam_unsettled")
        assert "12.636 lei" in unsettled.text_ro and "2.527 lei" in unsettled.text_ro
    assert any(n.code == "unregistered" and n.review for n in taxes.notes)
    assert books.exemption_used_at_work(who) is used_at_work
    # Romania's salary-level fact is never read for this: setting it changes nothing.
    other = profile("cet18", has_other_insurance=insured, salary_at_least_6_min_wages=True)
    assert amount(estimate([income(gross)], other), "exemption") is not None


def test_no_regime_and_no_rules_compute_nothing_and_say_so() -> None:
    nothing = estimate([income(300000)], profile("unknown"))
    assert nothing.total is None and {f.key for f in nothing.figures} == {"income", "expenses"}
    assert "/regim" in nothing.notes[0].text_ro
    old = estimate([income(300000, date(2025, 5, 5))], profile("antreprenor", 2025))
    assert old.total is None and "2025" in old.notes[0].text_ro and old.notes[0].code == "no_rules"


# ------------------------------------------------------------------ journal, summary, dates


def test_journal_is_a_dated_working_record_with_document_counterparty_and_payment() -> None:
    records = [
        income(1000, date(2026, 5, 2), 2, payment="cash", doc_type="chitanta", doc_number="4"),
        income(
            "10012.50",
            date(2026, 3, 1),
            1,
            original_amount=D(500),
            original_currency="EUR",
            fx_rate=D("20.0250"),
        ),
        Record(
            id="3",
            kind="expense",
            date=date(2026, 5, 2),
            amount=D("250.50"),
            payment="cash",
            doc_type="bon",
            doc_number="",
            description="internet",
            counterparty="Moldtelecom",
        ),
        income(5, date(2025, 1, 1), 9),
    ]
    journal = books.build_journal(records, 2026)
    assert [row.record_id for row in journal.rows] == ["1", "2", "3"]
    first = journal.rows[0]
    assert (first.document, first.counterparty, first.payment) == ("factură 1", "Acme", "bank")
    assert first.original == "500.00 EUR × 20.025"
    assert (journal.total_income, journal.total_expense) == (D("11012.50"), D("250.50"))
    assert (journal.receipts_cash, journal.receipts_bank) == (D(1000), D("10012.50"))
    assert journal.payments_cash == D("250.50") and journal.currency == "MDL"
    assert "nu formular oficial" in journal.note_ro and "not an official form" in journal.note_en


@pytest.mark.parametrize("lang", ["ro", "en"])
def test_summary_shows_each_figure_with_its_reference_and_marks(lang: str) -> None:
    who = profile("antreprenor")
    records = [income(300000), expense(5000, who)]
    book = books.build_fiscal_register(records, who)
    text = summary.year_summary_text(book, books.estimate_taxes(book, who), lang)
    assert "Moldova 2026" in text and "\n   CF art. 69^25\n" in text
    assert "(articol nevăzut) ⚠" in text and "de verificat" in text
    # No internal confidence tag reaches the user.
    for tag in ("[C1]", "[C2]", "[UNCONFIRMED]", "UNCONFIRMED"):
        assert tag not in text
    assert "(parțial: fără diferența AOAM" in text or "(partial: without the AOAM top-up" in text
    if lang == "ro":
        assert "45.000,00 lei" in text and "900.000,00 lei" in text and "25 aprilie 2026" in text
        assert "Nu schimbă impozitul" in text
    else:
        assert "45,000.00 MDL" in text and "25 April 2026" in text and "RON" not in text
        assert "do not change the tax" in text


def test_deadlines_for_each_regime_on_new_years_eve_2026() -> None:
    today = date(2026, 12, 31)
    records = [income(100000, date(2026, 12, 10))]
    cnas_december = (date(2027, 1, 25), D("1906.50"), True)  # monthly, by the 25th: one source

    def dated(regime: str, **more):
        items = books.deadlines(records, profile(regime, **more), today)
        return [(d.date, d.amount, d.needs_review) for d in items if d.date is not None]

    # December's single tax: notice by 10 January, payment by 25 January.
    assert dated("antreprenor") == [(date(2027, 1, 25), D("15000.00"), False)]
    assert dated("cet18") == [
        (date(2027, 3, 31), None, False),  # the premium's amount is not settled
        (date(2027, 4, 30), D("8436.00"), False),  # (100,000 − 29,700) × 12%
    ]
    assert dated("cet18", has_other_insurance=True) == [(date(2027, 4, 30), D("8436.00"), False)]
    assert dated("cet18", has_other_insurance=True, exemption_used_at_work=True) == [
        (date(2027, 4, 30), D("12000.00"), False)
    ]
    # 25 March returns are unconfirmed dates: shown, flagged.
    assert dated("ii") == [
        cnas_december,
        (date(2027, 3, 25), D("8436.00"), True),
        (date(2027, 3, 31), D("3160"), True),  # the 2027 reduced premium, not 2026's 2,527
    ]
    assert dated("activ_indep") == [
        cnas_december,
        (date(2027, 3, 25), D("3000"), True),
        (date(2027, 3, 31), D("3160"), False),
    ]
    assert dated("activ_indep", pensioner=True)[0] == (date(2027, 3, 25), D("3000"), True)
    assert dated("patenta") == [cnas_december, (date(2027, 3, 31), None, True)]
    assert dated("patenta", pensioner=True) == [(date(2027, 3, 31), None, True)]
    assert books.deadlines(records, profile("unknown"), today) == ()


def test_a_month_without_income_shows_no_amount_to_pay() -> None:
    who = profile("antreprenor")
    records = [income(10000, date(2026, 5, 20))]
    item = books.deadlines(records, who, date(2026, 12, 30))[0]
    assert item.date == date(2027, 1, 25) and item.amount is None
    assert "nimic de plătit" in item.label_ro and "nothing to pay" in item.label_en
    assert "0,00 lei" not in summary.deadlines_text(records, who, date(2026, 12, 30), "ro")


def test_single_tax_deadline_moves_with_the_calendar() -> None:
    who = profile("antreprenor")
    records = [income(10000, date(2026, 5, 20), 1), income(20000, date(2026, 6, 2), 2)]
    on_25th = books.deadlines(records, who, date(2026, 6, 25))[0]
    assert (on_25th.date, on_25th.amount) == (date(2026, 6, 25), D("1500.00"))  # for May
    after = books.deadlines(records, who, date(2026, 6, 26))[0]
    assert (after.date, after.amount) == (date(2026, 7, 25), D("3000.00"))  # for June
    january = books.deadlines(records, who, date(2026, 1, 5))[0]
    assert january.date == date(2026, 1, 25) and january.amount is None  # December 2025: no rules
    text = summary.deadlines_text(records, who, date(2026, 6, 26), "ro")
    assert "25 iulie 2026" in text and "3.000,00 lei" in text and "⚠ de verificat" in text
    assert "[C" not in text and "UNCONFIRMED" not in text
    assert "25 July 2026" in summary.deadlines_text(records, who, date(2026, 6, 26), "en")


def test_deadlines_in_2027_say_when_an_amount_is_not_confirmed() -> None:
    items = books.deadlines([], profile("patenta", 2027), date(2027, 2, 1))
    cnas = next(d for d in items if "CNAS" in d.label_ro)
    assert cnas.date == date(2027, 2, 25) and cnas.amount is None
    assert "nu este confirmată" in cnas.label_ro and cnas.needs_review
    late = books.deadlines([], profile("cet18", 2027), date(2027, 5, 1))
    assert [d.date for d in late] == [date(2028, 3, 31), date(2028, 4, 30)]
    assert "nu am încă regulile anului 2028" in late[0].label_ro  # nothing reused from 2027


def test_summary_and_notes_are_never_cut_inside_a_word() -> None:
    assert summary._clip("unu doi trei patru cinci", 12) == "unu doi …"
    assert summary._clip("Prima frază. A doua frază este lungă.", 20) == "Prima frază. …"
    for regime in ("antreprenor", "activ_indep", "patenta", "ii", "cet18"):
        who = profile(regime)
        book = books.build_fiscal_register([income(1300000)], who)
        text = summary.year_summary_text(book, books.estimate_taxes(book, who), "ro")
        for line in text.split("\n"):
            if line.endswith("…"):
                assert line == "…" or line.endswith(" …"), line
