"""Moldova, IT Park resident: what an independent scoring run found, one test per rule.

Dividend alternatives, the profit year read from the message, a headcount of zero,
what the single tax includes, the assumptions under the dividend withholding, texts
meant for a sole trader, and questions the message already answers."""

from __future__ import annotations

import io
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.pfa import countries
from app.pfa.md import books, itpark, regimes, summary
from app.pfa.md import export as md_export
from app.pfa.md.rules import load_rules
from app.pfa.reader import read_message
from tests.pfa_md.test_md_itpark import TODAY, estimate, invoices, profile, read, record
from tests.pfa_md.test_md_itpark_bot import ION, VERA, bot, records_of, sign_up, taxes_of, user

__all__ = ["bot"]  # the fixture
D = Decimal
P = "rezident_it_park."


def dividend(number: int, amount: str, description: str, year: int = 2027) -> object:
    day = date(year, 5, 10 + number)
    return record(number, day, amount, itpark.CAT_DIVIDEND, "expense", description)


# --- 1. several dividends, some with a known rate: both alternatives hold the known part


def test_both_dividend_alternatives_include_the_withholding_already_known() -> None:
    paid = [
        dividend(1, "100000", "dividende din profitul 2026"),  # 6% = 6,000, known
        dividend(2, "200000", "dividende din profitul 2027"),  # 8% = 16,000, known
        dividend(3, "50000", "dividende"),  # 6% = 3,000 or 8% = 4,000
    ]
    _, taxes = estimate(paid, profile(2027, (("2027-01", 1),)))
    settled, options = itpark.dividend_alternatives(taxes.dividends)
    assert settled == D("22000.00")
    assert options == ((D("0.06"), D("25000.00")), (D("0.08"), D("26000.00")))
    note = next(n for n in taxes.notes if n.code == "dividend_profit_year")
    assert "25.000,00 lei (la 6%) sau 26.000,00 lei (la 8%)" in note.text_ro
    assert "ambele sume cuprind 22.000,00 lei" in note.text_ro
    assert "25,000.00 MDL (at 6%) or 26,000.00 MDL (at 8%)" in note.text_en and note.review
    assert taxes.figure("dividend_withholding").amount is None  # never one confident number


def test_dividend_alternatives_with_nothing_known_and_with_everything_known() -> None:
    prof = profile(2027, (("2027-01", 1),))
    _, taxes = estimate([dividend(1, "50000", "dividende")], prof)
    assert itpark.dividend_alternatives(taxes.dividends) == (
        0,
        ((D("0.06"), D("3000.00")), (D("0.08"), D("4000.00"))),
    )
    note = next(n for n in taxes.notes if n.code == "dividend_profit_year")
    assert "ambele sume" not in note.text_ro
    _, taxes = estimate([dividend(1, "50000", "dividende din profitul 2026")], prof)
    assert itpark.dividend_alternatives(taxes.dividends) == (D("3000.00"), ())
    assert not any(n.code == "dividend_profit_year" for n in taxes.notes)
    assert taxes.figure("dividend_withholding").amount == D("3000.00")


# --- 2. the reply to a dividend uses the profit year written in the message


@pytest.mark.parametrize(
    ("text", "one_rate"),
    [
        ("dividende din profitul 2026 100000 lei", "6% = 6.000,00 lei"),
        ("am scos dividende din profitul anului 2027 100000 lei", "8% = 8.000,00 lei"),
        ("dividends from profit 2026 100000 MDL", "6% = 6.000,00 lei"),
    ],
)
def test_the_dividend_reply_uses_the_profit_year_in_the_message(text: str, one_rate: str) -> None:
    prof = profile(2027, (("2027-01", 1),))
    (entry,) = read(text).entries
    treatment = books.classify(entry, prof)
    first = treatment.reply_notes_ro[0]
    assert one_rate in first and " sau " not in first and "scrie" not in first
    # The summary applies the same year to the saved record.
    saved = record(1, date(2027, 5, 10), "100000", treatment.category, "expense", text)
    _, taxes = estimate([saved], prof)
    assert f"{itpark._pct(taxes.dividends[0].rate)}% = " in first
    assert itpark.profit_year(text) in (2026, 2027)


def test_a_dividend_without_a_profit_year_still_shows_both_rates_in_2027() -> None:
    (entry,) = read("dividende 100000 lei").entries
    first = books.classify(entry, profile(2027, (("2027-01", 1),))).reply_notes_ro[0]
    assert "6% = 6.000,00 lei sau 8% = 8.000,00 lei" in first and "profitul 2026" in first
    assert itpark.profit_year("dividende 100000 lei") is None


# --- 3. a headcount of zero is flagged


def test_zero_employees_is_computed_but_flagged_with_the_reason() -> None:
    nobody = profile(headcount=(("2026-01", 0),))
    _, taxes = estimate(invoices(2026, {1: "200000"}), nobody)
    assert taxes.itp_months[0].tax == D("14000.00")  # the amount stays
    note = next(n for n in taxes.notes if n.code == "headcount_zero")
    assert note.review and "administrator-fondator de SRL fără contract de muncă" in note.text_ro
    assert "nu este confirmat" in note.text_ro and "no source for an SRL" in note.text_en
    assert "CF art. 370 alin. (2)" in note.legal_ref and "SFS 37.39" in note.legal_ref
    text = summary.deadlines_text(invoices(2026, {11: "200000"}), nobody, date(2026, 12, 2), "ro")
    assert "cu 0 angajați, de verificat dacă administratorul-fondator fără contract" in text
    # With employees there is nothing to flag.
    _, taxes = estimate(invoices(2026, {1: "200000"}), profile())
    assert not any(n.code == "headcount_zero" for n in taxes.notes)
    # One month at zero is enough.
    mixed = profile(headcount=(("2026-01", 2), ("=2026-02", 0)))
    _, taxes = estimate(invoices(2026, {1: "200000"}), mixed)
    assert any(n.code == "headcount_zero" for n in taxes.notes)


async def test_the_bot_warns_when_the_headcount_given_is_zero(bot) -> None:
    await sign_up(bot, employees="0")
    done = bot.telegram.last_text(ION)
    assert "⚠ De verificat: cu 0 angajați minimul este 0." in done
    assert "administrator-fondator de SRL fără contract de muncă" in done and "SFS 37.39" in done
    await bot.text(ION, "/angajati 2")
    assert "De verificat" not in bot.telegram.last_text(ION)
    await bot.text(ION, "/angajati 2026-11 0")
    assert "⚠ De verificat: cu 0 angajați minimul este 0." in bot.telegram.last_text(ION)
    await bot.text(ION, "factura 1 către Acme 10000 lei pe 5 noiembrie")
    await bot.text(ION, "/registru")
    assert "nu este confirmat dacă te numeri la minim" in bot.telegram.last_text(ION)


# --- 4. what the single tax includes


@pytest.mark.parametrize("year", [2026, 2027])
def test_local_real_estate_and_road_taxes_are_to_be_checked(year: int) -> None:
    rules = load_rules(year)
    covers, local = rules.rule(P + "covers"), rules.rule(P + "covers_local")
    for word in ("taxele locale", "imobiliare", "drumuri"):
        assert word not in covers.label_ro.lower() and word in local.label_ro.lower()
    assert not covers.needs_review and "contribuțiile sociale" in covers.label_ro
    assert local.confidence == "UNCONFIRMED" and local.needs_review
    assert "CF art. 372 alin. (1)" in local.legal_ref and "2023" in local.note_ro
    # The exported rules sheet marks the three taxes, and only them, to be checked.
    from openpyxl import load_workbook

    prof = profile(year, ((f"{year}-01", 1),))
    records = invoices(year, {1: "1000"})
    book, taxes = estimate(records, prof)
    md = countries.get("MD")
    data = md.export_xlsx(md.build_journal(records, year), book, taxes, "Acme Soft SRL")
    rows = list(load_workbook(io.BytesIO(data))["Reguli"].iter_rows(values_only=True))
    flagged = next(row for row in rows if row[0] and local.label_ro in str(row[0]))
    assert any("de verificat" in str(cell) for cell in flagged if cell)
    plain = next(row for row in rows if row[0] and covers.label_ro in str(row[0]))
    assert not any("de verificat" in str(cell) for cell in plain if cell)


# --- 5. the dividend withholding says what it assumes


def test_the_dividend_withholding_states_its_assumptions_and_is_flagged() -> None:
    (entry,) = read("am scos dividende 50000 lei").entries
    treatment = books.classify(entry, profile())
    assert treatment.needs_review
    amount, assumed = treatment.reply_notes_ro
    assert "6% = 3.000,00 lei" in amount
    assert assumed.startswith("⚠ De verificat:") and "luată ca dividend brut" in assumed
    assert "persoane fizice rezidente" in assumed and "art. 91" in assumed
    assert "suma primită în mână (netă)" in assumed
    assert (
        "taken as the gross dividend paid to a resident individual" in treatment.reply_notes_en[1]
    )
    saved = record(1, date(2026, 6, 15), "50000", itpark.CAT_DIVIDEND, "expense", "dividende")
    book, taxes = estimate([*invoices(2026, {6: "100000"}), saved], profile())
    assert taxes.dividends[0].needs_review and taxes.figure("dividend_withholding").needs_review
    note = next(n for n in taxes.notes if n.code == "dividend_gross")
    assert note.review and "art. 91" in note.legal_ref
    text = summary.year_summary_text(book, taxes, "ro")
    assert "suma trecută este luată ca brută, plătită unei persoane fizice rezidente" in text
    assert "→ impozit reținut 6% = 3.000,00 lei" in text
    rule = load_rules(2026).rule(P + "dividend_assumptions")
    assert rule.needs_review and rule.legal_ref == "CF art. 90^1 (rezidenți); art. 91 (nerezidenți)"


# --- 6. wording for a company owner


@pytest.mark.parametrize(
    "text",
    [
        "am primit împrumut 50000 lei de la asociat",
        "aport asociat 20000 lei",
        "am pus 5000 lei în contul firmei",
        "dobândă bancă 120 lei",
        "refund 100 EUR from AWS",
        "loan from the founder 3000 EUR",
    ],
)
def test_a_loan_own_money_a_refund_or_interest_is_a_note_with_no_question(text: str) -> None:
    shared = read_message(text, TODAY, "MDL", "MDL")
    assert shared.status == "unsure"  # the shared reader asks, citing sole-trader rules
    result = read(text)
    assert result.status == "entries" and result.question_ro is None
    (entry,) = result.entries
    assert entry.description.startswith(itpark.OUTSIDE_MARK)
    prof = profile()
    if entry.kind == "income":
        treatment = books.classify_income(entry, prof)
    else:
        treatment = books.classify(entry, prof)
    assert treatment.category == itpark.CAT_OUTSIDE and treatment.question_ro is None
    assert treatment.needs_review and "nu este venit din vânzări" in treatment.label_ro
    for words in (treatment.source, *treatment.reply_notes_ro, *treatment.reply_notes_en):
        assert "art. 68" not in words and "Norme" not in words  # Moldovan references only
    assert "CF art. 369" in treatment.source
    # Other regimes keep the shared reader's question.
    assert read(text, "antreprenor") == shared


@pytest.mark.parametrize(
    "text",
    [
        "am transferat 20000 lei din contul de euro în contul de lei",
        "am schimbat 1000 EUR în lei",
        "retragere numerar 2000 lei",
    ],
)
def test_a_move_between_own_accounts_is_not_filed_and_not_asked(text: str) -> None:
    result = read(text)
    assert result.status == "unsure" and result.entries == ()
    assert result.question_ro == itpark.INTERNAL_REPLY[0]
    assert "nici venit din vânzări, nici plată" in result.question_ro
    assert "single tax does not change" in result.question_en
    assert read(text, "antreprenor") == read_message(text, TODAY, "MDL", "MDL")


def test_money_that_is_not_revenue_is_shown_and_added_nowhere() -> None:
    base = invoices(2026, {1: "150000"})
    loan = record(80, date(2026, 1, 9), "50000", itpark.CAT_OUTSIDE, description="împrumut")
    paid_back = record(81, date(2026, 2, 9), "20000", itpark.CAT_OUTSIDE, "expense", "rată")
    book, taxes = estimate([*base, loan, paid_back], profile())
    assert book.gross_income == D("150000.00") and book.expenses_total == 0
    assert (book.itp.outside, book.itp.outside_count) == (D("70000.00"), 2)
    assert taxes.itp_months[0].tax == D("10500.00")
    note = next(n for n in taxes.notes if n.code == "outside_not_added")
    assert "2 sume care nu sunt venit din vânzări" in note.text_ro and note.review
    journal = books.build_journal([*base, loan, paid_back], 2026)
    assert (journal.total_income, journal.total_expense) == (D("150000.00"), 0)
    row = next(r for r in journal.rows if r.record_id == "80")
    assert (row.income, row.expense) == (0, 0) and "50.000,00 lei" in row.explanation


def test_an_invoice_issued_is_described_as_an_invoice_not_as_a_receipt() -> None:
    shared = read_message("am facturat 5000 EUR către Acme", TODAY, "MDL", "MDL")
    assert shared.entries[0].description.startswith("Încasare")
    assert read("am facturat 5000 EUR către Acme").entries[0].description == "Factură Acme"
    assert read("factura 12 către Acme 5000 EUR").entries[0].description == "Factură 12 Acme"
    assert read("invoiced Acme 4000 USD").entries[0].description == "Factură Acme"
    records = [record(1, date(2026, 3, 2), "1000", description="Factură Acme")]
    journal = books.build_journal(records, 2026)
    assert journal.rows[0].explanation == (
        "[venit din vânzări (facturat) / sales revenue (invoiced)] Factură Acme"
    )
    heading = "Venit din vânzări, facturat (lei) / Sales revenue, invoiced (MDL)"
    assert journal.income_heading == heading
    assert "Serviciul Fiscal de Stat (SFS)" in journal.note_ro
    assert md_export.journal_columns(journal)[6] == heading
    assert "Încasări" not in " ".join(md_export.journal_columns(journal))
    paid = record(2, date(2026, 3, 9), "1000", itpark.CAT_RECEIPT, description="Încasare Acme")
    journal = books.build_journal([*records, paid], 2026)
    assert journal.rows[1].explanation.startswith("[încasare, factură deja trecută: nu se adună")
    # Other regimes keep "Încasări / Receipts".
    plain = books.build_journal([replace(records[0], category="md_venit")], 2026)
    assert md_export.journal_columns(plain) == md_export.JOURNAL_COLUMNS
    assert plain.income_heading == ""


def test_exports_use_the_revenue_heading_and_name_sfs() -> None:
    from openpyxl import load_workbook

    records = [
        record(1, date(2026, 3, 2), "1000", description="Factură Acme"),
        record(2, date(2026, 3, 9), "1000", itpark.CAT_RECEIPT, description="Încasare Acme"),
    ]
    prof = profile()
    book, taxes = estimate(records, prof)
    md = countries.get("MD")
    journal = md.build_journal(records, 2026)
    workbook = load_workbook(io.BytesIO(md.export_xlsx(journal, book, taxes, "Acme Soft SRL")))
    cells = [str(c) for row in workbook["Jurnal"].iter_rows(values_only=True) for c in row if c]
    assert "Venit din vânzări, facturat (lei) / Sales revenue, invoiced (MDL)" in cells
    assert "Încasări (lei) / Receipts (MDL)" not in cells
    assert any("Serviciul Fiscal de Stat (SFS)" in cell for cell in cells)
    csv_text = md.export_csv(journal, "Acme Soft SRL", taxes).decode("utf-8-sig")
    assert "Venit din vânzări, facturat (lei) / Sales revenue, invoiced (MDL)" in csv_text
    everything = " ".join(
        str(c) for sheet in workbook for row in sheet.iter_rows(values_only=True) for c in row if c
    )
    assert "art. 68" not in everything and "art. 68" not in csv_text
    assert "O înregistrare în valută" not in everything  # nothing converted here


def test_one_converted_record_is_worded_in_the_singular() -> None:
    one = record(
        1,
        date(2026, 12, 30),
        "100125",
        original_amount=D("5000"),
        original_currency="EUR",
        fx_rate=D("20.0250"),
    )
    _, taxes = estimate([one], profile())
    note = next(n for n in taxes.notes if n.code == "fx")
    assert note.text_ro.startswith("O înregistrare în valută a fost trecută în lei")
    assert note.text_en.startswith("1 foreign-currency record was converted")
    _, taxes = estimate([one, replace(one, id="2")], profile())
    note = next(n for n in taxes.notes if n.code == "fx")
    assert note.text_ro.startswith("2 înregistrări în valută au fost trecute")
    assert note.text_en.startswith("2 foreign-currency records were converted")


def test_the_regime_has_its_own_help_and_names_sfs_once_at_sign_up() -> None:
    texts = regimes.TEXTS_BY_REGIME["rezident_it_park"]
    for lang in (0, 1):
        help_text = texts["help"][lang]
        assert "/profil" not in help_text and "laptop" not in help_text
        for command in ("/registru", "/scadente", "/angajati", "/export"):
            assert command in help_text
        assert "SFS" in help_text and "IU17" in help_text
        assert "/registru" in texts["not_understood"][lang]
        assert "/scadente" in texts["not_understood"][lang]
    assert "am facturat 5000 EUR către Acme" in texts["help"][0]
    assert "hârtie" not in texts["not_understood"][0]
    row = next(r for r in regimes.REGIME_TABLE if r[0] == "rezident_it_park")
    assert "depune singură IU17 la Serviciul Fiscal de Stat (SFS)" in row[3]
    assert countries.get("RO").texts_by_regime is None


async def test_the_bot_answers_a_company_owner_in_the_regimes_own_words(bot) -> None:
    await sign_up(bot)
    assert "IU17 la Serviciul Fiscal de Stat (SFS)" in bot.telegram.last_text(ION)
    await bot.text(ION, "/ajutor")
    help_text = bot.telegram.last_text(ION)
    assert help_text.startswith("Scrie-mi o factură emisă") and "/profil" not in help_text
    assert help_text.count("/angajati –") == 1 and "laptop" not in help_text
    for question in ("cât am de plătit luna asta?", "când e termenul pentru IU17?"):
        response = await bot.text(ION, question)
        assert response.action == "not_an_entry"
        reply = bot.telegram.last_text(ION)
        assert "/registru" in reply and "/scadente" in reply and "hârtie" not in reply
    await bot.text(ION, "/limba en")
    await bot.text(ION, "how much tax do I owe this month?")
    assert "What is due for each month is in /registru" in bot.telegram.last_text(ION)
    await bot.text(ION, "/help")
    assert bot.telegram.last_text(ION).startswith("Text me an invoice issued")
    # Another Moldovan regime keeps the generic texts.
    await bot.text(VERA, "/start")
    await bot.tap(VERA, "ob:country:MD")
    await bot.tap(VERA, "ob:regime:antreprenor")
    await bot.text(VERA, "/ajutor")
    assert "/profil" in bot.telegram.last_text(VERA)
    await bot.text(VERA, "cât am de plătit luna asta?")
    assert "hârtie 45 lei bon" in bot.telegram.last_text(VERA)


async def test_no_romanian_citation_reaches_a_resident_and_nothing_is_asked(bot) -> None:
    await sign_up(bot, employees="1")
    await bot.text(ION, "am facturat 100000 lei către Acme")
    assert records_of(bot, ION)[-1].description == "Factură Acme"
    before = taxes_of(bot).total
    messages = (
        "am primit împrumut 50000 lei de la asociat",
        "am pus 5000 lei în contul firmei",
        "dobândă bancă 120 lei",
        "refund 100 EUR from AWS",
    )
    for message in messages:
        response = await bot.text(ION, message)
        assert response.action == "saved", message
        reply = bot.telegram.last_text(ION)
        assert "nu este venit din vânzări: notă, nu schimbă impozitul unic" in reply
        assert "art. 68" not in reply and "Norme metodologice" not in reply
        assert "⚠ de verificat" in reply and "CF art. 369" in reply
    for message in ("transfer între conturile proprii 10000 lei", "am schimbat 1000 EUR în lei"):
        response = await bot.text(ION, message)
        assert response.action == "not_an_entry"
        assert "N-am trecut nimic și impozitul unic nu se schimbă" in bot.telegram.last_text(ION)
    assert [r.category for r in records_of(bot, ION)] == ["md_itp_venit"] + ["md_itp_alt"] * 4
    assert taxes_of(bot).total == before == D("7000.00")
    await bot.text(ION, "/registru")
    text = bot.telegram.last_text(ION)
    assert "4 sume care nu sunt venit din vânzări" in text and "art. 68" not in text


# --- 7. the question on money received


async def test_money_received_can_be_answered_not_revenue(bot) -> None:
    await sign_up(bot, employees="0")
    response = await bot.text(ION, "am primit 3000 de la Ion")
    assert response.action == "question"
    labels = [b["text"] for b in bot.telegram.last_buttons(ION)]
    assert labels[2] == "Nu este venit (împrumut, bani proprii, restituire)" and len(labels) == 4
    pending = records_of(bot, ION)[-1]
    response = await bot.tap(ION, f"rc:{pending.seq}:c2")
    assert response.action == "saved"
    reply = bot.telegram.last_text(ION)
    assert "nu este venit din vânzări: notă, nu schimbă impozitul unic 3.000,00 lei" in reply
    assert "Mesajul nu spune moneda: am luat suma în lei (MDL)." in reply
    assert records_of(bot, ION)[-1].category == "md_itp_alt"
    assert taxes_of(bot).total == 0


def test_a_message_without_a_currency_says_lei_were_assumed() -> None:
    (entry,) = read("am primit 3000 de la Ion").entries
    treatment = books.classify_income(entry, profile())
    assert treatment.question_ro and itpark.CURRENCY_ASSUMED[0] in treatment.reply_notes_ro
    for answer in (itpark.ANSWER_NEW, itpark.ANSWER_PAID, itpark.ANSWER_OUTSIDE):
        answered = books.apply_answer(treatment, answer, profile=profile())
        assert answered.reply_notes_ro.count(itpark.CURRENCY_ASSUMED[0]) == 1
        assert itpark.CURRENCY_ASSUMED[1] in answered.reply_notes_en
    for text in (
        "am primit 3000 lei de la Ion",
        "received $300 from Ion",
        "factura 3 către Ion 20 EUR",
    ):
        (named,) = read(text).entries
        notes = books.classify_income(named, profile()).reply_notes_ro
        assert itpark.CURRENCY_ASSUMED[0] not in notes
    (paid,) = read("am plătit chiria 500").entries
    assert itpark.CURRENCY_ASSUMED[0] in books.classify(paid, profile()).reply_notes_ro


# --- fewer questions where the message settles it


def test_a_receipt_naming_an_invoice_already_recorded_needs_no_question() -> None:
    (entry,) = read("am încasat factura 12 de la Acme 5000 EUR").entries
    unknown = books.classify_income(entry, profile())
    assert unknown.question_ro  # invoice 12 is not in the journal: the one tap stays
    recorded = replace(profile(), documents=(("12", itpark.CAT_REVENUE),))
    treatment = books.classify_income(entry, recorded)
    assert treatment.category == itpark.CAT_RECEIPT and treatment.question_ro is None
    assert not treatment.choices
    assert "Factura 12 este deja trecută ca venit" in treatment.reply_notes_ro[0]
    # A receipt recorded under the same number is not an invoice: the question stays.
    only_receipt = replace(profile(), documents=(("12", itpark.CAT_RECEIPT),))
    assert books.classify_income(entry, only_receipt).question_ro
    # An invoice issued under a number already used is still an invoice.
    (again,) = read("factura 12 către Acme 5000 EUR").entries
    assert books.classify_income(again, recorded).category == itpark.CAT_REVENUE


async def test_the_bot_files_the_payment_of_a_recorded_invoice_without_asking(bot) -> None:
    await sign_up(bot, employees="1")
    await bot.text(ION, "factura 12 către Globex 100000 lei")
    for message in (
        "am încasat factura 12 de la Globex 100000 lei",
        "am primit plata pentru factura 12, 40000 lei",
    ):
        response = await bot.text(ION, message)
        assert response.action == "saved", message
        reply = bot.telegram.last_text(ION)
        assert "încasarea unei facturi deja trecute, nu schimbă impozitul" in reply
        assert "Factura 12 este deja trecută ca venit" in reply
    assert taxes_of(bot).total == D("7000.00")  # counted once
    # A bare receipt, and a receipt naming an invoice that was never recorded, still ask.
    for message in (
        "am primit 100000 lei de la Globex",
        "am încasat factura 99 de la Initech 500 lei",
    ):
        response = await bot.text(ION, message)
        assert response.action == "question", message
        await bot.tap(ION, f"rc:{records_of(bot, ION)[-1].seq}:no")
    assert user(bot, ION).regime == "rezident_it_park"


def test_money_from_someone_goes_to_the_one_tap_question_not_to_two() -> None:
    text = "avans de la Acme 2000 EUR"
    assert read_message(text, TODAY, "MDL", "MDL").ask == "direction"
    result = read(text)
    assert result.status == "entries" and result.entries[0].kind == "income"
    assert books.classify_income(result.entries[0], profile()).choices
    assert read(text, "antreprenor") == read_message(text, TODAY, "MDL", "MDL")
