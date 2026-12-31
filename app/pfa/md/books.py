"""Moldova: how an expense is treated, the working journal and the tax estimate per regime.

Regimes (keys stored in ``Profile.regime``):

- ``antreprenor``  antreprenor independent, Fiscal Code cap. 10^4 (Legea 228/2025): a single
  tax on gross income, 15% up to the ceiling and 35% above it, paid monthly.
- ``activ_indep``  activitate independentă, cap. 10^2 (retail trade): 1% of income with a
  yearly minimum.
- ``patenta``      patenta de întreprinzător (Legea 93/1998): the fee table is not in the
  notes, so the total is partial: fees the user recorded, the fixed social contribution
  and the reduced medical premium.
- ``ii``           întreprinzător individual: 12% of income minus documented expenses, after
  the personal exemption, plus the fixed social amount and the medical premium (reduced
  if paid by 31 March).
- ``cet18``        an individual with no registered form who declares through CET18: 12%
  after the personal exemption, unless it was already used at a workplace; no medical
  premium for a person already insured, and an unsettled one otherwise.
- ``rezident_it_park``  a resident of an IT park (Fiscal Code Titlul X): each month 7% of
  sales revenue but not less than a minimum per employee; everything about it lives in
  ``app/pfa/md/itpark.py``.

The personal exemption is not given from the taxable-income cap in the rules. A total that
leaves out or assumes something is partial and names it (``MdTaxes.missing_ro/en``).

Every figure carries the legal reference and confidence of the rule it comes from
(``app/pfa/md/rules/<year>.json``). A rule whose value is null gives a figure with
``amount=None``: nothing is computed and the texts say the figure is not confirmed.
The notes name no register an individual must keep in any of these regimes, so the
journal here is a plain dated record of receipts and payments: a working record, not an
official form.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

from app.pfa.md.rules import REGIMES, MdRules, Rule, has_year, load_rules
from app.pfa.rules import normalize_text
from app.pfa.rules_money import ZERO, round_lei
from app.pfa.types import Entry, Profile, ReadResult, Record, Treatment

REGIME_UNKNOWN = "unknown"
DOCUMENTED = ("factura", "bon", "chitanta", "extras", "contract")
CAT_NOTED = "md_evidenta"
CAT_PATENT_FEE = "md_taxa_patenta"
CAT_II_DOC = "md_ii_documentata"
CAT_II_NO_DOC = "md_ii_fara_document"
REGIME_IT_PARK = "rezident_it_park"
CAT_IT_PARK = "md_itp_"  # prefix of every category of an IT Park resident's records
CEILING_WARN = Decimal("0.80")  # product choice: warn at 80% and at 100% of a ceiling
_PATENT = re.compile(r"\bpatent")


@dataclass(frozen=True)
class Note:
    """Something the user must know or check, with the reference it rests on."""

    code: str
    text_ro: str
    text_en: str
    legal_ref: str = ""
    review: bool = True  # shown with "de verificat"


@dataclass(frozen=True)
class Figure:
    """One line of the estimate. ``amount`` None: not computed (the notes do not give it)."""

    key: str
    label_ro: str
    label_en: str
    amount: Decimal | None
    legal_ref: str
    confidence: str
    needs_review: bool = False
    note_ro: str = ""
    note_en: str = ""
    in_total: bool = False


@dataclass(frozen=True)
class MonthTax:
    month: int
    income: Decimal
    income_ytd: Decimal
    tax: Decimal
    tax_ytd: Decimal
    due: dt.date


@dataclass(frozen=True)
class Deadline:
    date: dt.date | None  # None: the notes give no date
    label_ro: str
    label_en: str
    legal_ref: str
    confidence: str
    needs_review: bool = False
    amount: Decimal | None = None


@dataclass(frozen=True)
class JournalRow:
    number: int
    date: dt.date
    document: str
    counterparty: str
    explanation: str
    payment: str  # "cash" or "bank"
    income: Decimal
    expense: Decimal
    original: str  # "500.00 EUR × 20.0250" when converted, else ""
    record_id: str = ""


@dataclass(frozen=True)
class MdJournal:
    year: int
    rows: tuple[JournalRow, ...]
    total_income: Decimal
    total_expense: Decimal
    receipts_cash: Decimal
    receipts_bank: Decimal
    payments_cash: Decimal
    payments_bank: Decimal
    monthly: tuple[tuple[int, Decimal, Decimal], ...]  # (month, income, expense)
    title_ro: str = "Jurnal de încasări și plăți"
    title_en: str = "Journal of receipts and payments"
    note_ro: str = (
        "Evidență de lucru, nu formular oficial: sursele consultate nu numesc un registru "
        "obligatoriu pentru aceste regimuri."
    )
    note_en: str = (
        "A working record, not an official form: the sources consulted name no compulsory "
        "register for these regimes."
    )
    currency: str = "MDL"
    # Headings of the two amount columns where the regime names them differently.
    income_heading: str = ""
    expense_heading: str = ""


@dataclass(frozen=True)
class MdBook:
    """The year's totals behind the estimate (what ``build_fiscal_register`` returns)."""

    year: int
    regime: str
    gross_income: Decimal
    monthly_income: tuple[Decimal, ...]  # 12 values, January first
    expenses_total: Decimal
    expenses_deducted: Decimal
    expenses_not_deducted: Decimal
    patent_fees_paid: Decimal
    converted: int  # records converted from another currency
    has_rules: bool
    country: str = "MD"
    currency: str = "MDL"
    # IT Park resident only: revenue by month, receipts that are not revenue, dividends,
    # salaries and other payments (``app.pfa.md.itpark.ItpBook``).
    itp: Any = None


@dataclass(frozen=True)
class MdTaxes:
    year: int
    regime: str
    figures: tuple[Figure, ...]
    months: tuple[MonthTax, ...]
    total: Decimal | None  # None: no total can be given
    total_partial: bool  # the total leaves out something that is not confirmed
    notes: tuple[Note, ...]
    ceiling: Decimal | None = None
    ceiling_used: Decimal | None = None  # share of the ceiling used, 0..
    country: str = "MD"
    currency: str = "MDL"
    # What a partial total leaves out or assumes, named for the user on the total line.
    missing_ro: tuple[str, ...] = ()
    missing_en: tuple[str, ...] = ()
    # IT Park resident only: the month-by-month table (``itpark.ItpMonth``) and the
    # withholding on each dividend (``itpark.DividendTax``), which is never in ``total``.
    itp_months: tuple[Any, ...] = ()
    dividends: tuple[Any, ...] = ()

    def figure(self, key: str) -> Figure | None:
        return next((f for f in self.figures if f.key == key), None)

    @property
    def flags(self) -> tuple[Note, ...]:
        """The points to check, named like the Romanian estimate's ``flags``."""
        return tuple(note for note in self.notes if note.review)


# --------------------------------------------------------------------------- expenses


def _cite(rule: Rule) -> str:
    """The legal reference as the user reads it. Confidence stays in the data: texts show
    only "de verificat" when a rule is not confirmed."""
    return rule.legal_ref


def _rules(year: int) -> MdRules | None:
    return load_rules(year) if has_year(year) else None


def _noted(source: str, review: bool, why_ro: str, why_en: str) -> Treatment:
    return Treatment(
        category=CAT_NOTED,
        label_ro="cheltuială notată, nu schimbă impozitul",
        label_en="expense noted, does not change the tax",
        deductibility="none",
        share=Decimal(0),
        source=source,
        explanation_ro=why_ro,
        explanation_en=why_en,
        needs_review=review,
    )


def classify(entry: Entry, profile: Profile) -> Treatment:
    """How an expense counts under the user's regime. Never asks a question."""
    rules = _rules(profile.tax_year)
    regime = profile.regime
    if rules is None:
        return _noted(
            "",
            True,
            f"Nu am reguli pentru anul {profile.tax_year}: cheltuiala este doar notată.",
            f"There are no rules for {profile.tax_year}: the expense is only noted.",
        )
    if regime == REGIME_IT_PARK:
        from app.pfa.md import itpark

        return itpark.classify_expense(entry, profile, rules)
    if regime == "ii":
        base = rules.rule("ii.base")
        limits = rules.rule("ii.expenses")
        if entry.doc_type in DOCUMENTED:
            return Treatment(
                category=CAT_II_DOC,
                label_ro="cheltuială cu document, scăzută la valoarea integrală",
                label_en="documented expense, deducted at face value",
                deductibility="full",
                share=Decimal(1),
                source=_cite(base),
                explanation_ro=limits.note_ro,
                explanation_en=limits.note_en,
                needs_review=True,
            )
        return Treatment(
            category=CAT_II_NO_DOC,
            label_ro="cheltuială fără document, nu se scade",
            label_en="expense without a document, not deducted",
            deductibility="none",
            share=Decimal(0),
            source=_cite(base),
            explanation_ro="Se scad doar cheltuielile documentate; scrie documentul "
            "(factură, bon, chitanță) ca să o pot scădea.",
            explanation_en="Only documented expenses are deducted; name the document "
            "(invoice, receipt) so it can be deducted.",
            needs_review=True,
        )
    if regime == "antreprenor":
        rule = rules.rule("antreprenor.base")
        return _noted(_cite(rule), rule.needs_review, rule.label_ro, rule.label_en)
    if regime == "activ_indep":
        rule = rules.rule("activ_indep.rate")
        return _noted(
            _cite(rule),
            rule.needs_review,
            "Impozitul se calculează din venit (vânzări brute), nu din profit.",
            "The tax is computed on income (gross sales), not on profit.",
        )
    if regime == "patenta":
        rule = rules.rule("patenta.law")
        words = normalize_text(f"{entry.description} {entry.raw}")
        noted = _noted(
            _cite(rule),
            True,
            "Sursele consultate nu dau nicio deducere de cheltuieli pentru titularii de patentă.",
            "The sources consulted give no expense deduction for patent holders.",
        )
        if _PATENT.search(words):
            return replace(
                noted,
                category=CAT_PATENT_FEE,
                label_ro="taxa patentei (plătită)",
                label_en="patent fee (paid)",
            )
        return noted
    if regime == "cet18":
        rule = rules.rule("cet18.base")
        return _noted(
            _cite(rule),
            True,
            "Sursele consultate nu dau nicio deducere de cheltuieli pentru venitul din CET18.",
            "The sources consulted give no expense deduction for income declared in CET18.",
        )
    return _noted(
        "",
        True,
        "Regimul tău nu este setat: țin doar evidența. Alege-l cu /regim.",
        "Your regime is not set: only the record is kept. Choose it with /regim.",
    )


def apply_answer(
    treatment: Treatment,
    answer: str,
    share: Decimal | None = None,
    *,
    profile: Profile | None = None,
) -> Treatment:
    """An answer to a business-use question. Moldova's ``classify`` asks none; this keeps
    the contract: personal is never deducted, and only an expense the regime deducts
    (întreprinzător individual, documented) can be deducted in full or in part."""
    if treatment.category.startswith(CAT_IT_PARK):
        from app.pfa.md import itpark

        known = profile is not None and has_year(profile.tax_year)
        return itpark.apply_answer(
            treatment, answer, load_rules(profile.tax_year) if known else None
        )
    answered = replace(treatment, question_ro=None, question_en=None, needs_share=False)
    if answer == "personal" or treatment.category != CAT_II_DOC:
        return replace(answered, deductibility="none", share=Decimal(0), cap_key=None)
    if answer == "business":
        return replace(answered, deductibility="full", share=Decimal(1))
    if share is None:
        return replace(
            answered,
            deductibility="limited",
            share=Decimal(0),
            needs_share=True,
            question_ro="Ce parte din cheltuială este pentru activitate?",
            question_en="What part of the expense is for the business?",
        )
    return replace(answered, deductibility="limited", share=share)


def classify_income(entry: Entry, profile: Profile) -> Treatment | None:
    """How money received counts. Only an IT Park resident's income is treated (an invoice
    issued is revenue; a payment may belong to an invoice already recorded); for every
    other regime None: income is filed as it is read."""
    if profile.regime != REGIME_IT_PARK:
        return None
    from app.pfa.md import itpark

    return itpark.classify_income(entry, profile)


def reread(text: str, result: ReadResult, profile: Profile) -> ReadResult:
    """The reader's result as the user's regime means it. Unchanged for every regime
    except the IT Park resident (a company: invoices issued, salaries, dividends)."""
    if profile.regime != REGIME_IT_PARK:
        return result
    from app.pfa.md import itpark

    return itpark.reread(text, result)


# --------------------------------------------------------------------------- journal


def _order(record: Record) -> tuple[dt.date, int, str]:
    return record.date, int(record.id) if record.id.isdigit() else 0, record.id


_DOC_RO = {
    "factura": "factură",
    "bon": "bon",
    "chitanta": "chitanță",
    "extras": "extras de cont",
    "contract": "contract",
}


def _document(record: Record) -> str:
    name = _DOC_RO.get(record.doc_type, "")
    return " ".join(part for part in (name, record.doc_number) if part) or "fără document"


def build_journal(records: Sequence[Record], year: int) -> MdJournal:
    """The dated journal of the year: every receipt and payment with its document,
    counterparty and payment method, in lei (MDL)."""
    rows: list[JournalRow] = []
    monthly: dict[int, list[Decimal]] = {}
    sums = dict.fromkeys(("ic", "ib", "pc", "pb"), ZERO)
    chosen = sorted((r for r in records if r.date.year == year), key=_order)
    it_park = any(r.category.startswith(CAT_IT_PARK) for r in chosen)
    for number, record in enumerate(chosen, start=1):
        amount = round_lei(record.amount)
        income = amount if record.kind == "income" else ZERO
        expense = amount if record.kind == "expense" else ZERO
        explanation = record.description or ""
        if record.category.startswith(CAT_IT_PARK):
            from app.pfa.md import itpark

            nature = itpark.NATURE.get(record.category)
            if nature is not None:
                explanation = f"[{nature[0]} / {nature[1]}] {explanation}".strip()
            if record.category in itpark.NOT_ADDED:
                # Money for an invoice already in the journal, or money that is not sales
                # revenue: shown, added nowhere.
                explanation += f" ({_lei(amount)} lei)"
                amount = income = expense = ZERO
        original = ""
        if record.original_amount is not None and record.original_currency:
            original = f"{round_lei(record.original_amount)} {record.original_currency}"
            if record.fx_rate is not None:
                original += f" × {record.fx_rate.normalize():f}"
        rows.append(
            JournalRow(
                number=number,
                date=record.date,
                document=_document(record),
                counterparty=record.counterparty or "",
                explanation=explanation,
                payment=record.payment,
                income=income,
                expense=expense,
                original=original,
                record_id=record.id,
            )
        )
        month = monthly.setdefault(record.date.month, [ZERO, ZERO])
        month[0] += income
        month[1] += expense
        key = ("i" if record.kind == "income" else "p") + ("c" if record.payment == "cash" else "b")
        sums[key] += amount
    journal = MdJournal(
        year=year,
        rows=tuple(rows),
        total_income=sums["ic"] + sums["ib"],
        total_expense=sums["pc"] + sums["pb"],
        receipts_cash=sums["ic"],
        receipts_bank=sums["ib"],
        payments_cash=sums["pc"],
        payments_bank=sums["pb"],
        monthly=tuple((m, v[0], v[1]) for m, v in sorted(monthly.items())),
    )
    if not it_park:
        return journal
    from app.pfa.md import itpark

    return replace(
        journal,
        title_ro="Jurnal de lucru: venituri din vânzări și plăți",
        title_en="Working journal: sales revenue and payments",
        income_heading=itpark.JOURNAL_INCOME_HEADING,
        expense_heading=itpark.JOURNAL_EXPENSE_HEADING,
        note_ro=(
            "Evidență de lucru, nu contabilitatea societății: rezidentul parcului IT își ține "
            "contabilitatea completă și depune singur IU17 la Serviciul Fiscal de Stat (SFS). "
            "Veniturile sunt trecute la data facturii; încasările facturilor deja trecute sunt "
            "arătate fără sumă în coloane."
        ),
        note_en=(
            "A working record, not the company's accounting: an IT park resident keeps full "
            "accounting and files the IU17 itself with the State Tax Service (SFS). Revenue "
            "is entered at the invoice date; payments of invoices already recorded are shown "
            "with no amount in the columns."
        ),
    )


# --------------------------------------------------------------------------- the year


def build_fiscal_register(records: Sequence[Record], profile: Profile) -> MdBook:
    """Totals of ``profile.tax_year``. ``records`` may hold other years: they are ignored."""
    year = profile.tax_year
    if profile.regime == REGIME_IT_PARK:
        from app.pfa.md import itpark

        itp = itpark.build(records, year)
        return MdBook(
            year=year,
            regime=profile.regime,
            gross_income=sum(itp.revenue, ZERO),
            monthly_income=itp.revenue,
            expenses_total=itp.salaries + itp.other_payments,
            expenses_deducted=ZERO,
            expenses_not_deducted=itp.salaries + itp.other_payments,
            patent_fees_paid=ZERO,
            converted=sum(
                1
                for r in records
                if r.date.year == year
                and r.original_amount is not None
                and r.category not in itpark.NOT_ADDED
            ),
            has_rules=has_year(year),
            itp=itp,
        )
    monthly = [ZERO] * 12
    total = deducted = fees = ZERO
    converted = 0
    for record in records:
        if record.date.year != year:
            continue
        amount = round_lei(record.amount)
        if record.original_amount is not None:
            converted += 1
        if record.kind == "income":
            monthly[record.date.month - 1] += amount
            continue
        total += amount
        if record.category == CAT_PATENT_FEE:
            fees += amount
        if profile.regime == "ii" and record.deductibility in ("full", "limited"):
            share = Decimal(1) if record.deductibility == "full" else record.share
            deducted += round_lei(amount * share)
    return MdBook(
        year=year,
        regime=profile.regime,
        gross_income=sum(monthly, ZERO),
        monthly_income=tuple(monthly),
        expenses_total=total,
        expenses_deducted=deducted,
        expenses_not_deducted=total - deducted,
        patent_fees_paid=fees,
        converted=converted,
        has_rules=has_year(year),
    )


def single_tax(
    income_ytd: Decimal, rate: Decimal, ceiling: Decimal | None, upper: Decimal | None
) -> Decimal:
    """The single tax on income since 1 January: ``rate`` up to the ceiling and ``upper``
    on the part above it. With no ceiling or upper rate known, ``rate`` on everything."""
    if ceiling is None or upper is None or income_ytd <= ceiling:
        return round_lei(income_ytd * rate)
    return round_lei(ceiling * rate + (income_ytd - ceiling) * upper)


def _fig(key: str, rule: Rule, amount: Decimal | None, in_total: bool = False, **over) -> Figure:
    values = {
        "key": key,
        "label_ro": rule.label_ro,
        "label_en": rule.label_en,
        "amount": amount,
        "legal_ref": rule.legal_ref,
        "confidence": rule.confidence,
        "needs_review": rule.needs_review,
        "note_ro": rule.note_ro,
        "note_en": rule.note_en,
        "in_total": in_total,
    }
    values.update(over)
    return Figure(**values)


def _plain(key: str, ro: str, en: str, amount: Decimal, ref: str = "", conf: str = "") -> Figure:
    """A figure that is a sum of the user's own records, not a rule."""
    return Figure(key, ro, en, amount, ref or "din înregistrările tale", conf or "—")


def _lei(value: Decimal) -> str:
    return f"{round_lei(value):,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _lei_en(value: Decimal) -> str:
    return f"{round_lei(value):,.2f}"


def _pct(value: Decimal) -> str:
    return f"{(value * 100).normalize():f}"


def _unknown_note(rule: Rule, year: int) -> Note:
    return Note(
        f"unknown:{rule.key}",
        f"{rule.label_ro}: cifra pentru {year} nu este confirmată, deci nu am calculat "
        f"nimic cu ea. {rule.note_ro}".strip(),
        f"{rule.label_en}: the {year} figure is not confirmed, so nothing was computed "
        f"with it. {rule.note_en}".strip(),
        _cite(rule),
    )


def _fx_note(rules: MdRules, book: MdBook) -> list[Note]:
    if not book.converted:
        return []
    rule = rules.rule("fx.receipt_date_rate")
    return [
        Note(
            "fx",
            f"{book.converted} înregistrări în valută au fost trecute în lei la cursul "
            "oficial BNM din ziua încasării sau plății; regula de conversie este de "
            f"verificat. {rule.note_ro}",
            f"{book.converted} foreign-currency records were converted to lei at the BNM "
            "official rate of the day of the receipt or payment; the conversion rule is to "
            f"be checked. {rule.note_en}",
            _cite(rule),
        )
    ]


def _expense_note(book: MdBook, ref: str) -> list[Note]:
    if book.expenses_total <= 0:
        return []
    return [
        Note(
            "expenses_do_not_count",
            f"Cheltuieli notate: {_lei(book.expenses_total)} lei. Nu schimbă impozitul în "
            "acest regim.",
            f"Expenses noted: {_lei_en(book.expenses_total)} MDL. They do not change the "
            "tax under this regime.",
            ref,
            review=False,
        )
    ]


def _payment_due(year: int, month: int, day: int) -> dt.date:
    """Day ``day`` of the month after ``month``."""
    return dt.date(year + 1, 1, day) if month == 12 else dt.date(year, month + 1, day)


def estimate_taxes(book: MdBook, profile: Profile) -> MdTaxes:
    """What is due for the year under the user's regime, figure by figure."""
    year, regime = book.year, profile.regime
    if not book.has_rules:
        note = Note(
            "no_rules",
            f"Nu am reguli pentru anul {year}: țin evidența, dar nu calculez nimic.",
            f"There are no rules for {year}: the record is kept but nothing is computed.",
        )
        figures = (
            _plain("income", "Venit încasat", "Income received", book.gross_income),
            _plain("expenses", "Cheltuieli notate", "Expenses noted", book.expenses_total),
        )
        return MdTaxes(year, regime, figures, (), None, True, (note,))
    rules = load_rules(year)
    if regime == "antreprenor":
        return _antreprenor(book, rules)
    if regime == "activ_indep":
        return _activ_indep(book, rules, profile)
    if regime == "patenta":
        return _patenta(book, rules, profile)
    if regime == "ii":
        return _ii(book, rules)
    if regime == "cet18":
        return _cet18(book, rules, profile)
    if regime == REGIME_IT_PARK and book.itp is not None:
        from app.pfa.md import itpark

        return itpark.estimate(book, rules, profile)
    note = Note(
        "no_regime",
        "Regimul tău fiscal nu este setat, așa că țin doar evidența și nu calculez niciun "
        "impozit. Alege regimul cu /regim.",
        "Your tax regime is not set, so only the record is kept and no tax is computed. "
        "Choose the regime with /regim.",
        review=False,
    )
    figures = (
        _plain("income", "Venit încasat", "Income received", book.gross_income),
        _plain("expenses", "Cheltuieli notate", "Expenses noted", book.expenses_total),
    )
    return MdTaxes(year, regime, figures, (), None, True, (note,))


def _total(figures: Sequence[Figure]) -> Decimal:
    return sum((f.amount for f in figures if f.in_total and f.amount is not None), ZERO)


class _Missing:
    """What the total of a regime leaves out or assumes, in both languages."""

    def __init__(self) -> None:
        self.ro: list[str] = []
        self.en: list[str] = []

    def add(self, ro: str, en: str) -> None:
        self.ro.append(ro)
        self.en.append(en)

    def __bool__(self) -> bool:
        return bool(self.ro)


def _reduced_aoam(
    rules: MdRules, amount_rule: Rule, why: Rule, missing: _Missing
) -> tuple[list[Figure], list[Note]]:
    """The fixed AOAM premium of a person in the reduced group: the reduced amount if paid
    by 31 March (counted in the total, and the total says so), the full one after."""
    full = rules.rule("aoam.full")
    reduced = amount_rule.number
    figures = [
        _fig(
            "aoam",
            amount_rule,
            reduced,
            in_total=True,
            needs_review=True,
            label_ro="Prima AOAM redusă, dacă plătești până la 31 martie",
            label_en="Reduced AOAM premium, if you pay by 31 March",
            note_ro=amount_rule.note_ro,
            note_en=amount_rule.note_en,
        ),
        _fig(
            "aoam_full",
            full,
            full.number,
            label_ro="Prima AOAM integrală, dacă plătești după 31 martie",
            label_en="Full AOAM premium, if you pay after 31 March",
            needs_review=full.needs_review or why.needs_review,
        ),
    ]
    notes = [
        Note(
            "aoam_group",
            f"{why.label_ro}. {why.note_ro}".strip(),
            f"{why.label_en}. {why.note_en}".strip(),
            _cite(why),
            why.needs_review,
        )
    ]
    if reduced is None:
        missing.add("prima AOAM (sumă neconfirmată)", "the AOAM premium (amount not confirmed)")
    elif full.number is not None:
        more = full.number - reduced
        missing.add(
            f"diferența de {_lei(more)} lei până la prima AOAM integrală, dacă plătești după "
            "31 martie",
            f"the {_lei_en(more)} MDL up to the full AOAM premium, if you pay after 31 March",
        )
    return figures, notes


def _antreprenor(book: MdBook, rules: MdRules) -> MdTaxes:
    year = book.year
    rate_rule = rules.rule("antreprenor.rate")
    ceiling_rule = rules.rule("antreprenor.ceiling")
    upper_rule = rules.rule("antreprenor.upper_rate")
    rate, ceiling, upper = rate_rule.number, ceiling_rule.number, upper_rule.number
    day = int(rules.rule("antreprenor.payment_day").number or 25)
    notes: list[Note] = []
    months: list[MonthTax] = []
    ytd = tax_ytd = ZERO
    for month, income in enumerate(book.monthly_income, start=1):
        if income == 0:
            continue
        ytd += income
        new_tax = single_tax(ytd, rate, ceiling, upper)
        months.append(
            MonthTax(month, income, ytd, new_tax - tax_ytd, new_tax, _payment_due(year, month, day))
        )
        tax_ytd = new_tax
    gross = book.gross_income
    base = rules.rule("antreprenor.base")
    figures = [
        _fig("income", base, gross, label_ro="Venit brut încasat", label_en="Gross income"),
    ]
    limits_known = ceiling is not None and upper is not None
    over = max(gross - ceiling, ZERO) if limits_known else ZERO
    tax_note_ro = f"{_pct(rate)}% din venitul brut"
    tax_note_en = f"{_pct(rate)}% of gross income"
    if over > 0:
        tax_note_ro = (
            f"{_pct(rate)}% × {_lei(ceiling)} + {_pct(upper)}% × {_lei(over)} (partea peste plafon)"
        )
        tax_note_en = (
            f"{_pct(rate)}% × {_lei_en(ceiling)} + {_pct(upper)}% × {_lei_en(over)} "
            "(the part above the ceiling)"
        )
    figures.append(
        _fig(
            "single_tax",
            rate_rule,
            tax_ytd,
            in_total=True,
            label_ro="Impozit unic, de la începutul anului",
            label_en="Single tax, year to date",
            note_ro=tax_note_ro,
            note_en=tax_note_en,
            needs_review=rate_rule.needs_review or not limits_known,
        )
    )
    used = None
    if limits_known:
        used = gross / ceiling
        left = max(ceiling - gross, ZERO)
        figures.append(
            _fig(
                "ceiling_left",
                ceiling_rule,
                left,
                label_ro=f"Rămas până la plafonul de {_lei(ceiling)} lei",
                label_en=f"Left before the {_lei_en(ceiling)} MDL ceiling",
                note_ro=f"Peste plafon, partea care îl depășește se impozitează cu {_pct(upper)}%.",
                note_en=f"Above the ceiling, the part over it is taxed at {_pct(upper)}%.",
            )
        )
        if over > 0:
            notes.append(
                Note(
                    "ceiling_over",
                    f"Ai depășit plafonul de {_lei(ceiling)} lei cu {_lei(over)} lei: partea "
                    f"peste plafon se impozitează cu {_pct(upper)}%.",
                    f"You are {_lei_en(over)} MDL over the {_lei_en(ceiling)} MDL ceiling: "
                    f"the part above it is taxed at {_pct(upper)}%.",
                    _cite(upper_rule),
                    review=False,
                )
            )
        elif used >= CEILING_WARN:
            notes.append(
                Note(
                    "ceiling_near",
                    f"Ai folosit {_pct(used.quantize(Decimal('0.01')))}% din plafonul de "
                    f"{_lei(ceiling)} lei; peste el cota devine {_pct(upper)}% pentru "
                    "partea care îl depășește.",
                    f"You have used {_pct(used.quantize(Decimal('0.01')))}% of the "
                    f"{_lei_en(ceiling)} MDL ceiling; above it the rate becomes "
                    f"{_pct(upper)}% on the part over it.",
                    _cite(ceiling_rule),
                    review=False,
                )
            )
    else:
        notes.append(_unknown_note(ceiling_rule, year))
        notes.append(_unknown_note(upper_rule, year))
        notes.append(
            Note(
                "rate_only",
                f"Am aplicat doar cota de {_pct(rate)}% la tot venitul; dacă venitul trece "
                "de plafonul (neconfirmat) impozitul real este mai mare.",
                f"Only the {_pct(rate)}% rate was applied to all the income; if income "
                "passes the (unconfirmed) ceiling the real tax is higher.",
                _cite(rate_rule),
            )
        )
    for key in ("split_bass", "split_aoam"):
        rule = rules.rule(f"antreprenor.{key}")
        figures.append(
            _fig(key, rule, round_lei(tax_ytd * rule.number), note_ro=rule.note_ro or "")
        )
    topup = rules.rule("antreprenor.aoam_topup")
    figures.append(_fig("aoam_topup", topup, None))
    notes.append(
        Note(
            "aoam_topup",
            "Dacă partea AOAM din impozitul plătit este sub prima fixă AOAM, se datorează o "
            "diferență. Suma de referință și termenul nu sunt confirmate, deci nu am adăugat "
            "nimic la total.",
            "If the AOAM share of the tax paid is below the fixed AOAM premium, a top-up is "
            "due. The reference amount and the due date are not confirmed, so nothing was "
            "added to the total.",
            _cite(topup),
        )
    )
    notes.append(
        Note(
            "sfs_notice",
            "Estimare: impozitul îl calculează SFS din datele băncii și ale echipamentului "
            "de casă și control și îl comunică prin avizul de plată. Suma din aviz este cea care contează; "
            "împărțirea pe luni de aici este a mea.",
            "An estimate: the tax service computes the tax from bank and cash-register data "
            "and sends it in the payment notice. The amount on the notice is the one that "
            "counts; the split by month here is mine.",
            _cite(rules.rule("antreprenor.notice_day")),
            review=False,
        )
    )
    vat = rules.rule("vat.threshold")
    if vat.number is not None and gross >= vat.number * CEILING_WARN:
        link = rules.rule("antreprenor.vat_cet18")
        notes.append(
            Note(
                "vat",
                f"Venitul se apropie de pragul de TVA de {_lei(vat.number)} lei sau l-a "
                "depășit. Cum se aplică pragul în acest regim nu este confirmat.",
                f"Income is near or over the VAT threshold of {_lei_en(vat.number)} MDL. "
                "How the threshold applies under this regime is not confirmed.",
                f"{_cite(vat)}; {_cite(link)}",
            )
        )
    notes += _expense_note(book, _cite(base)) + _fx_note(rules, book)
    missing_ro = ["diferența AOAM până la prima fixă (sumă neconfirmată)"]
    missing_en = ["the AOAM top-up to the fixed premium (amount not confirmed)"]
    if not limits_known:
        missing_ro.append("partea peste plafon (plafon și cotă neconfirmate)")
        missing_en.append("the part above the ceiling (ceiling and rate not confirmed)")
    return MdTaxes(
        year,
        "antreprenor",
        tuple(figures),
        tuple(months),
        tax_ytd,
        True,
        tuple(notes),
        ceiling=ceiling,
        ceiling_used=used,
        missing_ro=tuple(missing_ro),
        missing_en=tuple(missing_en),
    )


def _activ_indep(book: MdBook, rules: MdRules, profile: Profile) -> MdTaxes:
    year, gross = book.year, book.gross_income
    missing = _Missing()
    rate_rule, min_rule = rules.rule("activ_indep.rate"), rules.rule("activ_indep.minimum")
    ceiling_rule = rules.rule("activ_indep.ceiling")
    notes: list[Note] = []
    figures = [
        _fig(
            "income",
            rate_rule,
            gross,
            label_ro="Venit (vânzări brute)",
            label_en="Income (gross sales)",
            note_ro="",
            note_en="",
        )
    ]
    rate, minimum = rate_rule.number, min_rule.number
    if rate is None or minimum is None:
        missing.add("impozitul (cotă neconfirmată)", "the tax (rate not confirmed)")
        figures.append(_fig("tax", rate_rule, None, in_total=True))
        notes.append(_unknown_note(rate_rule, year))
        if minimum is None:
            notes.append(_unknown_note(min_rule, year))
    else:
        computed = round_lei(gross * rate)
        tax = max(computed, minimum)
        note_ro = f"{_pct(rate)}% × {_lei(gross)} = {_lei(computed)}"
        note_en = f"{_pct(rate)}% × {_lei_en(gross)} = {_lei_en(computed)}"
        if computed < minimum:
            note_ro += f", sub minimul de {_lei(minimum)} lei pe an: se datorează minimul"
            note_en += f", below the yearly minimum of {_lei_en(minimum)} MDL: the minimum is due"
        figures.append(
            _fig(
                "tax",
                rate_rule,
                tax,
                in_total=True,
                label_ro="Impozit pe venit din activitate independentă",
                label_en="Income tax on independent activity",
                note_ro=note_ro,
                note_en=note_en,
            )
        )
    used = None
    ceiling = ceiling_rule.number
    if ceiling is not None:
        used = gross / ceiling
        figures.append(
            _fig(
                "ceiling_left",
                ceiling_rule,
                max(ceiling - gross, ZERO),
                label_ro=f"Rămas până la plafonul de {_lei(ceiling)} lei",
                label_en=f"Left before the {_lei_en(ceiling)} MDL ceiling",
            )
        )
        if used >= CEILING_WARN:
            notes.append(
                Note(
                    "ceiling_near",
                    f"Ai folosit {_pct(used.quantize(Decimal('0.01')))}% din plafonul de "
                    f"{_lei(ceiling)} lei (plafon neconfirmat). Ce se întâmplă peste el nu "
                    "apare în sursele consultate.",
                    f"You have used {_pct(used.quantize(Decimal('0.01')))}% of the "
                    f"{_lei_en(ceiling)} MDL ceiling (unconfirmed). What happens above it "
                    "is not in the sources consulted.",
                    _cite(ceiling_rule),
                )
            )
    else:
        notes.append(_unknown_note(ceiling_rule, year))
    aoam_figures, aoam_notes = _reduced_aoam(
        rules, rules.rule("aoam.reduced_retail"), rules.rule("aoam.reduced_group"), missing
    )
    figures += aoam_figures
    notes += aoam_notes
    cnas = rules.rule("activ_indep.cnas")
    if profile.pensioner:
        exempt = rules.rule("patenta.cnas_exempt")
        figures.append(
            _fig(
                "cnas",
                cnas,
                ZERO,
                label_ro="Contribuția fixă CNAS: scutit (pensionar sau persoană cu dizabilități)",
                label_en="CNAS fixed contribution: exempt (pensioner or person with disabilities)",
                legal_ref=exempt.legal_ref,
            )
        )
    else:
        figures.append(_fig("cnas", cnas, cnas.number, in_total=True, needs_review=True))
        if cnas.number is None:
            notes.append(_unknown_note(cnas, year))
            missing.add(
                "contribuția fixă CNAS (sumă neconfirmată)",
                "the CNAS fixed contribution (amount not confirmed)",
            )
    closed = rules.rule("activ_indep.registration_closed")
    notes.append(Note("closed", closed.label_ro + ".", closed.label_en + ".", _cite(closed), False))
    notes += _expense_note(book, _cite(rate_rule)) + _fx_note(rules, book)
    return MdTaxes(
        year,
        "activ_indep",
        tuple(figures),
        (),
        _total(figures),
        bool(missing),
        tuple(notes),
        ceiling=ceiling,
        ceiling_used=used,
        missing_ro=tuple(missing.ro),
        missing_en=tuple(missing.en),
    )


def _patenta(book: MdBook, rules: MdRules, profile: Profile) -> MdTaxes:
    year = book.year
    notes: list[Note] = []
    figures = [
        _plain("income", "Vânzări încasate (notate)", "Sales received (noted)", book.gross_income),
        replace(
            _plain(
                "patent_fees_paid",
                "Taxe de patentă plătite (notate de tine)",
                "Patent fees paid (noted by you)",
                book.patent_fees_paid,
            ),
            in_total=True,
        ),
        _fig("patent_fee_due", rules.rule("patenta.fees"), None),
    ]
    monthly, annual = rules.rule("cnas.fixed_monthly"), rules.rule("cnas.fixed_annual")
    exempt = rules.rule("patenta.cnas_exempt")
    if profile.pensioner:
        figures.append(
            _fig(
                "cnas",
                exempt,
                ZERO,
                label_ro="Contribuția fixă CNAS: scutit (pensionar sau persoană cu dizabilități)",
                label_en="CNAS fixed contribution: exempt (pensioner or person with disabilities)",
            )
        )
    else:
        figures.append(_fig("cnas_month", monthly, monthly.number))
        figures.append(
            _fig(
                "cnas_year",
                annual,
                annual.number,
                in_total=True,
                label_ro="Contribuția fixă CNAS dacă patenta este valabilă tot anul (12 luni)",
                label_en="CNAS fixed contribution if the patent is valid all year (12 months)",
            )
        )
        if annual.number is None:
            notes.append(_unknown_note(annual, year))
    missing = _Missing()
    missing.add(
        "taxa patentei pentru lunile pe care nu le-ai trecut (taxa lunară nu apare în surse)",
        "the patent fee for the months you have not recorded (the monthly fee is not in the "
        "sources)",
    )
    if not profile.pensioner:
        if annual.number is None:
            missing.add(
                "contribuția fixă CNAS (sumă neconfirmată)",
                "the CNAS fixed contribution (amount not confirmed)",
            )
        else:
            missing.add(
                "CNAS socotit pentru 12 luni de valabilitate (1/12 pe lună)",
                "CNAS counted for 12 months of validity (1/12 a month)",
            )
    aoam_figures, aoam_notes = _reduced_aoam(
        rules, rules.rule("patenta.aoam_tier"), rules.rule("aoam.reduced_group"), missing
    )
    figures += aoam_figures
    notes += aoam_notes
    notes.append(
        Note(
            "patent_partial",
            "Totalul este parțial: adună taxele de patentă trecute de tine, contribuția CNAS "
            "pentru 12 luni și prima AOAM redusă. Taxa lunară a patentei și limita vânzărilor "
            "nu apar în sursele consultate.",
            "The total is partial: it adds the patent fees you recorded, the CNAS contribution "
            "for 12 months and the reduced AOAM premium. The monthly patent fee and the sales "
            "limit are not in the sources consulted.",
            _cite(rules.rule("patenta.fees")),
        )
    )
    if "patenta.renewal" in rules.rules:
        renewal = rules.rule("patenta.renewal")
        notes.append(
            Note("renewal", renewal.label_ro + ".", renewal.label_en + ".", _cite(renewal))
        )
    notes += _expense_note(book, _cite(rules.rule("patenta.law"))) + _fx_note(rules, book)
    return MdTaxes(
        year,
        "patenta",
        tuple(figures),
        (),
        _total(figures),
        True,
        tuple(notes),
        missing_ro=tuple(missing.ro),
        missing_en=tuple(missing.en),
    )


def _income_tax_block(
    rules: MdRules, base: Decimal, use_exemption: bool, base_rule: Rule
) -> tuple[list[Figure], list[Note]]:
    """Personal exemption, taxable income and 12% tax on ``base`` (never below zero)."""
    rate, exemption = rules.rule("income_tax.rate"), rules.rule("exemption.personal")
    cap = rules.rule("exemption.income_cap")
    figures: list[Figure] = []
    notes: list[Note] = []
    allowed = ZERO
    limit = cap.number
    if use_exemption and limit is not None and base >= limit:
        # At or above the cap no exemption is given (the higher tax is the safe side).
        at_cap = base == limit
        figures.append(
            _fig(
                "exemption",
                exemption,
                ZERO,
                needs_review=True,
                label_ro="Scutire personală: nu se acordă de la venitul impozabil de "
                f"{_lei(limit)} lei",
                label_en="Personal exemption: not given from a taxable income of "
                f"{_lei_en(limit)} MDL",
                legal_ref=cap.legal_ref,
                note_ro="",
                note_en="",
            )
        )
        notes.append(
            Note(
                "exemption_at_cap" if at_cap else "exemption_lost",
                (
                    f"Venitul tău impozabil este exact {_lei(limit)} lei: nu am aplicat "
                    f"scutirea personală de {_lei(exemption.number)} lei. Dacă textul legii "
                    "spune „nu depășește”, scutirea ți se cuvine și impozitul este mai mic cu "
                    f"{_lei(round_lei(exemption.number * rate.number))} lei."
                    if at_cap
                    else f"Venitul impozabil a ajuns la plafonul de {_lei(limit)} lei: "
                    f"scutirea personală de {_lei(exemption.number)} lei nu se mai acordă."
                ),
                (
                    f"Your taxable income is exactly {_lei_en(limit)} MDL: the personal "
                    f"exemption of {_lei_en(exemption.number)} MDL was not applied. If the "
                    'law says "not exceeding", you are entitled to it and the tax is '
                    f"{_lei_en(round_lei(exemption.number * rate.number))} MDL lower."
                    if at_cap
                    else f"Taxable income has reached the cap of {_lei_en(limit)} MDL: the "
                    f"personal exemption of {_lei_en(exemption.number)} MDL is no longer given."
                ),
                _cite(cap),
            )
        )
    elif use_exemption:
        allowed = exemption.number
        figures.append(_fig("exemption", exemption, allowed, needs_review=limit is None))
        if limit is None:
            notes.append(
                Note(
                    "exemption_cap",
                    "Am aplicat scutirea personală fără plafon de venit. " + cap.note_ro,
                    "The personal exemption was applied without an income cap. " + cap.note_en,
                    _cite(cap),
                )
            )
    taxable = max(base - allowed, ZERO)
    figures.append(
        Figure(
            "taxable",
            "Venit impozabil",
            "Taxable income",
            taxable,
            base_rule.legal_ref,
            base_rule.confidence,
            base_rule.needs_review,
        )
    )
    figures.append(
        _fig(
            "income_tax",
            rate,
            round_lei(taxable * rate.number),
            in_total=True,
            label_ro="Impozit pe venit",
            label_en="Income tax",
            note_ro=f"{_pct(rate.number)}% × {_lei(taxable)}",
            note_en=f"{_pct(rate.number)}% × {_lei_en(taxable)}",
            needs_review=rate.needs_review or base_rule.needs_review,
        )
    )
    return figures, notes


def _ii(book: MdBook, rules: MdRules) -> MdTaxes:
    year = book.year
    base_rule, limits = rules.rule("ii.base"), rules.rule("ii.expenses")
    net = book.gross_income - book.expenses_deducted
    figures = [
        _plain("income", "Venit încasat", "Income received", book.gross_income),
        Figure(
            "expenses_deducted",
            "Cheltuieli cu document, scăzute la valoarea integrală",
            "Documented expenses, deducted at face value",
            book.expenses_deducted,
            limits.legal_ref,
            limits.confidence,
            True,
            limits.note_ro,
            limits.note_en,
        ),
        _plain(
            "expenses_not_deducted",
            "Cheltuieli nescăzute (fără document sau personale)",
            "Expenses not deducted (no document, or personal)",
            book.expenses_not_deducted,
        ),
        Figure(
            "net",
            "Venit minus cheltuieli scăzute",
            "Income minus deducted expenses",
            net,
            base_rule.legal_ref,
            base_rule.confidence,
            base_rule.needs_review,
        ),
    ]
    notes: list[Note] = []
    if net < 0:
        notes.append(
            Note(
                "loss",
                "Cheltuielile scăzute depășesc venitul: impozitul este 0. Ce se întâmplă cu "
                "pierderea nu apare în sursele consultate.",
                "Deducted expenses exceed income: the tax is 0. What happens to the loss is "
                "not in the sources consulted.",
                _cite(base_rule),
            )
        )
    block, block_notes = _income_tax_block(rules, net, True, base_rule)
    figures += block
    notes += block_notes
    notes.append(
        Note(
            "ii_exemption",
            "Dacă fondatorul unei întreprinderi individuale poate folosi scutirea personală "
            "în declarația anuală nu este lămurit în sursele consultate.",
            "Whether the founder of an individual enterprise may use the personal exemption in "
            "the annual return is not settled in the sources consulted.",
            _cite(rules.rule("exemption.personal")),
        )
    )
    missing = _Missing()
    cnas, cnas_ii = rules.rule("cnas.fixed_annual"), rules.rule("ii.cnas")
    partial = cnas.number is None
    figures.append(
        _fig(
            "cnas",
            cnas,
            cnas.number,
            in_total=True,
            needs_review=cnas.needs_review or cnas_ii.needs_review,
            legal_ref=cnas_ii.legal_ref,
            confidence=cnas_ii.confidence,
            note_ro=(cnas.note_ro + " " + cnas_ii.note_ro).strip(),
            note_en=(cnas.note_en + " " + cnas_ii.note_en).strip(),
        )
    )
    if partial:
        notes.append(_unknown_note(cnas, year))
        missing.add(
            "contribuția fixă CNAS (sumă neconfirmată)",
            "the CNAS fixed contribution (amount not confirmed)",
        )
    aoam_figures, aoam_notes = _reduced_aoam(
        rules, rules.rule("aoam.reduced_retail"), rules.rule("ii.aoam_discount"), missing
    )
    figures += aoam_figures
    notes += aoam_notes
    ivao = rules.rule("ii.ivao")
    notes.append(
        Note(
            "ivao",
            f"{ivao.label_ro}: {ivao.note_ro}",
            f"{ivao.label_en}: {ivao.note_en}",
            _cite(ivao),
        )
    )
    vat = rules.rule("vat.threshold")
    if vat.number is not None and book.gross_income >= vat.number * CEILING_WARN:
        notes.append(
            Note(
                "vat",
                f"Venitul se apropie de pragul de înregistrare ca plătitor de TVA "
                f"({_lei(vat.number)} lei) sau l-a depășit.",
                f"Income is near or over the VAT registration threshold "
                f"({_lei_en(vat.number)} MDL).",
                _cite(vat),
                review=vat.needs_review,
            )
        )
    accounting = rules.rule("ii.accounting")
    notes.append(
        Note(
            "accounting",
            f"{accounting.label_ro}: {accounting.note_ro}",
            f"{accounting.label_en}: {accounting.note_en}",
            _cite(accounting),
        )
    )
    notes += _fx_note(rules, book)
    return MdTaxes(
        year,
        "ii",
        tuple(figures),
        (),
        _total(figures),
        bool(missing),
        tuple(notes),
        missing_ro=tuple(missing.ro),
        missing_en=tuple(missing.en),
    )


def exemption_used_at_work(profile: Profile) -> bool:
    """CET18 only: the personal exemption was already used at a workplace this year.
    None, not asked, counts as not used."""
    return profile.exemption_used_at_work is True


def _cet18(book: MdBook, rules: MdRules, profile: Profile) -> MdTaxes:
    """Two facts are kept apart: whether the personal exemption was already used at a
    workplace, and whether the person is already medically insured."""
    year = book.year
    base_rule = rules.rule("cet18.base")
    used_at_work = exemption_used_at_work(profile)
    insured = profile.has_other_insurance
    missing = _Missing()
    figures = [_plain("income", "Venit încasat", "Income received", book.gross_income)]
    block, notes = _income_tax_block(rules, book.gross_income, not used_at_work, base_rule)
    figures += block
    if used_at_work:
        rule = rules.rule("cet18.employee")
        notes.append(
            Note(
                "employee",
                f"{rule.label_ro}. {rule.note_ro}",
                f"{rule.label_en}. {rule.note_en}",
                _cite(rule),
            )
        )
    if insured:
        rule = rules.rule("cet18.insured")
        figures.append(
            _fig(
                "aoam",
                rule,
                ZERO,
                label_ro="Prima AOAM: nu se datorează (ești deja asigurat medical)",
                label_en="AOAM premium: none is due (you are already medically insured)",
            )
        )
    else:
        rule = rules.rule("cet18.aoam")
        figures.append(_fig("aoam", rule, None))
        notes.append(
            Note(
                "aoam_unsettled",
                f"{rule.label_ro}: {rule.note_ro}",
                f"{rule.label_en}: {rule.note_en}",
                _cite(rule),
            )
        )
        missing.add(
            "prima AOAM, dacă nu ești asigurat (sumă nelămurită)",
            "the AOAM premium, if you are not insured (amount not settled)",
        )
    no_cnas = rules.rule("cet18.no_cnas")
    figures.append(
        _fig(
            "cnas",
            no_cnas,
            ZERO,
            label_ro="CNAS pe venitul din CET18: nu se datorează",
            label_en="CNAS on CET18 income: none is due",
        )
    )
    position = rules.rule("cet18.position")
    notes.append(
        Note(
            "position",
            position.label_ro + ".",
            position.label_en + ".",
            _cite(position),
            review=False,
        )
    )
    unregistered = rules.rule("cet18.unregistered")
    notes.append(
        Note(
            "unregistered",
            unregistered.label_ro + ".",
            unregistered.label_en + ".",
            _cite(unregistered),
        )
    )
    notes += _expense_note(book, _cite(base_rule)) + _fx_note(rules, book)
    return MdTaxes(
        year,
        "cet18",
        tuple(figures),
        (),
        _total(figures),
        bool(missing),
        tuple(notes),
        missing_ro=tuple(missing.ro),
        missing_en=tuple(missing.en),
    )


# --------------------------------------------------------------------------- deadlines


def _next_yearly(today: dt.date, month: int, day: int) -> dt.date:
    this_year = dt.date(today.year, month, day)
    return this_year if today <= this_year else dt.date(today.year + 1, month, day)


def _year_books(records: Sequence[Record], profile: Profile, year: int) -> MdTaxes:
    scoped = replace(profile, tax_year=year)
    return estimate_taxes(build_fiscal_register(records, scoped), scoped)


def _yearly_return(
    records: Sequence[Record], profile: Profile, today: dt.date, key: str, tax_key: str
) -> list[Deadline]:
    """A return due once a year for the income of the year before."""
    out: list[Deadline] = []
    for income_year in (today.year - 1, today.year):
        rules = _rules(income_year)
        if rules is None:
            continue
        rule = rules.rule(key)
        month, day = rule.month_day
        due = dt.date(income_year + 1, month, day)
        if due < today:
            continue
        figure = _year_books(records, profile, income_year).figure(tax_key)
        out.append(
            Deadline(
                due,
                f"{rule.label_ro} (venitul din {income_year})",
                f"{rule.label_en} (income of {income_year})",
                rule.legal_ref,
                rule.confidence,
                rule.needs_review,
                figure.amount if figure else None,
            )
        )
        break
    return out


def _aoam_deadline(today: dt.date, amount_key: str | None, named: bool = True) -> list[Deadline]:
    """31 March: the last day for a reduced AOAM premium of that year."""
    probe = _rules(today.year)
    if probe is None:
        return []
    month, day = probe.rule("aoam.reduced_deadline").month_day
    due = _next_yearly(today, month, day)
    rules = _rules(due.year)
    if rules is None:
        return [
            Deadline(
                due,
                f"Prima AOAM pentru {due.year}: nu am încă regulile anului {due.year}",
                f"AOAM premium for {due.year}: the {due.year} rules are not loaded yet",
                probe.rule("aoam.reduced_deadline").legal_ref,
                "UNCONFIRMED",
                True,
            )
        ]
    rule = rules.rule("aoam.reduced_deadline")
    amount_rule = rules.rule(amount_key) if amount_key else None
    label_ro = f"Prima AOAM pentru {due.year}: după această zi nu se mai aplică reduceri"
    label_en = f"AOAM premium for {due.year}: no reductions apply after this day"
    review = rule.needs_review
    if amount_rule is not None:
        label_ro += f" ({amount_rule.label_ro})" if named else " (prima redusă)"
        label_en += f" ({amount_rule.label_en})" if named else " (the reduced premium)"
        review = review or amount_rule.needs_review or not named
    return [
        Deadline(
            due,
            label_ro,
            label_en,
            rule.legal_ref,
            rule.confidence,
            review,
            amount_rule.number if amount_rule else None,
        )
    ]


def _unconfirmed_amount(rule: Rule, year: int) -> tuple[str, str]:
    """Text added to a deadline whose amount is not known for ``year``."""
    if rule.number is not None:
        return "", ""
    return (
        f" Suma pentru {year} nu este confirmată. {rule.note_ro}".rstrip(),
        f" The {year} amount is not confirmed. {rule.note_en}".rstrip(),
    )


def _cnas_monthly(today: dt.date, more_ro: str = "", more_en: str = "") -> list[Deadline]:
    """The fixed CNAS contribution of a month, due on a day of the following month."""
    current = _rules(today.year)
    schedule = current.rule("cnas.schedule")
    day = int(schedule.number)
    if today.day <= day:
        period = (
            dt.date(today.year - 1, 12, 1)
            if today.month == 1
            else dt.date(today.year, today.month - 1, 1)
        )
    else:
        period = dt.date(today.year, today.month, 1)
    rules = _rules(period.year)
    monthly = rules.rule("cnas.fixed_monthly") if rules is not None else None
    stamp = f"{period.month:02d}.{period.year}"
    ro = en = ""
    if monthly is None:
        ro = f" Nu am regulile anului {period.year}."
        en = f" The {period.year} rules are not loaded."
    else:
        ro, en = _unconfirmed_amount(monthly, period.year)
    return [
        Deadline(
            _payment_due(period.year, period.month, day),
            f"Contribuția fixă CNAS pentru luna {stamp}{more_ro}" + (f".{ro}" if ro else ""),
            f"CNAS fixed contribution for month {stamp}{more_en}" + (f".{en}" if en else ""),
            schedule.legal_ref,
            schedule.confidence,
            True,
            monthly.number if monthly is not None else None,
        )
    ]


def deadlines(records: Sequence[Record], profile: Profile, today: dt.date) -> tuple[Deadline, ...]:
    """The next payment and filing dates for the user's regime, soonest first.

    Dated lines come from rules that give a date; a line with ``date=None`` says that
    the sources consulted give no date for that obligation.
    """
    regime = profile.regime
    out: list[Deadline] = []
    current = _rules(today.year)
    if regime not in REGIMES or current is None:
        return ()
    if regime == "antreprenor":
        pay, notice = (
            current.rule("antreprenor.payment_day"),
            current.rule("antreprenor.notice_day"),
        )
        day = int(pay.number)
        if today.day <= day:
            period = (
                dt.date(today.year - 1, 12, 1)
                if today.month == 1
                else dt.date(today.year, today.month - 1, 1)
            )
        else:
            period = dt.date(today.year, today.month, 1)
        due = _payment_due(period.year, period.month, day)
        amount = None
        nothing_ro = nothing_en = ""
        if has_year(period.year):
            taxes = _year_books(records, profile, period.year)
            amount = next((m.tax for m in taxes.months if m.month == period.month), None)
            if amount is None:
                nothing_ro = " — nicio încasare trecută în această lună, deci nimic de plătit"
                nothing_en = " — no income recorded for this month, so nothing to pay"
        stamp = f"{period.month:02d}.{period.year}"
        out.append(
            Deadline(
                due,
                f"Impozit unic pentru luna {stamp}: avizul SFS vine până pe "
                f"{int(notice.number)}, plata până pe {day}{nothing_ro}",
                f"Single tax for month {stamp}: the tax service's notice comes by the "
                f"{int(notice.number)}th, payment by the {day}th{nothing_en}",
                pay.legal_ref,
                pay.confidence,
                pay.needs_review,
                amount,
            )
        )
        topup = current.rule("antreprenor.aoam_topup")
        out.append(
            Deadline(
                None,
                topup.label_ro + ": termen neconfirmat",
                topup.label_en + ": due date not confirmed",
                topup.legal_ref,
                topup.confidence,
                True,
            )
        )
    elif regime == "activ_indep":
        out += _yearly_return(records, profile, today, "activ_indep.return", "tax")
        out += _aoam_deadline(today, "aoam.reduced_retail")
        if not profile.pensioner:
            out += _cnas_monthly(today)
    elif regime == "patenta":
        out += _aoam_deadline(today, "patenta.aoam_tier")
        if not profile.pensioner:
            out += _cnas_monthly(
                today,
                " (pentru fiecare lună de valabilitate a patentei)",
                " (for each month the patent is valid)",
            )
    elif regime == "ii":
        out += _yearly_return(records, profile, today, "ii.return", "income_tax")
        out += _aoam_deadline(today, "aoam.reduced_retail", named=False)
        out += _cnas_monthly(today)
    elif regime == "cet18":
        out += _yearly_return(records, profile, today, "cet18.deadline", "income_tax")
        if not profile.has_other_insurance:
            out += _aoam_deadline(today, None)
    elif regime == REGIME_IT_PARK:
        from app.pfa.md import itpark

        out += itpark.deadlines(records, profile, today)
    dated = sorted((d for d in out if d.date is not None), key=lambda d: d.date)
    return tuple(dated + [d for d in out if d.date is None])
