"""Exports: the workbook opens with the right cells, the PDF holds the text, the CSV parses."""

import csv
import io
import shutil
import subprocess
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.pfa import export
from app.pfa.export import export_csv, export_pdf, export_xlsx, find_pdf_font
from app.pfa.register import build_fiscal_register, build_journal, estimate_taxes
from app.pfa.types import Profile, Record

D = Decimal
HOLDER = "Ștefan Țăranu PFA"
PROFILE = Profile(tax_year=2026)
RECORDS = [
    Record(
        "1",
        "income",
        date(2026, 1, 10),
        D("100000"),
        "bank",
        "factura",
        "F1",
        "Servicii IT",
        "Client SRL",
    ),
    Record(
        "2",
        "expense",
        date(2026, 2, 1),
        D("20000"),
        "bank",
        "factura",
        "A1",
        "Servicii contabilitate",
        category="contabilitate",
    ),
    Record(
        "3",
        "expense",
        date(2026, 3, 1),
        D("2000"),
        "cash",
        "bon",
        "B1",
        "Cină cu clientul",
        category="protocol",
        deductibility="limited",
        cap_key="protocol",
    ),
    Record(
        "4",
        "expense",
        date(2026, 3, 9),
        D("300.50"),
        "cash",
        "bon",
        "B2",
        "Cumpărături",
        category="alimente",
        deductibility="none",
        share=D("0"),
    ),
]


@pytest.fixture(scope="module")
def books():
    journal = build_journal(RECORDS, 2026)
    register = build_fiscal_register(RECORDS, PROFILE)
    return journal, register, estimate_taxes(register, PROFILE)


def _rows(sheet):
    return [[cell.value for cell in row] for row in sheet.iter_rows()]


def _find_row(rows, first_cell):
    return next(index for index, row in enumerate(rows) if row[0] == first_cell)


def test_xlsx_opens_with_three_sheets_and_the_official_layout(books):
    from openpyxl import load_workbook

    journal, register, taxes = books
    data = export_xlsx(journal, register, taxes, HOLDER)
    assert data[:2] == b"PK"
    book = load_workbook(io.BytesIO(data))
    assert book.sheetnames == ["Registru jurnal", "Registru evidență fiscală", "Estimare taxe"]

    # ---- journal
    sheet = book["Registru jurnal"]
    rows = _rows(sheet)
    assert rows[0][0] == "Registrul-jurnal de încasări și plăți (cod 14-1-1/b)"
    assert rows[1][0] == f"Titular: {HOLDER}"
    assert rows[2][0] == "Anul: 2026"
    assert rows[3][0] == "Nr. pagină: 1"
    # The journal records what was paid and received: it is not an estimate.
    assert not any(cell == export.ESTIMATE_NOTE for row in rows for cell in row)
    # OMFP 170/2015, anexa 3: two-level heading and the column numbers 0–7.
    head = _find_row(rows, "Nr. crt.")
    assert rows[head][:8] == [
        "Nr. crt.",
        "Data operațiunii de încasare/plată",
        "Documentul (fel, număr)",
        "Explicații",
        "Încasări",
        None,
        "Plăți",
        None,
    ]
    assert rows[head + 1][4:8] == ["Numerar", "Bancă", "Numerar", "Bancă"]
    assert rows[head + 2][:8] == ["0", "1", "2", "3", "4", "5", "6", "7"]
    merged = {str(cells) for cells in sheet.merged_cells.ranges}
    assert {f"E{head + 1}:F{head + 1}", f"G{head + 1}:H{head + 1}"} <= merged
    first = rows[head + 3]
    assert first[0] == 1
    assert first[1] in (date(2026, 1, 10), datetime(2026, 1, 10))
    assert first[2:4] == ["Factură F1", "Servicii IT – Client SRL"]
    assert first[4:8] == [0, 100000, 0, 0]
    # "Sumele înregistrate se totalizează lunar": a total row after each month.
    by_text = {row[3]: row for row in rows if row[3]}
    assert by_text["Total luna ianuarie"][4:8] == [0, 100000, 0, 0]
    assert by_text["Total luna februarie"][4:8] == [0, 0, 0, 20000]
    assert by_text["Total luna martie"][4:8] == [0, 0, 2300.5, 0]
    assert by_text["Total an"][4:8] == [0, 100000, 2300.5, 20000]
    assert [row[3] for row in rows[head + 3 : head + 11]] == [
        "Servicii IT – Client SRL",
        "Total luna ianuarie",
        "Servicii contabilitate",
        "Total luna februarie",
        "Cină cu clientul",
        "Cumpărături",
        "Total luna martie",
        "Total an",
    ]
    assert by_text["Cină cu clientul"][2] == "Bon fiscal B1"
    assert by_text["Cină cu clientul"][6] == 2000
    assert sheet.cell(row=head + 4, column=6).number_format == "#,##0.00"
    assert sheet.cell(row=head + 4, column=2).number_format == "DD.MM.YYYY"
    notes = " ".join(str(row[0]) for row in rows if row[0])
    assert "5 ani de la 1 iulie" in notes  # retention, OMF 1447/2023

    # ---- fiscal register
    sheet = book["Registru evidență fiscală"]
    rows = _rows(sheet)
    assert rows[0][0] == "Registrul de evidență fiscală"
    assert rows[1][0] == f"Titular: {HOLDER}"
    assert rows[4][0].startswith("Sursa de venit/categorie de venit")
    head = _find_row(rows, "Nr. crt.")
    assert rows[head][1] == (
        "Elemente de calcul pentru stabilirea venitului net anual/pierderii nete anuale"
    )
    assert rows[head][2] == "Valoare – lei –"
    by_label = {row[1]: row for row in rows if row[1]}
    assert by_label["Total venit brut"][2] == 100000
    assert by_label["Cheltuieli de protocol"][2] == 1600  # 2% × (100,000 − 20,000)
    assert by_label["Total cheltuieli deductibile"][2] == 21600
    assert by_label["Venit net anual"][2] == 78400
    assert "art. 68 alin. (5) lit. b)" in by_label["Cheltuieli de protocol"][3]
    assert "80.000,00" in by_label["Cheltuieli de protocol"][4]
    # Confirmed rule (Norme pct. 7 alin. (5) lit. b)): no "de verificat" mark.
    assert by_label["Servicii de contabilitate"][2] == 20000
    assert "pct. 7 alin. (5)" in by_label["Servicii de contabilitate"][3]
    # Non-deductible items are shown apart, not as register rows.
    info = _find_row(rows, "Informativ (nu se înscrie în registru)")
    assert info > head
    assert by_label["Alimente și cumpărături casnice"][2] == 300.5
    assert by_label["Alimente și cumpărături casnice"][0] is None
    for row in rows:
        for cell in row:
            assert not (isinstance(cell, str) and ("[C1]" in cell or "[C2]" in cell))

    # ---- tax estimate
    sheet = book["Estimare taxe"]
    rows = _rows(sheet)
    assert rows[1][0] == f"Titular: {HOLDER}"
    assert rows[3][0] == "Estimare, de verificat înainte de depunere."
    by_label = {row[1]: row for row in rows if row[1]}
    assert by_label["CAS (pensie)"][2] == 12150
    assert by_label["Venit net anual impozabil"][2] == 58410
    assert by_label["Impozit pe venit"][2] == 5841
    assert by_label["Total estimat de plată"][2] == 25831
    assert "12.150,00" in by_label["CAS (pensie)"][4]
    assert any(row[0] and "25 mai 2027" in str(row[0]) for row in rows)


def test_pdf_is_a_non_empty_pdf(books):
    data = export_pdf(*books, HOLDER)
    assert data[:5] == b"%PDF-"
    assert len(data) > 5000
    assert data.rstrip().endswith(b"%%EOF")


def test_pdf_text_has_the_holder_name_with_diacritics(books):
    if shutil.which("pdftotext") is None:
        pytest.skip("pdftotext is not installed")
    if find_pdf_font() is None:
        pytest.skip("no font with Romanian diacritics is installed")
    data = export_pdf(*books, HOLDER)
    text = subprocess.run(
        ["pdftotext", "-layout", "-", "-"], input=data, capture_output=True, check=True
    ).stdout.decode("utf-8")
    assert HOLDER in text
    assert "Registrul-jurnal de încasări și plăți" in text
    assert "Registrul de evidență fiscală" in text
    assert "Estimare, de verificat înainte de depunere." in text
    assert "Încasări" in text and "Plăți" in text
    assert "100.000,00" in text  # Romanian number format
    assert "78.400,00" in text and "25.831,00" in text
    assert "Anul: 2026" in text


def test_pdf_falls_back_to_plain_letters_without_a_font(books, monkeypatch):
    monkeypatch.setattr(export, "find_pdf_font", lambda: None)
    data = export_pdf(*books, "Ștefan <Țăranu> & Fiii")
    assert data[:5] == b"%PDF-"
    if shutil.which("pdftotext") is None:
        return
    text = subprocess.run(
        ["pdftotext", "-layout", "-", "-"], input=data, capture_output=True, check=True
    ).stdout.decode("utf-8")
    assert "Stefan <Taranu> & Fiii" in text
    assert "Registrul de evidenta fiscala" in text


def test_font_lookup_honours_the_environment_variable(tmp_path, monkeypatch):
    (tmp_path / "DejaVuSans.ttf").write_bytes(b"x")
    monkeypatch.setenv("PFA_PDF_FONT_DIR", str(tmp_path))
    regular, bold = find_pdf_font()
    assert regular == tmp_path / "DejaVuSans.ttf"
    assert bold == regular  # no bold file there: the regular one is used


def test_csv_of_the_journal(books):
    journal = books[0]
    data = export_csv(journal)
    assert data.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))
    assert tuple(rows[0]) == journal.columns
    assert rows[1] == [
        "1",
        "10.01.2026",
        "Factură F1",
        "Servicii IT – Client SRL",
        "0,00",
        "100000,00",
        "0,00",
        "0,00",
    ]
    assert rows[2] == ["", "", "", "Total luna ianuarie", "0,00", "100000,00", "0,00", "0,00"]
    assert rows[-2] == ["", "", "", "Total luna martie", "0,00", "0,00", "2300,50", "0,00"]
    assert rows[-1] == ["", "", "", "Total an", "0,00", "100000,00", "2300,50", "20000,00"]
    # Header, the records, one total per month with records, the year total.
    assert len(rows) == 1 + len(journal.rows) + 3 + 1


def _flagged_books():
    records = [
        *RECORDS,
        Record(
            "5",
            "expense",
            date(2026, 4, 1),
            D("700"),
            "bank",
            "factura",
            "O1",
            "Diverse pentru activitate",
            category="alte_cheltuieli",
        ),
        Record(
            "6",
            "expense",
            date(2026, 4, 2),
            D("1500"),
            "bank",
            "factura",
            "H1",
            "Abonament medical",
            category="sanatate_voluntara",
            deductibility="limited",
            cap_key="sanatate",
        ),
        Record("7", "expense", date(2026, 4, 3), D("40"), "cash", None, None, "Diverse"),
    ]
    journal = build_journal(records, 2026)
    register = build_fiscal_register(records, PROFILE)
    return journal, register, estimate_taxes(register, PROFILE)


def test_exports_list_per_flagged_rule_the_deductible_amount_that_depends_on_it():
    from openpyxl import load_workbook

    journal, register, taxes = _flagged_books()
    book = load_workbook(io.BytesIO(export_xlsx(journal, register, taxes, HOLDER)))
    cells = [row[0] for row in _rows(book["Registru evidență fiscală"]) if row[0]]
    start = cells.index("Deduceri care depind de reguli de verificat")
    assert cells[start + 1].startswith(
        "• Alte cheltuieli pentru activitate: 700,00 lei – Cod fiscal"
    )
    # The euro cap is shown as not yet computable, not silently dropped.
    assert any("Plafoane în euro necalculabile încă" in str(cell) for cell in cells)
    assert any("1.500,00 lei" in str(cell) for cell in cells)
    # A journal row without a document is marked and counted in the notes.
    journal_rows = _rows(book["Registru jurnal"])
    assert any(row[2] == "Document nespecificat" for row in journal_rows)
    assert any("document justificativ" in str(row[0]) for row in journal_rows if row[0])


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext not installed")
def test_pdf_has_monthly_totals_and_the_review_list(tmp_path):
    journal, register, taxes = _flagged_books()
    path = tmp_path / "registre.pdf"
    path.write_bytes(export_pdf(journal, register, taxes, HOLDER))
    text = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True
    ).stdout
    for wanted in ("Total luna ianuarie", "Total luna aprilie", "Total an", "Nr. pagină"):
        assert wanted in text
    assert "Deduceri care depind de reguli de verificat" in text
    first_page = text.split("\f")[0]
    assert "Estimare, de verificat" not in first_page  # the journal is not an estimate


def test_exports_work_for_an_empty_year():
    journal = build_journal([], 2026)
    register = build_fiscal_register([], PROFILE)
    taxes = estimate_taxes(register, PROFILE)
    assert export_xlsx(journal, register, taxes, HOLDER)[:2] == b"PK"
    assert export_pdf(journal, register, taxes, HOLDER)[:5] == b"%PDF-"
    assert export_csv(journal).count(b"\r\n") == 2
