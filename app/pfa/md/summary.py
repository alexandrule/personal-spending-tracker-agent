"""Moldova: the /registru summary and the /scadente list, in Romanian or English."""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal

from app.pfa.md.books import Deadline, Figure, MdBook, MdTaxes, Note, deadlines
from app.pfa.md.regimes import LABELS
from app.pfa.rules_money import fmt_date_long, fmt_date_ro, fmt_money
from app.pfa.types import Profile, Record

MAX_LENGTH = 3500  # Telegram accepts 4096 characters in one message
MAX_REVIEW_NOTES = 4
NOTE_LENGTH = 260


def _lang(lang: str) -> str:
    return "en" if (lang or "ro").lower().startswith("en") else "ro"


def money(value: Decimal, lang: str) -> str:
    """An amount in Moldovan lei: "1.234,56 lei" in Romanian, "1,234.56 MDL" in English."""
    return f"{fmt_money(value, lang)} {'MDL' if lang == 'en' else 'lei'}"


def review_mark(lang: str) -> str:
    return "⚠ to be checked (de verificat)" if lang == "en" else "⚠ de verificat"


def basis(legal_ref: str, review: bool, lang: str) -> str:
    """The legal reference as the user reads it, with the mark only when not confirmed."""
    return f"{legal_ref} {review_mark(lang)}" if review else legal_ref


def total_label(taxes: MdTaxes, lang: str) -> str:
    """ "Total estimat pe an", saying on the same line what a partial total leaves out."""
    en = lang == "en"
    label = "Estimated total for the year" if en else "Total estimat pe an"
    if taxes.itp_months or taxes.regime == "rezident_it_park":
        # The single tax only: dividends and the park fee are never part of it.
        label = (
            "Single tax, total of the months shown"
            if en
            else "Impozit unic, total pe lunile arătate"
        )
    if not taxes.total_partial:
        return label
    missing = taxes.missing_en if en else taxes.missing_ro
    if not missing:
        missing = ("unconfirmed figures",) if en else ("cifrele neconfirmate",)
    return label + (" (partial: without " if en else " (parțial: fără ") + "; ".join(missing) + ")"


def figure_line(figure: Figure, lang: str) -> str:
    label = figure.label_en if lang == "en" else figure.label_ro
    note = figure.note_en if lang == "en" else figure.note_ro
    if figure.amount is None:
        value = (
            "not computed: figure not confirmed"
            if lang == "en"
            else ("necalculat: cifră neconfirmată")
        )
    else:
        value = money(figure.amount, lang)
    line = f"{label}: {value}"
    if note and figure.amount is not None and len(note) <= 90:
        line += f" ({note})"
    return f"{line}\n   {basis(figure.legal_ref, figure.needs_review, lang)}"


def _clip(text: str, limit: int = NOTE_LENGTH) -> str:
    """Shorten at the end of a sentence when there is one, else at a word, never inside one."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    stop = head.rfind(". ")
    if stop >= limit // 3:
        return head[: stop + 1] + " …"
    return head[: head.rfind(" ")].rstrip(" ,;:") + " …"


def note_line(note: Note, lang: str) -> str:
    text = note.text_en if lang == "en" else note.text_ro
    return f"• {_clip(text)}"


def _plain_money(value: Decimal, lang: str) -> str:
    return fmt_money(value, lang)


def it_park_month_line(row, year: int, lang: str) -> str:
    """One month of an IT Park resident: revenue, 7%, the minimum, what is due, the date."""
    from app.pfa.md import itpark

    en = lang == "en"
    name = itpark.month_name(year, row.month, lang)
    parts = [
        f"{'revenue' if en else 'venit'} {_plain_money(row.revenue, lang)}",
        f"{(row.rate * 100).normalize():f}% = {_plain_money(row.percent_tax, lang)}",
    ]
    if row.minimum is None:
        parts.append("minimum not computed" if en else "minim necalculat")
    else:
        parts.append(
            f"{'minimum' if en else 'minim'} {row.employees} "
            f"{'empl.' if en else 'ang.'} = {_plain_money(row.minimum, lang)}"
        )
    due = fmt_date_ro(row.due)
    if row.due_working != row.due:
        day = itpark.weekday_name(row.due, lang)
        due += (
            f" ({day}; next working day {fmt_date_ro(row.due_working)})"
            if en
            else f" ({day}; următoarea zi lucrătoare {fmt_date_ro(row.due_working)})"
        )
    line = (
        f"  {name}: {' · '.join(parts)} → {money(row.tax, lang)} "
        f"({itpark.applies_text(row, lang)}), {'by' if en else 'până la'} {due}"
    )
    if row.in_progress:
        line += " — month in progress" if en else " — lună în curs"
    return line


def it_park_dividend_lines(taxes: MdTaxes, lang: str) -> list[str]:
    """Dividends apart from the single tax: each with the withholding the rules give."""
    en = lang == "en"
    if not taxes.dividends:
        return []
    lines = [
        "Dividends (outside the single tax, never added to it; the amount recorded is taken "
        "as gross, paid to a resident individual):"
        if en
        else "Dividende (în afara impozitului unic, nu se adună la el; suma trecută este luată "
        "ca brută, plătită unei persoane fizice rezidente):"
    ]
    for item in taxes.dividends:
        day = fmt_date_ro(item.dividend.date)
        if item.withholding is not None:
            rate = f"{(item.rate * 100).normalize():f}%"
            what = (
                f"withholding {rate} = {money(item.withholding, lang)}"
                if en
                else f"impozit reținut {rate} = {money(item.withholding, lang)}"
            )
        else:
            both = (" or " if en else " sau ").join(
                f"{(rate * 100).normalize():f}% = {money(amount, lang)}"
                for rate, amount in item.options
            )
            what = (
                f"withholding {both}, by the profit year"
                if en
                else f"impozit reținut {both}, după anul profitului"
            )
        lines.append(f"  {day}: {money(item.dividend.amount, lang)} → {what}")
    refs = dict.fromkeys(basis(i.legal_ref, i.needs_review, lang) for i in taxes.dividends)
    lines += [f"   {ref}" for ref in refs]
    return lines


def year_summary_text(book: MdBook, taxes: MdTaxes, lang: str = "ro") -> str:
    """The year under the user's regime: every figure with its legal reference."""
    lang = _lang(lang)
    en = lang == "en"
    label = LABELS.get(taxes.regime, LABELS["unknown"])[1 if en else 0]
    head = (
        f"Moldova {taxes.year} · {label} — an estimate, check before paying or filing"
        if en
        else f"Moldova {taxes.year} · {label} — estimare, de verificat înainte de plată sau "
        "depunere"
    )
    # An IT Park resident's dividends have their own section below: not listed twice.
    apart = ("dividends", "dividend_withholding") if taxes.dividends else ()
    shown_figures = [figure for figure in taxes.figures if figure.key not in apart]
    lines = [head] + [figure_line(figure, lang) for figure in shown_figures]
    if taxes.months:
        lines.append("Single tax by month:" if en else "Impozit unic pe luni:")
        for month in taxes.months[-4:]:
            name = fmt_date_long(dt.date(taxes.year, month.month, 1), lang).split(" ", 1)[1]
            due = fmt_date_long(month.due, lang)
            if en:
                lines.append(
                    f"  {name}: income {money(month.income, lang)} → tax "
                    f"{money(month.tax, lang)}, pay by {due}"
                )
            else:
                lines.append(
                    f"  {name}: venit {money(month.income, lang)} → impozit "
                    f"{money(month.tax, lang)}, de plătit până la {due}"
                )
    if taxes.itp_months:
        lines.append(
            "Single tax by month (revenue · rate · minimum → due, date):"
            if en
            else "Impozit unic pe luni (venit · cotă · minim → de plată, termen):"
        )
        lines += [it_park_month_line(row, taxes.year, lang) for row in taxes.itp_months]
    if taxes.total is not None:
        lines.append(f"{total_label(taxes, lang)}: {money(taxes.total, lang)}")
    lines += it_park_dividend_lines(taxes, lang)
    plain = [note for note in taxes.notes if not note.review]
    review = [note for note in taxes.notes if note.review]

    def closing(shown: int, limit: int) -> list[str]:
        out = [f"• {_clip(n.text_en if en else n.text_ro, limit)}" for n in plain]
        if review:
            one = len(review) == 1
            out.append(
                f"To be checked (de verificat): {len(review)} point{'' if one else 's'}"
                if en
                else f"De verificat: {len(review)} {'punct' if one else 'puncte'}"
            )
            out += [f"• {_clip(n.text_en if en else n.text_ro, limit)}" for n in review[:shown]]
            if len(review) > shown:
                rest = len(review) - shown
                if shown == 0:
                    out.append("… listed in the export." if en else "… sunt în export.")
                else:
                    out.append(
                        f"… and {rest} more, listed in the export."
                        if en
                        else f"… și încă {rest}, în export."
                    )
        out.append(
            "Dates: /scadente · Files: /export" if en else "Termene: /scadente · Fișiere: /export"
        )
        return out

    text = "\n".join(lines + closing(MAX_REVIEW_NOTES, NOTE_LENGTH))
    if taxes.itp_months:
        # A whole year is twelve table lines: show fewer and shorter notes before cutting.
        for shown, limit in ((2, NOTE_LENGTH), (2, 150), (0, 150), (0, 100)):
            if len(text) < MAX_LENGTH:
                break
            text = "\n".join(lines + closing(shown, limit))
    if len(text) >= MAX_LENGTH:
        text = text[:MAX_LENGTH].rsplit("\n", 1)[0] + "\n…"
    return text


def deadline_line(item: Deadline, lang: str) -> str:
    label = item.label_en if lang == "en" else item.label_ro
    if item.date is None:
        when = "no date in the sources" if lang == "en" else "fără dată în surse"
    else:
        when = fmt_date_long(item.date, lang)
    line = f"• {when}: {label}"
    if item.amount is not None:
        line += f" — {money(item.amount, lang)}"
    return f"{line}\n   {basis(item.legal_ref, item.needs_review, lang)}"


def deadlines_text(
    records: Sequence[Record], profile: Profile, today: dt.date, lang: str = "ro"
) -> str:
    """The next payment and filing dates for the user's regime."""
    lang = _lang(lang)
    en = lang == "en"
    label = LABELS.get(profile.regime, LABELS["unknown"])[1 if en else 0]
    items = deadlines(records, profile, today)
    if not items:
        if profile.regime not in LABELS or profile.regime == "unknown":
            return (
                "Your regime is not set, so there are no dates to show. Choose it with /regim."
                if en
                else "Regimul tău nu este setat, deci nu am termene de arătat. Alege-l cu /regim."
            )
        return (
            f"There are no rules loaded for {today.year}, so no dates can be shown."
            if en
            else f"Nu am reguli pentru anul {today.year}, deci nu pot arăta termene."
        )
    head = (
        f"Next dates · Moldova · {label} (as of {fmt_date_long(today, lang)})"
        if en
        else f"Următoarele termene · Moldova · {label} (la {fmt_date_long(today, lang)})"
    )
    tail = (
        "Tax amounts are estimates from your records. Lines marked ⚠ are not confirmed."
        if en
        else "Sumele de impozit sunt estimări din înregistrările tale. Rândurile cu ⚠ nu sunt confirmate."
    )
    return "\n".join([head, *[deadline_line(item, lang) for item in items], tail])
