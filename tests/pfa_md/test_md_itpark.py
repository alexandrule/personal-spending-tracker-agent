"""Moldova, IT Park resident: the monthly single tax against the minimum per employee,
dividends apart, notes that change nothing, the 70% condition, 2027 parameters, the
company owner's vocabulary and the texts and exports built from them."""

from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal

import pytest

from app.pfa import countries
from app.pfa.md import books, itpark, summary
from app.pfa.md import export as md_export
from app.pfa.md.rules import load_rules
from app.pfa.reader import read_message
from app.pfa.types import Entry, Profile, Record

D = Decimal
REGIME = "rezident_it_park"
P = "rezident_it_park."
TODAY = date(2026, 12, 30)


def record(
    number: int,
    day: date,
    amount: str,
    category: str = itpark.CAT_REVENUE,
    kind: str = "income",
    description: str = "",
    **more,
) -> Record:
    return Record(
        id=str(number),
        kind=kind,  # type: ignore[arg-type]
        date=day,
        amount=D(amount),
        payment="bank",
        doc_type="factura" if kind == "income" else "other",
        doc_number=str(number),
        description=description,
        category=category,
        deductibility="none",
        share=D(0),
        **more,
    )


def invoices(year: int, by_month: dict[int, str]) -> list[Record]:
    return [
        record(index, date(year, month, 10), amount)
        for index, (month, amount) in enumerate(by_month.items(), start=1)
    ]


def profile(year: int = 2026, headcount=(("2026-01", 1),), today: date | None = None) -> Profile:
    return Profile(tax_year=year, country="MD", regime=REGIME, headcount=headcount, today=today)


def estimate(records: list[Record], prof: Profile):
    book = books.build_fiscal_register(records, prof)
    return book, books.estimate_taxes(book, prof)


# --------------------------------------------------------------------------- the data


def test_year_parameters_are_data_with_references() -> None:
    r26, r27 = load_rules(2026), load_rules(2027)
    assert r26.number(P + "rate") == r27.number(P + "rate") == D("0.07")
    assert r26.number(P + "minimum_share") == r27.number(P + "minimum_share") == D("0.30")
    assert (r26.number(P + "forecast_salary"), r27.number(P + "forecast_salary")) == (
        D(17400),
        D(18800),
    )
    assert (itpark.minimum_per_employee(r26), itpark.minimum_per_employee(r27)) == (
        D("5220.00"),
        D("5640.00"),
    )
    # The stored minimum is the product of the two parameters, in both years.
    for rules in (r26, r27):
        assert rules.number(P + "minimum_per_employee") == itpark.minimum_per_employee(rules)
    assert r26.number(P + "payment_day") == r27.number(P + "payment_day") == 25
    assert r26.number(P + "eligible_share") == D("0.70")
    assert (r26.number(P + "dividend_rate"), r27.number(P + "dividend_rate")) == (
        D("0.06"),
        D("0.08"),
    )
    assert r27.number(P + "dividend_rate_earlier") == D("0.06")
    for rule in r26.group(REGIME) + r27.group(REGIME):
        assert rule.legal_ref and rule.confidence in ("C1", "C2", "UNCONFIRMED")


def test_what_the_notes_do_not_confirm_for_2027_is_null_and_flagged() -> None:
    r27 = load_rules(2027)
    for key in ("late_interest", "vat_threshold", "insured_income", "late_filing_fine"):
        rule = r27.rule(P + key)
        assert rule.value is None and rule.confidence == "UNCONFIRMED" and rule.needs_review
    assert r27.rule(P + "annual_verification").month_day is None
    # Unknown in both years: never a number.
    for rules in (load_rules(2026), r27):
        for key in ("park_fee_scale", "late_filing_fine", "budget_code"):
            assert rules.rule(P + key).value is None


# --------------------------------------------------------------------------- arithmetic


@pytest.mark.parametrize(
    ("revenue", "employees", "tax", "applies"),
    [
        ("150000", 1, "10500.00", "percent"),  # worked example (a)
        ("20000", 1, "5220.00", "minimum"),  # worked example (b)
        ("600000", 3, "42000.00", "percent"),  # worked example (c)
        ("74571.43", 1, "5220.00", "percent"),  # at the minimum: 7% is exactly 5,220.00
        ("74000", 1, "5220.00", "minimum"),  # just below
        ("75000", 1, "5250.00", "percent"),  # just above
        ("100000", 2, "10440.00", "minimum"),
        ("149142.86", 2, "10440.00", "percent"),
        ("300000", 5, "26100.00", "minimum"),
        ("0", 2, "10440.00", "minimum"),  # no revenue, employees: the minimum is due
        ("0", 0, "0.00", "nothing"),  # no revenue, no employees: nothing due
        ("50000", 0, "3500.00", "percent"),  # no employees: the minimum is zero
    ],
)
def test_month_tax_at_below_and_above_the_minimum(
    revenue: str, employees: int, tax: str, applies: str
) -> None:
    rules = load_rules(2026)
    per_employee = itpark.minimum_per_employee(rules)
    percent, minimum, due, which = itpark.month_tax(
        D(revenue), employees, rules.number(P + "rate"), per_employee
    )
    assert (due, which) == (D(tax), applies)
    assert minimum == per_employee * employees
    assert due == max(percent, minimum)


def test_2027_uses_the_2027_minimum() -> None:
    records = invoices(2027, {1: "20000", 2: "150000", 3: "600000"})
    _, taxes = estimate(records, profile(2027, (("2027-01", 1), ("2027-03", 3))))
    rows = taxes.itp_months[:3]
    assert [(r.tax, r.applies) for r in rows] == [
        (D("5640.00"), "minimum"),
        (D("10500.00"), "percent"),
        (D("42000.00"), "percent"),
    ]
    assert rows[2].minimum == D("16920.00")
    assert rows[0].due == date(2027, 2, 25)
    assert taxes.figure("minimum_per_employee").amount == D("5640.00")
    assert "HG nr. 705/2026" in taxes.figure("minimum_per_employee").legal_ref


def test_a_whole_year_with_uneven_months_and_a_changing_headcount() -> None:
    revenue = {
        1: "150000",
        2: "20000",
        4: "74571.43",
        5: "600000",
        6: "100000",
        8: "250000",
        9: "149142.86",
        10: "10000",
        11: "300000",
    }
    headcount = (("2026-01", 1), ("2026-06", 2), ("=2026-08", 3))
    book, taxes = estimate(invoices(2026, revenue), profile(headcount=headcount))
    rows = taxes.itp_months
    assert [r.month for r in rows] == list(range(1, 13))  # March, July, December: no revenue
    assert [r.employees for r in rows] == [1, 1, 1, 1, 1, 2, 2, 3, 2, 2, 2, 2]
    expected = [
        ("10500.00", "percent"),
        ("5220.00", "minimum"),
        ("5220.00", "minimum"),  # March: no revenue, one employee
        ("5220.00", "percent"),
        ("42000.00", "percent"),
        ("10440.00", "minimum"),
        ("10440.00", "minimum"),  # July: no revenue, two employees
        ("17500.00", "percent"),  # August: three employees, minimum 15,660
        ("10440.00", "percent"),
        ("10440.00", "minimum"),
        ("21000.00", "percent"),
        ("10440.00", "minimum"),  # December: no revenue
    ]
    assert [(str(r.tax), r.applies) for r in rows] == expected
    assert rows[7].minimum == D("15660.00")
    assert taxes.total == D("158860.00") == rows[-1].tax_ytd
    assert sum((r.percent_tax for r in rows), D(0)) == D("115760.00")  # the minimum adds 43,100
    assert book.gross_income == D("1653714.29") == rows[-1].revenue_ytd
    assert not taxes.total_partial and taxes.figure("single_tax").in_total
    # Each month stands alone: the cumulative tax is the sum of the months.
    assert [r.tax_ytd for r in rows][:3] == [D("10500.00"), D("15720.00"), D("20940.00")]
    assert rows[0].due == date(2026, 2, 25) and rows[11].due == date(2027, 1, 25)


def test_a_month_with_no_revenue() -> None:
    with_staff = profile(headcount=(("2026-01", 2),))
    _, taxes = estimate(invoices(2026, {1: "200000"}), with_staff)
    february = taxes.itp_months[1]
    assert (february.revenue, february.tax, february.applies) == (D(0), D("10440.00"), "minimum")
    nobody = profile(headcount=(("2026-01", 0),))
    _, taxes = estimate(invoices(2026, {1: "200000"}), nobody)
    february = taxes.itp_months[1]
    assert (february.tax, february.minimum, february.applies) == (D(0), D(0), "nothing")
    assert "IU17 se depune" in itpark.applies_text(february, "ro")
    assert "still filed" in itpark.applies_text(february, "en")
    assert taxes.total == D("14000.00")


def test_the_due_date_is_the_25th_and_a_weekend_shows_the_next_working_day() -> None:
    assert itpark.due_dates(2026, 1, 25) == (date(2026, 2, 25), date(2026, 2, 25))
    # 25 April 2026 is a Saturday: the notes' own example moves it to Monday 27 April.
    assert itpark.due_dates(2026, 3, 25) == (date(2026, 4, 25), date(2026, 4, 27))
    # 25 October 2026 is a Sunday.
    assert itpark.due_dates(2026, 9, 25) == (date(2026, 10, 25), date(2026, 10, 26))
    assert itpark.due_dates(2026, 12, 25) == (date(2027, 1, 25), date(2027, 1, 25))
    _, taxes = estimate(invoices(2026, {3: "100000"}), profile())
    march = next(r for r in taxes.itp_months if r.month == 3)
    line = summary.it_park_month_line(march, 2026, "ro")
    assert "până la 25.04.2026 (sâmbătă; următoarea zi lucrătoare 27.04.2026)" in line
    note = next(n for n in taxes.notes if n.code == "weekend")
    assert "sărbătorile legale nu sunt în datele lui" in note.text_ro and not note.review


def test_expenses_and_salaries_do_not_change_the_tax() -> None:
    base = invoices(2026, {1: "150000", 2: "20000"})
    _, plain = estimate(base, profile())
    noted = [
        *base,
        record(50, date(2026, 1, 20), "40000", itpark.CAT_SALARY, "expense", "salarii"),
        record(51, date(2026, 2, 3), "8000", itpark.CAT_NOTE, "expense", "chirie birou"),
    ]
    book, taxes = estimate(noted, profile())
    assert taxes.total == plain.total
    assert [r.tax for r in taxes.itp_months] == [r.tax for r in plain.itp_months]
    assert (book.itp.salaries, book.itp.other_payments) == (D("40000.00"), D("8000.00"))
    assert book.expenses_deducted == 0 and book.expenses_total == D("48000.00")
    note = next(n for n in taxes.notes if n.code == "expenses_do_not_count")
    assert "nu schimbă impozitul unic" in note.text_ro and "40.000,00" in note.text_ro


def test_money_received_for_a_recorded_invoice_is_not_counted_twice() -> None:
    base = invoices(2026, {1: "150000"})
    paid = record(60, date(2026, 2, 5), "150000", itpark.CAT_RECEIPT, description="Încasare Acme")
    book, taxes = estimate([*base, paid], profile())
    assert book.gross_income == D("150000.00") and book.monthly_income[1] == 0
    assert (book.itp.receipts, book.itp.receipts_count) == (D("150000.00"), 1)
    assert taxes.itp_months[0].tax == D("10500.00")
    assert taxes.itp_months[1].revenue == 0  # February: only the minimum
    journal = books.build_journal([*base, paid], 2026)
    assert journal.total_income == D("150000.00")  # the receipt is shown, not added
    row = next(r for r in journal.rows if r.record_id == "60")
    assert row.income == 0 and "nu se adună" in row.explanation and "150.000,00" in row.explanation
    assert "depune singur IU17" in journal.note_ro


def test_dividends_are_outside_the_single_tax_2026() -> None:
    base = invoices(2026, {1: "150000"})
    _, plain = estimate(base, profile())
    dividend = record(70, date(2026, 1, 28), "50000", itpark.CAT_DIVIDEND, "expense", "dividende")
    book, taxes = estimate([*base, dividend], profile())
    assert taxes.total == plain.total  # never added
    assert book.expenses_total == 0  # not an expense note either
    (item,) = taxes.dividends
    assert (item.rate, item.withholding) == (D("0.06"), D("3000.00"))
    assert "CF art. 90^1" in item.legal_ref
    figure = taxes.figure("dividend_withholding")
    assert figure.amount == D("3000.00") and not figure.in_total
    assert taxes.figure("dividends").amount == D("50000.00")
    assert sum(f.amount for f in taxes.figures if f.in_total) == taxes.total


def test_dividends_in_2027_depend_on_the_year_of_the_profit() -> None:
    prof = profile(2027, (("2027-01", 1),))
    paid = date(2027, 5, 10)

    def one(description: str):
        item = record(1, paid, "100000", itpark.CAT_DIVIDEND, "expense", description)
        _, taxes = estimate([item], prof)
        return taxes

    unknown = one("dividende")
    (item,) = unknown.dividends
    assert item.withholding is None and item.needs_review
    assert item.options == ((D("0.06"), D("6000.00")), (D("0.08"), D("8000.00")))
    assert unknown.figure("dividend_withholding").amount is None
    assert any(n.code == "dividend_profit_year" and n.review for n in unknown.notes)
    old = one("dividende din profitul 2026").dividends[0]
    assert (old.rate, old.withholding) == (D("0.06"), D("6000.00"))
    new = one("dividends from profit 2027").dividends[0]
    assert (new.rate, new.withholding) == (D("0.08"), D("8000.00"))
    assert "Legea nr. 247/2026" in new.legal_ref and new.needs_review


def test_headcount_never_stated_computes_no_minimum_and_says_so() -> None:
    _, taxes = estimate(invoices(2026, {3: "20000"}), profile(headcount=()))
    march = taxes.itp_months[0]
    assert (march.employees, march.minimum, march.applies) == (None, None, "percent_only")
    assert all(row.minimum is None for row in taxes.itp_months)
    assert march.tax == D("1400.00") == taxes.total and taxes.total_partial
    assert "minimul pe angajat" in taxes.missing_ro[0]
    assert any(n.code == "headcount_unknown" and "/angajati" in n.text_ro for n in taxes.notes)


def test_headcount_holds_from_a_month_on_or_for_one_month_only() -> None:
    stated = (("2026-06", 2), ("=2026-08", 5), ("2026-10", 0))
    counts = [itpark.employees_in(stated, 2026, month) for month in range(1, 13)]
    assert counts[:5] == [(2, True)] * 5  # before the first statement: carried back, assumed
    assert counts[5:] == [(2, False), (2, False), (5, False), (2, False)] + [(0, False)] * 3
    assert itpark.employees_in((), 2026, 3) == (None, False)
    assert itpark.employees_in(stated, 2027, 1) == (0, False)
    _, taxes = estimate(invoices(2026, {1: "10000"}), profile(headcount=stated))
    assert any(n.code == "headcount_assumed" and n.review for n in taxes.notes)


def test_months_start_at_the_first_record_and_stop_at_today() -> None:
    signed_up = profile(headcount=(("2026-12", 2),), today=TODAY)
    _, taxes = estimate(invoices(2026, {11: "30000"}), signed_up)
    assert [r.month for r in taxes.itp_months] == [11, 12]
    assert taxes.itp_months[1].in_progress and taxes.total_partial
    assert taxes.missing_ro == ("lunile dinaintea primei înregistrări",)
    # A year in progress: nothing is shown for months that have not come yet.
    spring = profile(headcount=(("2026-01", 1),), today=date(2026, 3, 9))
    _, taxes = estimate(invoices(2026, {1: "100000"}), spring)
    assert [r.month for r in taxes.itp_months] == [1, 2, 3]
    # The next year carries on from the sign-up month even with no record yet.
    january = profile(2027, (("2026-12", 2),), today=date(2027, 1, 20))
    _, taxes = estimate([], january)
    assert [(r.month, r.tax) for r in taxes.itp_months] == [(1, D("11280.00"))]


def test_the_70_percent_condition_is_tracked_only_when_revenue_is_marked() -> None:
    eligible = invoices(2026, {1: "70000", 2: "50000"})
    _, quiet = estimate(eligible, profile())
    assert quiet.figure("eligible_revenue") is None
    assert not any(n.code.startswith("eligible") for n in quiet.notes)
    some = [*eligible, record(9, date(2026, 2, 12), "30000", itpark.CAT_REVENUE_OTHER)]
    book, taxes = estimate(some, profile())
    assert book.gross_income == D("150000.00")  # other activity is in the tax base
    assert taxes.itp_months[1].percent_tax == D("5600.00")
    assert "80%" in taxes.figure("eligible_revenue").label_ro  # 120,000 of 150,000
    assert any(n.code == "eligible_tracked" for n in taxes.notes)
    many = [*eligible, record(9, date(2026, 2, 12), "60000", itpark.CAT_REVENUE_OTHER)]
    _, taxes = estimate(many, profile())
    warning = next(n for n in taxes.notes if n.code == "eligible_below")
    assert "66,7%" in warning.text_ro and "sub pragul de 70%" in warning.text_ro
    assert "66.7%" in warning.text_en and warning.review
    assert "Legea nr. 77/2016 art. 2" in warning.legal_ref


# --------------------------------------------------------------------------- vocabulary


def read(text: str, regime: str = REGIME):
    prof = Profile(tax_year=2026, country="MD", regime=regime)
    return books.reread(text, read_message(text, TODAY, "MDL", "MDL"), prof)


@pytest.mark.parametrize(
    "text",
    [
        "am facturat 5000 EUR către Acme",
        "factura 12 către Acme 5000 EUR",
        "am emis factura 12 către Acme 5000 EUR",
        "am emis factura nr 7 pentru Globex 30000 lei",
        "invoiced Acme 4000 USD",
        "invoice #14 to Initech 2500 EUR",
        "issued invoice 15 to Acme for 1200 EUR",
    ],
)
def test_an_invoice_issued_is_revenue_without_a_question(text: str) -> None:
    result = read(text)
    assert result.status == "entries" and result.question_ro is None
    (entry,) = result.entries
    assert (entry.kind, entry.doc_type) == ("income", "factura")
    prof = profile()
    treatment = books.classify_income(entry, prof)
    assert treatment.category == itpark.CAT_REVENUE and treatment.question_ro is None
    assert "CF art. 369" in treatment.source and treatment.needs_review


@pytest.mark.parametrize(
    "text",
    [
        "am primit 5000 EUR de la Acme",
        "am primit 5000 EUR de la Acme prin Payoneer",
        "payment received 2500 EUR from Initech via Wise",
        "received 2500 EUR from Initech",
        "am încasat factura 12 de la Acme 5000 EUR",
        "Acme a plătit factura 12, 5000 EUR",
    ],
)
def test_money_received_asks_one_tap_new_invoice_or_recorded_one(text: str) -> None:
    result = read(text)
    assert result.status == "entries"  # the shared reader's own question is not asked too
    (entry,) = result.entries
    assert entry.kind == "income"
    treatment = books.classify_income(entry, profile())
    assert treatment.question_ro and treatment.question_en
    assert [choice[0] for choice in treatment.choices] == [
        itpark.ANSWER_NEW,
        itpark.ANSWER_PAID,
        itpark.ANSWER_OUTSIDE,
    ]
    assert treatment.choices[2][1] == "Nu este venit (împrumut, bani proprii, restituire)"
    assert treatment.choices[2][2] == "Not revenue (loan, own money, refund)"
    assert "Factură nouă (venit din vânzări)" == treatment.choices[0][1]
    assert "nu schimbă impozitul" in treatment.choices[1][1]
    new = books.apply_answer(treatment, itpark.ANSWER_NEW, profile=profile())
    assert new.category == itpark.CAT_REVENUE and new.question_ro is None and not new.choices
    paid = books.apply_answer(treatment, itpark.ANSWER_PAID, profile=profile())
    assert paid.category == itpark.CAT_RECEIPT and paid.question_ro is None
    outside = books.apply_answer(treatment, itpark.ANSWER_OUTSIDE, profile=profile())
    assert outside.category == itpark.CAT_OUTSIDE and outside.question_ro is None
    assert outside.needs_review and "CF art. 369" in outside.source


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("am plătit salariile 40000 lei", itpark.CAT_SALARY),
        ("salarii martie 45000 lei", itpark.CAT_SALARY),
        ("paid salaries 40000 MDL", itpark.CAT_SALARY),
        ("dividende 50000 lei", itpark.CAT_DIVIDEND),
        ("am scos dividende 50000 lei", itpark.CAT_DIVIDEND),
        ("took dividends 20000 MDL", itpark.CAT_DIVIDEND),
        ("am plătit chiria biroului 8000 lei", itpark.CAT_NOTE),
        ("am plătit factura 12 către Orange 300 lei", itpark.CAT_NOTE),
    ],
)
def test_salaries_dividends_and_payments_are_money_out(text: str, category: str) -> None:
    result = read(text)
    assert result.status == "entries"
    (entry,) = result.entries
    assert entry.kind == "expense"
    treatment = books.classify(entry, profile())
    assert (treatment.category, treatment.deductibility, treatment.share) == (category, "none", 0)
    assert treatment.source and "nu" in treatment.label_ro or category == itpark.CAT_DIVIDEND
    if category == itpark.CAT_DIVIDEND:
        assert "în afara impozitului unic" in treatment.label_ro
        assert "6% = " in treatment.reply_notes_ro[0] and "nu intră" in treatment.reply_notes_ro[0]


def test_other_activity_is_one_optional_word() -> None:
    for text in (
        "factura 20 către Beta SRL 10000 lei altă activitate",
        "invoiced Beta 500 EUR other activity",
    ):
        (entry,) = read(text).entries
        treatment = books.classify_income(entry, profile())
        assert treatment.category == itpark.CAT_REVENUE_OTHER and treatment.question_ro is None
        assert "70%" in treatment.reply_notes_ro[-1]


def test_other_regimes_and_romania_read_exactly_as_before() -> None:
    for text in (
        "factura 12 către Acme 5000 EUR",
        "am facturat 5000 EUR către Acme",
        "dividende 9 lei",
    ):
        base = read_message(text, TODAY, "MDL", "MDL")
        for regime in ("antreprenor", "ii", "cet18", "patenta", "activ_indep", "unknown"):
            assert read(text, regime) == base
            prof = Profile(tax_year=2026, country="MD", regime=regime)
            assert books.classify_income(base.entries[0], prof) is None
    romania = countries.get("RO")
    assert romania.reread is None and romania.classify_income is None
    assert romania.csv_regimes == () and romania.fx_note_by_regime is None


def test_a_wallet_name_and_an_amount_is_asked_not_filed_as_a_payment() -> None:
    # The shared reader files "Payoneer 2000 USD" as an expense; for a resident it may be
    # a client's payment, so the regime asks which way the money went.
    text = "Payoneer 2000 USD"
    shared = read_message(text, TODAY, "MDL", "MDL")
    asked = read(text)
    assert (asked.status, asked.ask) == ("unsure", "direction")
    assert asked.entries == shared.entries and asked.question_ro == itpark.NAME_ONLY_Q[0]


def test_expense_classification_uses_the_rules_of_the_year() -> None:
    entry = Entry(kind="expense", amount=D("100000"), currency="MDL", raw="dividende 100000 lei")
    treatment = books.classify(entry, profile(2027, (("2027-01", 1),)))
    assert "6% = 6.000,00 lei sau 8% = 8.000,00 lei" in treatment.reply_notes_ro[0]
    assert treatment.needs_review


# --------------------------------------------------------------------------- texts, exports


def a_year():
    records = [
        *invoices(2026, {1: "150000", 2: "20000", 5: "600000", 9: "10000"}),
        record(40, date(2026, 6, 15), "50000", itpark.CAT_DIVIDEND, "expense", "dividende"),
        record(41, date(2026, 6, 30), "40000", itpark.CAT_SALARY, "expense", "salarii"),
        record(42, date(2026, 7, 2), "150000", itpark.CAT_RECEIPT, description="Încasare Acme"),
        record(43, date(2026, 3, 3), "12000", itpark.CAT_REVENUE_OTHER, description="curs"),
        record(
            44,
            date(2026, 12, 30),
            "100125",
            description="Factura Acme",
            original_amount=D("5000"),
            original_currency="EUR",
            fx_rate=D("20.0250"),
        ),
    ]
    prof = profile(headcount=(("2026-01", 1), ("2026-06", 2)), today=TODAY)
    book, taxes = estimate(records, prof)
    return records, prof, book, taxes


@pytest.mark.parametrize("lang", ["ro", "en"])
def test_summary_has_the_month_table_dividends_notes_and_points_to_check(lang: str) -> None:
    _, _, book, taxes = a_year()
    text = summary.year_summary_text(book, taxes, lang)
    assert len(text) < summary.MAX_LENGTH and not text.endswith("…")
    assert text.count("\n  ") >= 12  # twelve months, each on its own line
    if lang == "ro":
        assert "Moldova 2026 · Rezident Moldova IT Park — estimare" in text
        assert "ianuarie: venit 150.000,00 · 7% = 10.500,00 · minim 1 ang. = 5.220,00" in text
        assert "→ 10.500,00 lei (se aplică cota), până la 25.02.2026" in text
        assert (
            "februarie: venit 20.000,00 · 7% = 1.400,00" in text and "(se aplică minimul)" in text
        )
        assert "Impozit unic, total pe lunile arătate: " in text
        assert "Dividende (în afara impozitului unic, nu se adună la el; suma trecută este" in text
        assert "luată ca brută, plătită unei persoane fizice rezidente):" in text
        assert "depune singură IU17 la Serviciul Fiscal de Stat (SFS)" in text
        assert "15.06.2026: 50.000,00 lei → impozit reținut 6% = 3.000,00 lei" in text
        assert "Note care nu schimbă impozitul unic" in text
        assert "De verificat: " in text and "depune singură IU17" in text
    else:
        assert "Moldova 2026 · Moldova IT Park resident — an estimate" in text
        assert "January: revenue 150,000.00 · 7% = 10,500.00 · minimum 1 empl. = 5,220.00" in text
        assert "(the rate applies), by 25.02.2026" in text and "(the minimum applies)" in text
        assert "Dividends (outside the single tax, never added to it; the amount recorded" in text
        assert "with the State Tax Service (SFS)" in text
        assert "withholding 6% = 3,000.00 MDL" in text
        assert "To be checked (de verificat): " in text and "files the IU17 itself" in text
    for tag in ("[C1]", "[C2]", "UNCONFIRMED"):
        assert tag not in text
    # The total is the months' sum; the dividend withholding is not in it.
    assert taxes.total == sum((r.tax for r in taxes.itp_months), D(0))
    assert taxes.total == D("10500") + D("5220") * 3 + D("42000") + D("10440") * 6 + D("10440")


def test_deadlines_list_the_iu17_the_dividend_return_and_the_park_fee() -> None:
    records, prof, _, _ = a_year()
    for lang, month_word in (("ro", "luna 12.2026"), ("en", "month 12.2026")):
        text = summary.deadlines_text(records, prof, TODAY, lang)
        assert month_word in text and "IU17" in text
        assert ("25 ianuarie 2027" if lang == "ro" else "25 January 2027") in text
        assert ("20 ianuarie 2027" if lang == "ro" else "20 January 2027") in text  # park fee
        assert "30 aprilie 2027" in text or "30 April 2027" in text
        assert "UNCONFIRMED" not in text and "⚠" in text
    ro = summary.deadlines_text(records, prof, TODAY, "ro")
    assert "7% × 100.125,00 = 7.008,75; minim 2 × 5.220,00 = 10.440,00: se aplică minimul" in ro
    assert "— 10.440,00 lei" in ro and "nu este impozit" in ro
    # Earlier in a month both the month just ended and the month in progress are listed.
    early = summary.deadlines_text(records, prof, date(2026, 6, 10), "ro")
    assert "luna 05.2026" in early and "luna 06.2026" in early and "25 iunie 2026" in early
    # A weekend: the statutory date and the next working day.
    april = summary.deadlines_text(records, prof, date(2026, 4, 2), "ro")
    assert (
        "25 aprilie 2026" in april
        and "următoarea zi lucrătoare este luni, 27 aprilie 2026" in april
    )
    # A dividend paid in June: its withholding return the month after, apart from the tax.
    june = summary.deadlines_text(records, prof, date(2026, 7, 1), "ro")
    assert "dividendele plătite în 06.2026 (IPC21)" in june and "— 3.000,00 lei" in june


def test_exports_carry_the_month_table_dividends_and_the_list_to_check() -> None:
    from openpyxl import load_workbook

    records, _, book, taxes = a_year()
    md = countries.get("MD")
    journal = md.build_journal(records, 2026)
    workbook = load_workbook(io.BytesIO(md.export_xlsx(journal, book, taxes, "Acme Soft SRL")))
    assert workbook.sheetnames == ["Jurnal", "Estimare", "Reguli"]
    rows = [row for row in workbook["Estimare"].iter_rows(values_only=True)]
    flat = " ".join(str(c) for row in rows for c in row if c is not None)
    assert md_export.ITP_MONTH_TITLE in flat and md_export.ITP_DIVIDEND_TITLE in flat
    january = next(row for row in rows if row[0] == "01.2026")
    assert [D(str(january[i])).quantize(D("0.01")) for i in (1, 3, 5, 6)] == [
        D("150000.00"),
        D("10500.00"),
        D("5220.00"),
        D("10500.00"),
    ]
    assert january[4] == 1 and "se aplică cota / the rate applies" in january[7]
    assert january[8].date() == date(2026, 2, 25)
    assert sum(1 for row in rows if re.fullmatch(r"\d\d\.2026", str(row[0]))) == 12
    assert "de verificat / to be checked" in flat and "SNC „Diferențe de curs" in flat
    assert "Impozit unic, total pe lunile arătate" in flat
    for tag in ("[C1]", "[C2]", "UNCONFIRMED"):
        assert tag not in flat
    header = " ".join(
        str(c) for row in list(workbook["Jurnal"].iter_rows(values_only=True))[:6] for c in row if c
    )
    assert "Acme Soft SRL" in header and "depune singur IU17" in header
    rules_text = " ".join(
        str(c) for row in workbook["Reguli"].iter_rows(values_only=True) for c in row if c
    )
    assert "HG nr. 773/2025" in rules_text and "Scutirea personală" not in rules_text
    pdf = md.export_pdf(journal, book, taxes, "Acme Soft SRL")
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000
    csv_text = md.export_csv(journal, "Acme Soft SRL", taxes).decode("utf-8-sig")
    assert (
        md_export.ITP_MONTH_TITLE in csv_text
        and "01.2026;150000,00;0,00;10500,00;1;5220,00" in csv_text
    )
    assert md_export.ITP_DIVIDEND_TITLE in csv_text and "3000,00" in csv_text
    assert "[de verificat / to be checked]" in csv_text
    # Without the taxes the CSV is the journal alone, as for every other regime.
    assert md_export.ITP_MONTH_TITLE not in md.export_csv(journal, "Acme Soft SRL").decode(
        "utf-8-sig"
    )
