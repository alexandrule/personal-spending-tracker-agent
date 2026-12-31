"""Excel, PDF and CSV exports of the registers and the tax estimate.

Excel needs ``openpyxl`` and PDF needs ``reportlab``; both are imported only when
used, so the CSV export works with the standard library alone.

The PDF needs a font with Romanian diacritics. No font is bundled: DejaVu Sans is
looked up in the usual system folders (Debian/Ubuntu package ``fonts-dejavu-core``),
or in the folder named by the ``PFA_PDF_FONT_DIR`` environment variable. Without
such a font the PDF is still produced, with diacritics replaced by plain letters.
"""

import csv
import io
import os
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

from app.pfa.register import FiscalRegister, Flag, Journal, RegisterLine, TaxEstimate
from app.pfa.rules_money import fmt_date_long, fmt_date_ro, fmt_plain_ro, fmt_ro, month_name_ro

ESTIMATE_NOTE = "Estimare, de verificat înainte de depunere."
ESTIMATE_NOTE_EN = "An estimate: check before filing."
SHEET_JOURNAL = "Registru jurnal"
SHEET_REGISTER = "Registru evidență fiscală"
SHEET_TAXES = "Estimare taxe"
XLSX_MONEY_FORMAT = "#,##0.00"  # shown as 1.234,56 by Excel with Romanian regional settings
XLSX_DATE_FORMAT = "DD.MM.YYYY"

FONT_DIRS = (
    "/usr/share/fonts/truetype/dejavu",
    "/usr/share/fonts/dejavu",
    "/usr/share/fonts/dejavu-sans-fonts",
    "/usr/share/fonts/TTF",
    "/usr/share/fonts/truetype/ttf-dejavu",
    "/usr/local/share/fonts",
    "/Library/Fonts",
    str(Path.home() / ".fonts"),
    str(Path.home() / ".local/share/fonts"),
)
# (regular, bold) file names of fonts that have ă â î ș ț, in order of preference.
FONT_FILES = (
    ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
    ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
    ("NotoSans-Regular.ttf", "NotoSans-Bold.ttf"),
    ("FreeSans.ttf", "FreeSansBold.ttf"),
)
EXTRA_FONT_DIRS = (
    "/usr/share/fonts/truetype/liberation",
    "/usr/share/fonts/truetype/noto",
    "/usr/share/fonts/truetype/freefont",
)
_ASCII = str.maketrans(
    "ăâîșțĂÂÎȘȚşţŞŢ–—−«»„”×÷≥≤",
    'aaistAAISTstST---""""x/><',
)


def find_pdf_font() -> tuple[Path, Path] | None:
    """Regular and bold files of a font with Romanian diacritics, or None."""
    dirs = []
    if os.environ.get("PFA_PDF_FONT_DIR"):
        dirs.append(os.environ["PFA_PDF_FONT_DIR"])
    dirs.extend(FONT_DIRS)
    dirs.extend(EXTRA_FONT_DIRS)
    for regular, bold in FONT_FILES:
        for folder in dirs:
            regular_path = Path(folder) / regular
            if regular_path.is_file():
                bold_path = Path(folder) / bold
                return regular_path, bold_path if bold_path.is_file() else regular_path
    return None


def _money(value: Decimal) -> str:
    return fmt_ro(value)


NO_HOLDER = "(nume nesetat – trimite /nume Prenume Nume)"
REVIEW_HEADING = "Deduceri care depind de reguli de verificat"
YEAR_TOTAL = "Total an"


def _holder(holder_name: str) -> str:
    return (holder_name or "").strip() or NO_HOLDER


def _header_lines(title: str, holder_name: str, year: int) -> list[str]:
    return [title, f"Titular: {_holder(holder_name)}", f"Anul: {year}", ESTIMATE_NOTE]


def _journal_header_lines(journal: Journal, holder_name: str) -> list[str]:
    """The journal is a record of what was paid and received, not an estimate."""
    lines = [
        f"{journal.title} (cod {journal.code})",
        f"Titular: {_holder(holder_name)}",
        f"Anul: {journal.year}",
    ]
    if journal.page_label:
        lines.append(f"{journal.page_label}: 1")
    return lines


def _journal_head(journal: Journal) -> tuple[list[str], list[tuple[str, int, int]], list[str]]:
    """Two-level heading of the journal: plain columns, groups (name, first, last), sub-names."""
    plain: list[str] = []
    groups: list[tuple[str, int, int]] = []
    subs: list[str] = []
    for index, name in enumerate(journal.columns):
        group, sep, sub = name.partition(" – ")
        if not sep:
            plain.append(name)
            continue
        subs.append(sub)
        if groups and groups[-1][0] == group:
            groups[-1] = (group, groups[-1][1], index)
        else:
            groups.append((group, index, index))
    return plain, groups, subs


def _month_label(journal: Journal, month: int) -> str:
    return f"{journal.monthly_total_label} {month_name_ro(month)}"


def _journal_notes(journal: Journal) -> list[str]:
    notes = [journal.note_ro] if journal.note_ro else []
    if journal.missing_documents:
        notes.append(
            f"{journal.missing_documents} rânduri au «Document nespecificat»: fiecare "
            "operațiune se înregistrează pe baza unui document justificativ; completează "
            "felul și numărul documentului."
        )
    return notes


def _review_texts(register: FiscalRegister) -> list[str]:
    """Per flagged rule, the deductible amount that depends on it."""
    return [
        f"{item.label_ro}: {fmt_ro(item.amount)} lei – {item.legal_ref}."
        + (f" {item.why_ro}" if item.why_ro else "")
        for item in register.review_amounts
    ]


def _pending_texts(register: FiscalRegister) -> list[str]:
    if register.pending_caps <= 0:
        return []
    text = (
        "Plafoane în euro necalculabile încă (cursul mediu anual BNR nu este publicat): "
        f"{fmt_ro(register.pending_caps)} lei nu au fost deduși și așteaptă cursul."
    )
    return [text]


def _split_lines(register: FiscalRegister) -> tuple[list[RegisterLine], list[RegisterLine]]:
    official = [line for line in register.lines if line.official]
    info = [line for line in register.lines if not line.official]
    return official, info


def _flag_texts(flags: Sequence[Flag]) -> list[str]:
    return [flag.text_ro for flag in flags]


# --------------------------------------------------------------------------- CSV


def export_csv(journal: Journal, holder_name: str = "") -> bytes:
    """The journal as CSV (UTF-8 with BOM, ``;`` separator, Romanian decimal comma)."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(journal.columns)
    for month, rows, totals in journal.rows_by_month():
        for row in rows:
            writer.writerow(
                [
                    row.number,
                    fmt_date_ro(row.date),
                    row.document,
                    row.explanation,
                    fmt_plain_ro(row.receipts_cash),
                    fmt_plain_ro(row.receipts_bank),
                    fmt_plain_ro(row.payments_cash),
                    fmt_plain_ro(row.payments_bank),
                ]
            )
        # "Sumele înregistrate se totalizează lunar" (OMFP 170/2015).
        writer.writerow(
            [
                "",
                "",
                "",
                _month_label(journal, month),
                *(fmt_plain_ro(v) for v in totals.as_cells()),
            ]
        )
    writer.writerow(["", "", "", YEAR_TOTAL, *(fmt_plain_ro(v) for v in journal.totals.as_cells())])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


# --------------------------------------------------------------------------- Excel


def export_xlsx(
    journal: Journal, register: FiscalRegister, taxes: TaxEstimate, holder_name: str
) -> bytes:
    """One workbook: the journal, the fiscal register and the tax estimate steps."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    bold = Font(bold=True)
    title_font = Font(bold=True, size=13)
    note_font = Font(italic=True, color="9C5700")
    head_fill = PatternFill("solid", fgColor="E7E6E6")
    thin = Side(style="thin", color="999999")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    def header(sheet, title: str, extra: Sequence[str] = ()) -> int:
        lines = _header_lines(title, holder_name, register.year)
        for index, text in enumerate([*lines, *extra], start=1):
            cell = sheet.cell(row=index, column=1, value=text)
            cell.font = title_font if index == 1 else (note_font if text == ESTIMATE_NOTE else bold)
        return len(lines) + len(extra) + 2

    def table_head(sheet, row: int, names: Sequence[str]) -> None:
        for column, name in enumerate(names, start=1):
            cell = sheet.cell(row=row, column=column, value=name)
            cell.font = bold
            cell.fill = head_fill
            cell.border = border
            cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")

    def widths(sheet, sizes: Sequence[int]) -> None:
        for column, size in enumerate(sizes, start=1):
            sheet.column_dimensions[get_column_letter(column)].width = size

    def money_cell(sheet, row: int, column: int, value: Decimal, strong: bool = False) -> None:
        cell = sheet.cell(row=row, column=column, value=value)
        cell.number_format = XLSX_MONEY_FORMAT
        cell.border = border
        if strong:
            cell.font = bold

    def text_cell(sheet, row: int, column: int, value, strong: bool = False) -> None:
        cell = sheet.cell(row=row, column=column, value=value)
        cell.alignment = wrap
        cell.border = border
        if strong:
            cell.font = bold

    def notes_block(sheet, row: int, heading: str, texts: Sequence[str]) -> int:
        if not texts:
            return row
        sheet.cell(row=row, column=1, value=heading).font = bold
        for offset, text in enumerate(texts, start=1):
            sheet.cell(row=row + offset, column=1, value=f"• {text}")
        return row + len(texts) + 2

    book = Workbook()

    # ---- sheet 1: journal
    sheet = book.active
    sheet.title = SHEET_JOURNAL
    journal_lines = _journal_header_lines(journal, holder_name)
    for index, text in enumerate(journal_lines, start=1):
        sheet.cell(row=index, column=1, value=text).font = title_font if index == 1 else bold
    start = len(journal_lines) + 2
    # Two-level heading as in the official model: "Încasări" and "Plăți", each with
    # "Numerar" and "Bancă"; then the official column numbers 0–7.
    plain, groups, subs = _journal_head(journal)
    table_head(sheet, start, [*plain, *[""] * len(subs)])
    table_head(sheet, start + 1, [*[""] * len(plain), *subs])
    for column in range(1, len(plain) + 1):
        sheet.merge_cells(
            start_row=start, start_column=column, end_row=start + 1, end_column=column
        )
    for name, first, last in groups:
        sheet.cell(row=start, column=first + 1, value=name)
        sheet.merge_cells(
            start_row=start, start_column=first + 1, end_row=start, end_column=last + 1
        )
    head_rows = 2
    if journal.column_numbers:
        table_head(sheet, start + 2, journal.column_numbers)
        head_rows = 3
    row_index = start + head_rows - 1
    for month, month_rows, month_totals in journal.rows_by_month():
        for row in month_rows:
            row_index += 1
            text_cell(sheet, row_index, 1, row.number)
            date_cell = sheet.cell(row=row_index, column=2, value=row.date)
            date_cell.number_format = XLSX_DATE_FORMAT
            date_cell.border = border
            text_cell(sheet, row_index, 3, row.document)
            text_cell(sheet, row_index, 4, row.explanation)
            for column, value in enumerate(
                (row.receipts_cash, row.receipts_bank, row.payments_cash, row.payments_bank),
                start=5,
            ):
                money_cell(sheet, row_index, column, value)
        # "Sumele înregistrate se totalizează lunar" (OMFP 170/2015).
        row_index += 1
        text_cell(sheet, row_index, 4, _month_label(journal, month), strong=True)
        for column, value in enumerate(month_totals.as_cells(), start=5):
            money_cell(sheet, row_index, column, value, strong=True)
    row_index += 1
    text_cell(sheet, row_index, 4, YEAR_TOTAL, strong=True)
    for column, value in enumerate(journal.totals.as_cells(), start=5):
        money_cell(sheet, row_index, column, value, strong=True)
    notes_block(sheet, row_index + 2, "Note", _journal_notes(journal))
    widths(sheet, (8, 14, 24, 46, 16, 16, 16, 16))
    sheet.freeze_panes = sheet.cell(row=start + head_rows, column=1)

    # ---- sheet 2: fiscal register
    sheet = book.create_sheet(SHEET_REGISTER)
    start = header(sheet, register.title, [f"{register.header_line}: {register.source_of_income}"])
    table_head(sheet, start, [*register.columns, "Temei legal", "Mod de calcul"])
    official, info = _split_lines(register)
    row_index = start
    for number, line in enumerate(official, start=1):
        row_index += 1
        text_cell(sheet, row_index, 1, number)
        label = line.label_ro + (" (de verificat)" if line.needs_review else "")
        text_cell(sheet, row_index, 2, label, strong=line.is_total)
        money_cell(sheet, row_index, 3, line.amount, strong=line.is_total)
        text_cell(sheet, row_index, 4, line.legal_ref)
        text_cell(sheet, row_index, 5, line.how_ro)
    row_index += 2
    if info:
        sheet.cell(
            row=row_index, column=1, value="Informativ (nu se înscrie în registru)"
        ).font = bold
        for line in info:
            row_index += 1
            text_cell(sheet, row_index, 2, line.label_ro, strong=line.is_total)
            money_cell(sheet, row_index, 3, line.amount, strong=line.is_total)
            text_cell(sheet, row_index, 4, line.legal_ref)
            text_cell(sheet, row_index, 5, line.how_ro)
        row_index += 2
    row_index = notes_block(sheet, row_index, REVIEW_HEADING, _review_texts(register))
    row_index = notes_block(
        sheet,
        row_index,
        "De verificat",
        [*_pending_texts(register), *_flag_texts(register.flags)],
    )
    notes_block(sheet, row_index, "Note", [register.note_ro] if register.note_ro else [])
    widths(sheet, (8, 58, 16, 36, 90))

    # ---- sheet 3: tax estimate
    sheet = book.create_sheet(SHEET_TAXES)
    start = header(sheet, f"Estimare impozit și contribuții pentru veniturile din {taxes.year}")
    tax_columns = ["Nr. crt.", "Element", "Valoare – lei –", "Temei legal", "Calcul"]
    table_head(sheet, start, tax_columns)
    row_index = start
    for number, step in enumerate(taxes.steps, start=1):
        row_index += 1
        strong = step.key in ("total", "income_tax", "cas", "cass_on_income")
        text_cell(sheet, row_index, 1, number)
        text_cell(sheet, row_index, 2, step.label_ro, strong=strong)
        money_cell(sheet, row_index, 3, step.amount, strong=strong)
        text_cell(sheet, row_index, 4, step.legal_ref)
        text_cell(sheet, row_index, 5, step.how_ro)
    row_index += 2
    if taxes.deadline is not None:
        sheet.cell(
            row=row_index,
            column=1,
            value=f"Termen Declarația unică (D212): {fmt_date_long(taxes.deadline)}",
        ).font = bold
        row_index += 2
    notes_block(sheet, row_index, "De verificat", _flag_texts(taxes.flags))
    widths(sheet, (8, 40, 16, 36, 100))

    for sheet in book.worksheets:
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
    book.properties.title = f"Registre {register.year} – {holder_name}"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


# --------------------------------------------------------------------------- PDF


def export_pdf(
    journal: Journal, register: FiscalRegister, taxes: TaxEstimate, holder_name: str
) -> bytes:
    """One PDF: the journal, the fiscal register and the tax estimate steps."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    found = find_pdf_font()
    if found is not None:
        regular, bold = "PfaSans", "PfaSans-Bold"
        if regular not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(regular, str(found[0])))
            pdfmetrics.registerFont(TTFont(bold, str(found[1])))

        def text(value: object) -> str:
            return escape(str(value))
    else:  # built-in fonts have no ș/ț: write plain letters rather than black boxes
        regular, bold = "Helvetica", "Helvetica-Bold"

        def text(value: object) -> str:
            return escape(str(value).translate(_ASCII))

    base = ParagraphStyle("base", fontName=regular, fontSize=8, leading=10)
    cell = ParagraphStyle("cell", parent=base, fontSize=7.5, leading=9.5)
    cell_bold = ParagraphStyle("cell_bold", parent=cell, fontName=bold)
    number = ParagraphStyle("number", parent=cell, alignment=TA_RIGHT)
    number_bold = ParagraphStyle("number_bold", parent=number, fontName=bold)
    title = ParagraphStyle("title", parent=base, fontName=bold, fontSize=13, leading=16)
    strong = ParagraphStyle("strong", parent=base, fontName=bold, fontSize=9, leading=12)
    note = ParagraphStyle(
        "note", parent=base, fontSize=8, leading=10, textColor=colors.HexColor("#9C5700")
    )

    def p(value: object, style: ParagraphStyle = cell) -> Paragraph:
        return Paragraph(text(value), style)

    def heading(name: str, year: int, extra: Sequence[str] = (), estimate: bool = True) -> list:
        items = [
            p(name, title),
            p(f"Titular: {_holder(holder_name)}", strong),
            p(f"Anul: {year}", strong),
            *(p(line, base) for line in extra),
            *([p(ESTIMATE_NOTE, note)] if estimate else []),
            Spacer(1, 4 * mm),
        ]
        return items

    grid = TableStyle(
        [
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E7E6E6")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]
    )

    def table(rows: list, col_widths: Sequence[float]) -> Table:
        built = Table(rows, colWidths=[w * mm for w in col_widths], repeatRows=1)
        built.setStyle(grid)
        return built

    def bullet_list(name: str, texts: Sequence[str]) -> list:
        if not texts:
            return []
        return [Spacer(1, 4 * mm), p(name, strong), *(p(f"• {item}", base) for item in texts)]

    story: list = []

    # ---- journal
    story += heading(
        f"{journal.title} (cod {journal.code})",
        journal.year,
        [f"{journal.page_label} ......"] if journal.page_label else [],
        estimate=False,  # the journal records what was paid and received: not an estimate
    )
    plain, groups, subs = _journal_head(journal)
    top = [p(name, cell_bold) for name in plain] + [p("", cell_bold) for _ in subs]
    for name, first, _ in groups:
        top[first] = p(name, cell_bold)
    rows = [top, [p("", cell_bold) for _ in plain] + [p(sub, cell_bold) for sub in subs]]
    spans = [("SPAN", (column, 0), (column, 1)) for column in range(len(plain))]
    spans += [("SPAN", (first, 0), (last, 0)) for _, first, last in groups]
    if journal.column_numbers:
        rows.append([p(value, cell_bold) for value in journal.column_numbers])
    head_rows = len(rows)
    for month, month_rows, month_totals in journal.rows_by_month():
        for row in month_rows:
            rows.append(
                [
                    p(row.number),
                    p(fmt_date_ro(row.date)),
                    p(row.document),
                    p(row.explanation),
                    p(_money(row.receipts_cash), number),
                    p(_money(row.receipts_bank), number),
                    p(_money(row.payments_cash), number),
                    p(_money(row.payments_bank), number),
                ]
            )
        rows.append(
            [p(""), p(""), p(""), p(_month_label(journal, month), cell_bold)]
            + [p(_money(value), number_bold) for value in month_totals.as_cells()]
        )
    rows.append(
        [p(""), p(""), p(""), p(YEAR_TOTAL, cell_bold)]
        + [p(_money(value), number_bold) for value in journal.totals.as_cells()]
    )
    journal_table = Table(
        rows, colWidths=[w * mm for w in (12, 22, 38, 93, 26, 26, 26, 26)], repeatRows=head_rows
    )
    journal_table.setStyle(grid)
    journal_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, head_rows - 1), colors.HexColor("#E7E6E6")),
                ("ALIGN", (0, 0), (-1, head_rows - 1), "CENTER"),
                *spans,
            ]
        )
    )
    story.append(journal_table)
    story += bullet_list("Note", _journal_notes(journal))
    story.append(PageBreak())

    # ---- fiscal register
    story += heading(
        register.title, register.year, [f"{register.header_line}: {register.source_of_income}"]
    )
    official, info = _split_lines(register)
    rows = [[p(name, cell_bold) for name in (*register.columns, "Temei legal", "Mod de calcul")]]
    for index, line in enumerate(official, start=1):
        label = line.label_ro + (" (de verificat)" if line.needs_review else "")
        rows.append(
            [
                p(index),
                p(label, cell_bold if line.is_total else cell),
                p(_money(line.amount), number_bold if line.is_total else number),
                p(line.legal_ref),
                p(line.how_ro),
            ]
        )
    story.append(table(rows, (12, 78, 26, 48, 105)))
    if info:
        story += [Spacer(1, 4 * mm), p("Informativ (nu se înscrie în registru)", strong)]
        rows = [
            [
                p(name, cell_bold)
                for name in ("Element", "Valoare – lei –", "Temei legal", "Mod de calcul")
            ]
        ]
        for line in info:
            rows.append(
                [
                    p(line.label_ro, cell_bold if line.is_total else cell),
                    p(_money(line.amount), number_bold if line.is_total else number),
                    p(line.legal_ref),
                    p(line.how_ro),
                ]
            )
        story.append(table(rows, (90, 26, 48, 105)))
    story += bullet_list(REVIEW_HEADING, _review_texts(register))
    story += bullet_list("De verificat", [*_pending_texts(register), *_flag_texts(register.flags)])
    story += bullet_list("Note", [register.note_ro] if register.note_ro else [])
    story.append(PageBreak())

    # ---- tax estimate
    story += heading(
        f"Estimare impozit și contribuții pentru veniturile din {taxes.year}", taxes.year
    )
    rows = [
        [
            p(name, cell_bold)
            for name in ("Nr. crt.", "Element", "Valoare – lei –", "Temei legal", "Calcul")
        ]
    ]
    for index, step in enumerate(taxes.steps, start=1):
        is_key = step.key in ("total", "income_tax", "cas", "cass_on_income")
        rows.append(
            [
                p(index),
                p(step.label_ro, cell_bold if is_key else cell),
                p(_money(step.amount), number_bold if is_key else number),
                p(step.legal_ref),
                p(step.how_ro),
            ]
        )
    story.append(table(rows, (12, 60, 26, 48, 123)))
    if taxes.deadline is not None:
        story += [
            Spacer(1, 4 * mm),
            p(f"Termen Declarația unică (D212): {fmt_date_long(taxes.deadline)}", strong),
        ]
    story += bullet_list("De verificat", _flag_texts(taxes.flags))

    def footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(regular, 7)
        # No "estimate" wording here: the footer is also printed on the journal pages.
        line = f"{_holder(holder_name)} · {register.year} · pagina {doc.page}"
        if found is None:
            line = line.translate(_ASCII)
        canvas.drawString(14 * mm, 8 * mm, line)
        canvas.restoreState()

    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=f"Registre {register.year} – {holder_name}",
        author=holder_name,
    )
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
