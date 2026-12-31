"""Moldova: Excel, PDF and CSV exports of the working journal and the tax estimate.

Every label is written in Romanian and in English ("Data / Date"), and every figure
carries its legal reference, its confidence and "de verificat" where the rule is not
confirmed. The font lookup for the PDF is the Romanian export's.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from decimal import Decimal
from xml.sax.saxutils import escape

from app.pfa.export import _ASCII, XLSX_DATE_FORMAT, XLSX_MONEY_FORMAT, find_pdf_font
from app.pfa.md.books import Figure, MdBook, MdJournal, MdTaxes
from app.pfa.md.regimes import LABELS
from app.pfa.md.rules import Rule, has_year, load_rules
from app.pfa.md.summary import total_label
from app.pfa.rules_money import fmt_date_long, fmt_date_ro, fmt_plain_ro, fmt_ro

ESTIMATE_NOTE = (
    "Estimare, de verificat înainte de plată sau depunere. / "
    "An estimate: check before paying or filing."
)
REVIEW = "de verificat / to be checked"
NOT_COMPUTED = "necalculat: cifră neconfirmată / not computed: figure not confirmed"
SHEET_JOURNAL = "Jurnal"
SHEET_ESTIMATE = "Estimare"
SHEET_RULES = "Reguli"
JOURNAL_COLUMNS = (
    "Nr. / No.",
    "Data / Date",
    "Document / Document",
    "Partener / Counterparty",
    "Explicație / Description",
    "Plată / Payment",
    "Încasări (lei) / Receipts (MDL)",
    "Plăți (lei) / Payments (MDL)",
    "Valută și curs BNM / Currency and BNM rate",
)


def journal_columns(journal: MdJournal) -> tuple[str, ...]:
    """The journal's column headings; a regime may name the two amount columns itself."""
    columns = list(JOURNAL_COLUMNS)
    if journal.income_heading:
        columns[6] = journal.income_heading
    if journal.expense_heading:
        columns[7] = journal.expense_heading
    return tuple(columns)


ESTIMATE_COLUMNS = (
    "Indicator",
    "Figure",
    "Suma (lei) / Amount (MDL)",
    "Temei legal / Legal reference",
    "Surse / Sources",
    "De verificat / To be checked",
    "Explicație / Note",
)
MONTH_COLUMNS = (
    "Luna / Month",
    "Venit (lei) / Income (MDL)",
    "Venit cumulat / Income to date",
    "Impozit unic / Single tax",
    "Impozit cumulat / Tax to date",
    "Termen de plată / Pay by",
)
ITP_MONTH_COLUMNS = (
    "Luna / Month",
    "Venit din vânzări (lei) / Sales revenue (MDL)",
    "din care altă activitate / of which other activity",
    "Cota din venit / Rate on revenue",
    "Angajați / Employees",
    "Minim / Minimum",
    "Impozit datorat / Tax due",
    "Se aplică / Applies",
    "Termen (ziua 25) / Due (the 25th)",
    "Următoarea zi lucrătoare / Next working day",
    "Impozit cumulat / Tax to date",
)
ITP_DIVIDEND_COLUMNS = (
    "Data / Date",
    "Dividend (lei) / Dividend (MDL)",
    "Cotă / Rate",
    "Impozit reținut (lei) / Withholding (MDL)",
    "Temei legal / Legal reference",
    "De verificat / To be checked",
)
ITP_DIVIDEND_TITLE = (
    "Dividende: în afara impozitului unic, nu se adună la el / "
    "Dividends: outside the single tax, never added to it"
)
ITP_MONTH_TITLE = "Impozit unic pe luni / Single tax by month"
RULE_COLUMNS = (
    "Regulă",
    "Rule",
    "Valoare / Value",
    "Temei legal / Legal reference",
    "Surse / Sources",
    "De verificat / To be checked",
    "Sursă / Source",
)
_PAYMENT = {"cash": "numerar / cash", "bank": "bancă / bank"}
# How well a rule is sourced, in words: the data's internal tags are never printed.
_SOURCES = {
    "C2": "mai multe surse / several sources",
    "C1": "o singură sursă / one source",
    "UNCONFIRMED": "neconfirmat / not confirmed",
}


def sources_words(confidence: str) -> str:
    return _SOURCES.get(confidence, "")


def _regime_label(regime: str) -> str:
    ro, en = LABELS.get(regime, LABELS["unknown"])
    return f"{ro} / {en}"


def _header(journal: MdJournal, taxes: MdTaxes, holder_name: str) -> list[str]:
    return [
        f"{journal.title_ro} / {journal.title_en}",
        f"Titular / Holder: {holder_name}",
        f"Anul / Year: {journal.year} · Republica Moldova · {_regime_label(taxes.regime)}",
        f"{journal.note_ro} / {journal.note_en}",
        ESTIMATE_NOTE,
    ]


def _figure_note(figure: Figure) -> str:
    return " / ".join(part for part in (figure.note_ro, figure.note_en) if part)


def _itp_month_cells(taxes: MdTaxes) -> list[list]:
    """The month-by-month table of an IT Park resident, one list of cells per month.
    Money cells are ``Decimal`` (None: not computed); dates are ``date``."""
    from app.pfa.md import itpark

    rows = []
    for row in taxes.itp_months:
        applies = f"{itpark.applies_text(row, 'ro')} / {itpark.applies_text(row, 'en')}"
        if row.in_progress:
            applies += " · lună în curs / month in progress"
        rows.append(
            [
                f"{row.month:02d}.{taxes.year}",
                row.revenue,
                row.revenue_other,
                row.percent_tax,
                "necunoscut / unknown" if row.employees is None else row.employees,
                row.minimum,
                row.tax,
                applies,
                row.due,
                row.due_working,
                row.tax_ytd,
            ]
        )
    return rows


def _itp_dividend_cells(taxes: MdTaxes) -> list[list]:
    rows = []
    for item in taxes.dividends:
        if item.rate is not None:
            rate = f"{(item.rate * 100).normalize():f}%"
        else:
            rate = " / ".join(f"{(value * 100).normalize():f}%" for value, _ in item.options)
            rate += " (după anul profitului / by the profit year)"
        rows.append(
            [
                item.dividend.date,
                item.dividend.amount,
                rate,
                item.withholding,
                item.legal_ref,
                REVIEW if item.needs_review else "",
            ]
        )
    return rows


def _rule_rows(taxes: MdTaxes) -> list[Rule]:
    """The rules of the user's regime and the common ones, for the rules sheet."""
    if not has_year(taxes.year):
        return []
    rules = load_rules(taxes.year)
    if taxes.regime == "rezident_it_park":
        # A company: the rules for individuals (exemptions, fixed contributions) do not apply.
        return rules.group(taxes.regime)
    common = ("income_tax", "exemption", "vat", "cnas", "aoam", "fx")
    wanted = (taxes.regime, *common)
    return [rule for prefix in wanted for rule in rules.group(prefix)]


def _rule_value(rule: Rule) -> str:
    if rule.value is None:
        return "neconfirmat / not confirmed" if rule.unit != "text" else ""
    if rule.unit == "lei":
        return f"{fmt_ro(Decimal(rule.value))} lei"
    if rule.unit == "rate":
        return f"{(Decimal(rule.value) * 100).normalize():f}%"
    return rule.value


def _notes(taxes: MdTaxes) -> list[str]:
    out = []
    for note in taxes.notes:
        mark = f" [{REVIEW}]" if note.review else ""
        ref = f" ({note.legal_ref})" if note.legal_ref else ""
        out.append(f"{note.text_ro} / {note.text_en}{ref}{mark}")
    return out


# --------------------------------------------------------------------------- CSV


def export_csv(journal: MdJournal, holder_name: str = "", taxes: MdTaxes | None = None) -> bytes:
    """The journal as CSV (UTF-8 with BOM, ``;`` separator, decimal comma). With the
    ``taxes`` of an IT Park resident, the month-by-month table, the dividends and the
    points to check follow the journal."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(journal_columns(journal))
    for row in journal.rows:
        writer.writerow(
            [
                row.number,
                fmt_date_ro(row.date),
                row.document,
                row.counterparty,
                row.explanation,
                _PAYMENT.get(row.payment, row.payment),
                fmt_plain_ro(row.income),
                fmt_plain_ro(row.expense),
                row.original,
            ]
        )
    writer.writerow(
        [
            "",
            "",
            "",
            "",
            "Total",
            "",
            fmt_plain_ro(journal.total_income),
            fmt_plain_ro(journal.total_expense),
            "",
        ]
    )
    if taxes is not None and taxes.itp_months:

        def cell(value: object) -> object:
            if isinstance(value, Decimal):
                return fmt_plain_ro(value)
            if hasattr(value, "strftime"):
                return fmt_date_ro(value)
            return NOT_COMPUTED if value is None else value

        writer.writerow([])
        writer.writerow([ITP_MONTH_TITLE])
        writer.writerow(ITP_MONTH_COLUMNS)
        for cells in _itp_month_cells(taxes):
            writer.writerow([cell(value) for value in cells])
        label = f"{total_label(taxes, 'ro')} / {total_label(taxes, 'en')}"
        writer.writerow([label, "", "", "", "", "", fmt_plain_ro(taxes.total or 0)])
        if taxes.dividends:
            writer.writerow([])
            writer.writerow([ITP_DIVIDEND_TITLE])
            writer.writerow(ITP_DIVIDEND_COLUMNS)
            for cells in _itp_dividend_cells(taxes):
                writer.writerow([cell(value) for value in cells])
        writer.writerow([])
        writer.writerow(["Observații / Notes"])
        for text in _notes(taxes):
            writer.writerow([text])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


# --------------------------------------------------------------------------- Excel


def export_xlsx(journal: MdJournal, book: MdBook, taxes: MdTaxes, holder_name: str) -> bytes:
    """One workbook: the journal, the estimate with legal references, and the rules used."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    bold = Font(bold=True)
    title_font = Font(bold=True, size=13)
    note_font = Font(italic=True, color="9C5700")
    head_fill = PatternFill("solid", fgColor="E7E6E6")
    wrap = Alignment(wrap_text=True, vertical="top")

    def header(sheet) -> int:
        lines = _header(journal, taxes, holder_name)
        for index, line in enumerate(lines, start=1):
            cell = sheet.cell(row=index, column=1, value=line)
            cell.font = title_font if index == 1 else (note_font if index >= 4 else bold)
        return len(lines) + 2

    def head(sheet, row: int, names: Sequence[str]) -> None:
        for column, name in enumerate(names, start=1):
            cell = sheet.cell(row=row, column=column, value=name)
            cell.font, cell.fill, cell.alignment = bold, head_fill, wrap

    def widths(sheet, sizes: Sequence[int]) -> None:
        for column, size in enumerate(sizes, start=1):
            sheet.column_dimensions[get_column_letter(column)].width = size

    def money(sheet, row: int, column: int, value: Decimal, strong: bool = False) -> None:
        cell = sheet.cell(row=row, column=column, value=float(value))
        cell.number_format = XLSX_MONEY_FORMAT
        if strong:
            cell.font = bold

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = SHEET_JOURNAL
    row = header(sheet)
    head(sheet, row, journal_columns(journal))
    for item in journal.rows:
        row += 1
        sheet.cell(row=row, column=1, value=item.number)
        day = sheet.cell(row=row, column=2, value=item.date)
        day.number_format = XLSX_DATE_FORMAT
        sheet.cell(row=row, column=3, value=item.document)
        sheet.cell(row=row, column=4, value=item.counterparty)
        sheet.cell(row=row, column=5, value=item.explanation)
        sheet.cell(row=row, column=6, value=_PAYMENT.get(item.payment, item.payment))
        money(sheet, row, 7, item.income)
        money(sheet, row, 8, item.expense)
        sheet.cell(row=row, column=9, value=item.original)
    row += 1
    sheet.cell(row=row, column=5, value="Total").font = bold
    money(sheet, row, 7, journal.total_income, True)
    money(sheet, row, 8, journal.total_expense, True)
    for label, receipts, payments in (
        ("din care numerar / of which cash", journal.receipts_cash, journal.payments_cash),
        ("din care bancă / of which bank", journal.receipts_bank, journal.payments_bank),
    ):
        row += 1
        sheet.cell(row=row, column=5, value=label)
        money(sheet, row, 7, receipts)
        money(sheet, row, 8, payments)
    widths(sheet, (7, 12, 22, 24, 38, 16, 18, 18, 26))

    sheet = workbook.create_sheet(SHEET_ESTIMATE)
    row = header(sheet)
    head(sheet, row, ESTIMATE_COLUMNS)
    for figure in taxes.figures:
        row += 1
        sheet.cell(row=row, column=1, value=figure.label_ro).alignment = wrap
        sheet.cell(row=row, column=2, value=figure.label_en).alignment = wrap
        if figure.amount is None:
            sheet.cell(row=row, column=3, value=NOT_COMPUTED).alignment = wrap
        else:
            money(sheet, row, 3, figure.amount, figure.in_total)
        sheet.cell(row=row, column=4, value=figure.legal_ref).alignment = wrap
        sheet.cell(row=row, column=5, value=sources_words(figure.confidence)).alignment = wrap
        sheet.cell(row=row, column=6, value=REVIEW if figure.needs_review else "")
        sheet.cell(row=row, column=7, value=_figure_note(figure)).alignment = wrap
    row += 1
    total_cell = sheet.cell(row=row, column=1, value=total_label(taxes, "ro"))
    total_cell.font = bold
    total_cell.alignment = wrap
    sheet.cell(row=row, column=2, value=total_label(taxes, "en")).alignment = wrap
    if taxes.total is None:
        sheet.cell(row=row, column=3, value="fără total / no total")
    else:
        money(sheet, row, 3, taxes.total, True)
    if taxes.months:
        row += 2
        head(sheet, row, MONTH_COLUMNS)
        for month in taxes.months:
            row += 1
            sheet.cell(row=row, column=1, value=f"{month.month:02d}.{taxes.year}")
            money(sheet, row, 2, month.income)
            money(sheet, row, 3, month.income_ytd)
            money(sheet, row, 4, month.tax)
            money(sheet, row, 5, month.tax_ytd)
            due = sheet.cell(row=row, column=6, value=month.due)
            due.number_format = XLSX_DATE_FORMAT

    def block(title: str, names: Sequence[str], lines: list[list]) -> None:
        nonlocal row
        row += 2
        sheet.cell(row=row, column=1, value=title).font = bold
        row += 1
        head(sheet, row, names)
        for cells in lines:
            row += 1
            for column, value in enumerate(cells, start=1):
                if isinstance(value, Decimal):
                    money(sheet, row, column, value)
                elif value is None:
                    sheet.cell(row=row, column=column, value=NOT_COMPUTED).alignment = wrap
                else:
                    cell = sheet.cell(row=row, column=column, value=value)
                    if hasattr(value, "strftime"):
                        cell.number_format = XLSX_DATE_FORMAT
                    else:
                        cell.alignment = wrap

    if taxes.itp_months:
        block(ITP_MONTH_TITLE, ITP_MONTH_COLUMNS, _itp_month_cells(taxes))
    if taxes.dividends:
        block(ITP_DIVIDEND_TITLE, ITP_DIVIDEND_COLUMNS, _itp_dividend_cells(taxes))
    notes = _notes(taxes)
    if notes:
        row += 2
        sheet.cell(row=row, column=1, value="Observații / Notes").font = bold
        for text in notes:
            row += 1
            sheet.cell(row=row, column=1, value=text).alignment = wrap
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=7)
            sheet.row_dimensions[row].height = 15 * max(1, len(text) // 150 + 1)
    widths(sheet, (44, 44, 22, 34, 14, 22, 60))

    sheet = workbook.create_sheet(SHEET_RULES)
    row = header(sheet)
    head(sheet, row, RULE_COLUMNS)
    for rule in _rule_rows(taxes):
        row += 1
        ro = rule.label_ro + (f" — {rule.note_ro}" if rule.note_ro else "")
        en = rule.label_en + (f" — {rule.note_en}" if rule.note_en else "")
        sheet.cell(row=row, column=1, value=ro).alignment = wrap
        sheet.cell(row=row, column=2, value=en).alignment = wrap
        sheet.cell(row=row, column=3, value=_rule_value(rule))
        sheet.cell(row=row, column=4, value=rule.legal_ref).alignment = wrap
        sheet.cell(row=row, column=5, value=sources_words(rule.confidence)).alignment = wrap
        sheet.cell(row=row, column=6, value=REVIEW if rule.needs_review else "")
        sheet.cell(row=row, column=7, value=rule.source_url)
    widths(sheet, (60, 60, 24, 34, 14, 22, 50))

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# --------------------------------------------------------------------------- PDF


def export_pdf(journal: MdJournal, book: MdBook, taxes: MdTaxes, holder_name: str) -> bytes:
    """One PDF: the journal and the estimate, each figure with its legal reference."""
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
    else:  # built-in fonts have no ș/ț: plain letters rather than black boxes
        regular, bold = "Helvetica", "Helvetica-Bold"

        def text(value: object) -> str:
            return escape(str(value).translate(_ASCII).replace("⚠", "!"))

    base = ParagraphStyle("md_base", fontName=regular, fontSize=8, leading=10)
    cell = ParagraphStyle("md_cell", parent=base, fontSize=7.5, leading=9.5)
    cell_bold = ParagraphStyle("md_cell_bold", parent=cell, fontName=bold)
    number = ParagraphStyle("md_number", parent=cell, alignment=TA_RIGHT)
    number_bold = ParagraphStyle("md_number_bold", parent=number, fontName=bold)
    title = ParagraphStyle("md_title", parent=base, fontName=bold, fontSize=13, leading=16)
    strong = ParagraphStyle("md_strong", parent=base, fontName=bold, fontSize=9, leading=12)
    note = ParagraphStyle(
        "md_note", parent=base, fontSize=8, leading=10, textColor=colors.HexColor("#9C5700")
    )

    def p(value: object, style: ParagraphStyle = cell) -> Paragraph:
        return Paragraph(text(value), style)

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

    lines = _header(journal, taxes, holder_name)

    def heading(name: str) -> list:
        return [
            p(name, title),
            p(lines[1], strong),
            p(lines[2], strong),
            p(lines[3], note),
            p(lines[4], note),
            Spacer(1, 4 * mm),
        ]

    story: list = heading(lines[0])
    rows = [[p(name, cell_bold) for name in journal_columns(journal)]]
    for item in journal.rows:
        rows.append(
            [
                p(item.number),
                p(fmt_date_ro(item.date)),
                p(item.document),
                p(item.counterparty),
                p(item.explanation),
                p(_PAYMENT.get(item.payment, item.payment)),
                p(fmt_ro(item.income), number),
                p(fmt_ro(item.expense), number),
                p(item.original),
            ]
        )
    rows.append(
        [
            p(""),
            p(""),
            p(""),
            p(""),
            p("Total", cell_bold),
            p(""),
            p(fmt_ro(journal.total_income), number_bold),
            p(fmt_ro(journal.total_expense), number_bold),
            p(""),
        ]
    )
    story.append(table(rows, (10, 18, 30, 34, 62, 22, 28, 28, 37)))

    story.append(PageBreak())
    story += heading("Estimare impozit și contribuții / Tax and contributions estimate")
    rows = [[p(name, cell_bold) for name in ESTIMATE_COLUMNS]]
    for figure in taxes.figures:
        style = number_bold if figure.in_total else number
        amount = p(NOT_COMPUTED) if figure.amount is None else p(fmt_ro(figure.amount), style)
        rows.append(
            [
                p(figure.label_ro, cell_bold if figure.in_total else cell),
                p(figure.label_en),
                amount,
                p(figure.legal_ref),
                p(sources_words(figure.confidence)),
                p(REVIEW if figure.needs_review else ""),
                p(_figure_note(figure)),
            ]
        )
    total = "fără total / no total" if taxes.total is None else fmt_ro(taxes.total)
    rows.append(
        [
            p(total_label(taxes, "ro"), cell_bold),
            p(total_label(taxes, "en")),
            p(total, number_bold),
            p(""),
            p(""),
            p(""),
            p(""),
        ]
    )
    story.append(table(rows, (48, 44, 26, 44, 18, 22, 67)))
    if taxes.months:
        story.append(Spacer(1, 4 * mm))
        rows = [[p(name, cell_bold) for name in MONTH_COLUMNS]]
        for month in taxes.months:
            rows.append(
                [
                    p(f"{month.month:02d}.{taxes.year}"),
                    p(fmt_ro(month.income), number),
                    p(fmt_ro(month.income_ytd), number),
                    p(fmt_ro(month.tax), number),
                    p(fmt_ro(month.tax_ytd), number),
                    p(fmt_date_long(month.due)),
                ]
            )
        story.append(table(rows, (30, 40, 40, 40, 40, 50)))

    def pdf_cell(value: object):
        if isinstance(value, Decimal):
            return p(fmt_ro(value), number)
        if hasattr(value, "strftime"):
            return p(fmt_date_ro(value))
        return p(NOT_COMPUTED if value is None else value)

    if taxes.itp_months:
        story += [Spacer(1, 4 * mm), p(ITP_MONTH_TITLE, strong)]
        rows = [[p(name, cell_bold) for name in ITP_MONTH_COLUMNS]]
        rows += [[pdf_cell(value) for value in cells] for cells in _itp_month_cells(taxes)]
        story.append(table(rows, (17, 27, 24, 24, 17, 24, 26, 40, 22, 24, 24)))
    if taxes.dividends:
        story += [Spacer(1, 4 * mm), p(ITP_DIVIDEND_TITLE, strong)]
        rows = [[p(name, cell_bold) for name in ITP_DIVIDEND_COLUMNS]]
        rows += [[pdf_cell(value) for value in cells] for cells in _itp_dividend_cells(taxes)]
        story.append(table(rows, (24, 34, 50, 38, 90, 33)))
    notes = _notes(taxes)
    if notes:
        story += [Spacer(1, 4 * mm), p("Observații / Notes", strong)]
        story += [p(f"• {item}", base) for item in notes]

    def footer(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont(regular, 7)
        line = f"{holder_name} · Moldova {journal.year} · {ESTIMATE_NOTE} · pagina {doc.page}"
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
        title=f"Jurnal Moldova {journal.year} – {holder_name}",
        author=holder_name,
    )
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
