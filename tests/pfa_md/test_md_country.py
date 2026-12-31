"""Moldova in the country registry, its exports, and the two countries never mixing."""

import io
import re
from datetime import date
from decimal import Decimal

import pytest

from app.pfa import countries
from app.pfa.md import books
from app.pfa.md import export as md_export
from app.pfa.types import Entry, Profile, Record

D = Decimal
REGIMES = ["antreprenor", "activ_indep", "patenta", "ii", "cet18", "rezident_it_park"]


def records(year: int = 2026) -> list[Record]:
    return [
        Record(
            id="1",
            kind="income",
            date=date(year, 3, 1),
            amount=D("10012.50"),
            payment="bank",
            doc_type="factura",
            doc_number="7",
            description="design",
            counterparty="Acme",
            original_amount=D(500),
            original_currency="EUR",
            fx_rate=D("20.0250"),
        ),
        Record(
            id="2",
            kind="income",
            date=date(year, 6, 9),
            amount=D(290000),
            payment="cash",
            doc_type="chitanta",
            doc_number="3",
            description="consultanță",
            counterparty="Studio SRL",
        ),
        Record(
            id="3",
            kind="expense",
            date=date(year, 6, 10),
            amount=D("250.50"),
            payment="cash",
            doc_type="bon",
            doc_number="",
            description="internet",
            counterparty="Moldtelecom",
            deductibility="none",
            share=D(0),
            category=books.CAT_NOTED,
        ),
    ]


def built(regime: str, year: int = 2026):
    md = countries.get("MD")
    profile = Profile(tax_year=year, country="MD", regime=regime)
    book = md.build_fiscal_register(records(year), profile)
    return md, md.build_journal(records(year), year), book, md.estimate_taxes(book, profile)


def test_moldova_is_registered_beside_romania() -> None:
    assert countries.codes() == ("RO", "MD")
    md = countries.get("MD")
    assert (md.book_currency, md.lei_means, md.fx_base) == ("MDL", "MDL", "MDL")
    assert [r.key for r in md.regimes] == REGIMES
    assert all(
        len(r.key) <= 16 and r.label_ro and r.label_en and r.note_ro and r.note_en
        for r in md.regimes
    )
    assert md.onboarding == ("regime",)
    assert md.onboarding_by_regime == {
        "patenta": ("pensioner",),
        "activ_indep": ("pensioner",),
        "cet18": ("insured", "exemption"),
        "rezident_it_park": ("employees",),
    }
    assert md.income_first == (
        "antreprenor",
        "activ_indep",
        "patenta",
        "cet18",
        "rezident_it_park",
    )
    assert countries.get("RO").income_first == ()
    assert md.currency_label("ro") == "lei" and md.currency_label("en") == "MDL"
    assert "nu sfat" in md.regime_help_ro and "not advice" in md.regime_help_en
    assert "UNCONFIRMED" not in md.fx_note_ro and "⚠ de verificat" in md.fx_note_ro
    assert md.deadlines_text is not None and md.parse_share is None
    assert getattr(md, "fx_day", None) is None  # the conversion day is not confirmed


def test_the_two_countries_share_no_rules_currency_or_texts() -> None:
    ro, md = countries.get("RO"), countries.get("MD")
    assert ro.book_currency == "RON" and md.book_currency == "MDL"
    assert not {r.key for r in ro.regimes} & {r.key for r in md.regimes}
    for name in (
        "classify",
        "apply_answer",
        "build_journal",
        "build_fiscal_register",
        "estimate_taxes",
        "export_xlsx",
        "export_pdf",
        "export_csv",
        "year_summary_text",
        "deadlines_text",
    ):
        ro_fn, md_fn = getattr(ro, name), getattr(md, name)
        assert ro_fn is not md_fn
        assert md_fn.__module__.startswith("app.pfa.md."), name
        assert not ro_fn.__module__.startswith("app.pfa.md"), name
    entry = Entry(kind="expense", amount=D(300), description="curent", doc_type="factura")
    ro_treatment = ro.classify(entry, Profile(tax_year=2026))
    md_treatment = md.classify(entry, Profile(tax_year=2026, country="MD", regime="antreprenor"))
    assert md_treatment.category.startswith("md_") and md_treatment.question_ro is None
    assert not ro_treatment.category.startswith("md_")
    assert "69^" in md_treatment.source and "69^" not in ro_treatment.source
    assert "[" not in md_treatment.source  # the reference only, no confidence tag
    _, _, book, taxes = built("antreprenor")
    text = md.year_summary_text(book, taxes, "ro")
    for romanian_only in ("CASS", "D212", "Declarația unică", "ANAF", "RON"):
        assert romanian_only not in text
    assert "Moldova" in text and (book.currency, taxes.currency) == ("MDL", "MDL")


@pytest.mark.parametrize("regime", [*REGIMES, "unknown"])
def test_xlsx_has_journal_estimate_and_rules_with_references(regime: str) -> None:
    from openpyxl import load_workbook

    md, journal, book, taxes = built(regime)
    workbook = load_workbook(io.BytesIO(md.export_xlsx(journal, book, taxes, "Ion Rusu")))
    assert workbook.sheetnames == ["Jurnal", "Estimare", "Reguli"]

    def cells(name: str) -> list[tuple]:
        return [row for row in workbook[name].iter_rows(values_only=True)]

    journal_rows = cells("Jurnal")
    flat = " ".join(str(c) for row in journal_rows for c in row if c is not None)
    assert "Ion Rusu" in flat and "nu formular oficial" in flat and "not an official form" in flat
    assert "Data / Date" in flat and "Partener / Counterparty" in flat
    assert "Acme" in flat and "500.00 EUR × 20.025" in flat and "numerar / cash" in flat
    total = next(row for row in journal_rows if row[4] == "Total")
    assert (D(str(total[6])), D(str(total[7]))) == (D("300012.50"), D("250.50"))
    estimate = cells("Estimare")
    by_label = {row[0]: row for row in estimate if row[0]}
    for figure in taxes.figures:
        row = by_label[figure.label_ro]
        assert row[1] == figure.label_en and row[3] == figure.legal_ref
        assert row[4] == (md_export.sources_words(figure.confidence) or None)
        assert row[4] not in ("C1", "C2", "UNCONFIRMED")
        assert (row[5] == "de verificat / to be checked") is figure.needs_review
        if figure.amount is None:
            assert "necalculat" in row[2]
        else:
            assert D(str(row[2])).quantize(D("0.01")) == figure.amount.quantize(D("0.01"))
    rules_text = " ".join(str(c) for row in cells("Reguli") for c in row if c is not None)
    if regime == "rezident_it_park":
        # A company: its own conversion rule, not the one for an individual's receipts.
        assert "SNC „Diferențe de curs valutar și de sumă”" in rules_text
        assert "CF art. 21 alin. (4)" not in rules_text
        assert "neconfirmat / not confirmed" in rules_text
    elif regime != "unknown":
        assert "CF art. 21 alin. (4)" in rules_text
        assert "neconfirmat / not confirmed" in rules_text
    # Internal confidence tags never reach an export; a partial total names what it omits.
    everything = " ".join(
        str(c) for name in workbook.sheetnames for row in cells(name) for c in row if c is not None
    )
    for tag in ("[C1]", "[C2]", "UNCONFIRMED"):
        assert tag not in everything
    assert not re.search(r"\bC[12]\b", everything)
    if taxes.total_partial and taxes.missing_ro:
        assert f"(parțial: fără {taxes.missing_ro[0]}" in everything
        assert f"(partial: without {taxes.missing_en[0]}" in everything
    assert "casei de marcat" not in everything and "casă de marcat" not in everything


def test_pdf_and_csv_exports() -> None:
    md, journal, book, taxes = built("antreprenor")
    pdf = md.export_pdf(journal, book, taxes, "Ion Rusu")
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000
    csv_text = md.export_csv(journal, "Ion Rusu").decode("utf-8-sig")
    lines = csv_text.strip().split("\r\n")
    assert lines[0].startswith("Nr. / No.;Data / Date;Document / Document")
    assert lines[1].split(";")[:4] == ["1", "01.03.2026", "factură 7", "Acme"]
    assert lines[1].split(";")[6:] == ["10012,50", "0,00", "500.00 EUR × 20.025"]
    assert lines[-1].split(";")[4:8] == ["Total", "", "300012,50", "250,50"]
    assert md_export.export_csv(books.build_journal([], 2026)).decode("utf-8-sig").count("\n") == 2


def test_2027_export_marks_unknown_figures_instead_of_reusing_2026() -> None:
    from openpyxl import load_workbook

    md, journal, book, taxes = built("activ_indep", 2027)
    workbook = load_workbook(io.BytesIO(md.export_xlsx(journal, book, taxes, "Ion Rusu")))
    text = " ".join(
        str(c)
        for name in workbook.sheetnames
        for row in workbook[name].iter_rows(values_only=True)
        for c in row
        if c is not None
    )
    assert "necalculat: cifră neconfirmată" in text and "neconfirmat / not confirmed" in text
    assert "(parțial: fără impozitul (cotă neconfirmată)" in text and "3.000,00" not in text
    assert "UNCONFIRMED" not in text


def test_romanian_deadlines_come_from_the_romanian_rule_data() -> None:
    ro = countries.get("RO")
    text = ro.deadlines_text([], Profile(tax_year=2026), date(2026, 12, 31), "ro")
    assert "25 mai 2027" in text and "D212" in text and "România" in text
    assert "MDL" not in text and "CET18" not in text
    assert "25 May 2027" in ro.deadlines_text([], Profile(tax_year=2026), date(2026, 12, 31), "en")
    # After the date, and with no rule data for the next year, nothing is invented.
    late = ro.deadlines_text([], Profile(tax_year=2027), date(2027, 6, 1), "ro")
    assert "Nu am termene" in late
