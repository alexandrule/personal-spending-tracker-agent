"""Moldova: a resident of an information technology park (regime ``rezident_it_park``).

The single tax of Fiscal Code Titlul X: for each calendar month, the rate (7%) on the
month's sales revenue, but not less than the minimum (a share of the forecast average
salary for each employee who worked at least one day in the month under an employment
contract). Declared and paid by the company on the IU17 by the 25th of the next month.

What is kept here, from what the user writes:

- sales revenue, by the month of the invoice (the base is revenue recorded in the
  accounts, not money received), optionally marked "altă activitate" (not from the
  park's eligible activities) to follow the 70% condition;
- money received for an invoice that is already recorded: kept, never added to revenue;
- salaries paid and other payments: notes that do not change the single tax;
- dividends taken by the owner: kept apart, with the withholding the rules give; never
  added to the single tax.

Every figure comes from ``app/pfa/md/rules/<year>.json`` with its reference; a rule whose
value is null computes nothing. A resident company keeps its own accounting and files the
IU17 itself: everything here is a working record and an estimate.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from app.pfa.md.rules import MdRules, Rule, has_year, load_rules
from app.pfa.rules import normalize_text
from app.pfa.rules_money import ZERO, fmt_date_long, round_lei
from app.pfa.types import Entry, Profile, ReadResult, Record, Treatment

REGIME = "rezident_it_park"
P = REGIME + "."
PREFIX = "md_itp_"
CAT_REVENUE = "md_itp_venit"  # sales revenue from the park's eligible activities
CAT_REVENUE_OTHER = "md_itp_venit_alt"  # sales revenue the user marked "altă activitate"
CAT_RECEIPT = "md_itp_incasare"  # money received for an invoice already recorded
CAT_DIVIDEND = "md_itp_dividend"
CAT_SALARY = "md_itp_salarii"
CAT_NOTE = "md_itp_nota"  # any other payment: a note
# Money that is not sales revenue whichever way it moved: a loan, the owner's own money,
# a refund, interest. Shown in the journal, added nowhere.
CAT_OUTSIDE = "md_itp_alt"
REVENUE = (CAT_REVENUE, CAT_REVENUE_OTHER)
NOT_ADDED = (CAT_RECEIPT, CAT_OUTSIDE)  # shown in the journal with empty amount columns
ANSWER_NEW = "itp_new"
ANSWER_PAID = "itp_paid"
ANSWER_OUTSIDE = "itp_outside"

NATURE = {
    CAT_REVENUE: ("venit din vânzări (facturat)", "sales revenue (invoiced)"),
    CAT_REVENUE_OTHER: (
        "venit din vânzări (facturat), altă activitate",
        "sales revenue (invoiced), other activity",
    ),
    CAT_RECEIPT: (
        "încasare, factură deja trecută: nu se adună",
        "receipt for a recorded invoice: not added",
    ),
    CAT_DIVIDEND: ("dividende", "dividends"),
    CAT_SALARY: ("salarii, notă", "salaries, note"),
    CAT_NOTE: ("plată, notă", "payment, note"),
    CAT_OUTSIDE: ("nu este venit din vânzări, notă", "not sales revenue, note"),
}
JOURNAL_INCOME_HEADING = "Venit din vânzări, facturat (lei) / Sales revenue, invoiced (MDL)"
JOURNAL_EXPENSE_HEADING = "Plăți, note (lei) / Payments, notes (MDL)"
# The description the reader gives to money that is not sales revenue; the treatment
# functions recognise it.
OUTSIDE_MARK = "Nu este venit din vânzări"
_OUTSIDE_MARK = re.compile(r"^nu este venit din vanzari\b")
# The shared reader's questions that, for a company, need no answer: whichever way the
# money moved it is not sales revenue and the single tax does not change.
_SHARED_OUTSIDE = {
    "nonbiz": (
        "restituire sau alt venit care nu vine din vânzări",
        "a refund or other non-sales money",
    ),
    "direction_loan": ("împrumut sau credit", "a loan"),
    "direction_own": (
        "bani proprii puși în societate",
        "the owner's own money put into the company",
    ),
    "direction_interest": ("dobândă", "interest"),
}
_INTERNAL_RO = (
    "Pare o mișcare între conturile societății (transfer, schimb valutar, retragere sau "
    "depunere de numerar): nu este nici venit din vânzări, nici plată. N-am trecut nimic și "
    "impozitul unic nu se schimbă."
)
_INTERNAL_EN = (
    "This looks like money moved between the company's own accounts (transfer, exchange, "
    "cash withdrawal or deposit): neither sales revenue nor a payment. Nothing was recorded "
    "and the single tax does not change."
)
INTERNAL_REPLY = (_INTERNAL_RO, _INTERNAL_EN)
_OUTSIDE_NOTE_RO = (
    "Împrumuturile, banii proprii puși în societate, restituirile și dobânzile nu sunt venit "
    "din vânzări. Dacă este de fapt plata unui client, șterge cu /anuleaza și scrie „am "
    "facturat …”."
)
_OUTSIDE_NOTE_EN = (
    "Loans, the owner's own money put into the company, refunds and interest are not sales "
    "revenue. If this is in fact a client's payment, remove it with /undo and write "
    '"invoiced …".'
)
CURRENCY_ASSUMED = (
    "Mesajul nu spune moneda: am luat suma în lei (MDL).",
    "The message names no currency: the amount was taken in lei (MDL).",
)
_FROM_SOMEONE = re.compile(r"\b(?:de la|from)\b")
_CURRENCY_WORD = re.compile(
    r"\b(?:lei|leu|mdl|eur|euro|usd|dolari?|dollars?|ron|gbp|chf|uah|rub|pln)\b|[$€£]"
)

# All patterns run on ``normalize_text`` output: lower case, no diacritics, punctuation
# turned into spaces ("invoice #14" -> "invoice 14", "ne-a plătit" -> "ne a platit").
_DIVIDEND = re.compile(r"\bdividend")
_SALARY = re.compile(r"\b(?:salari\w*|salary|salaries|payroll|wages?|lefuri\w*|leafa)\b")
_ISSUED = re.compile(
    r"\b(?:am facturat|facturat\w*|am emis|emis[ae]? (?:o )?factur\w+|invoiced|billed|"
    r"(?:issued|raised|sent) (?:an? |the )?invoice)\b"
)
# "factura 12 către Acme", "invoice #14 to Initech": an invoice named with its client.
_INVOICE_TO = re.compile(
    r"\b(?:factur\w+|invoice) (?:nr |no )?\w*\d\w* (?:din \S+(?: \S+){0,2} )?"
    r"(?:catre|pentru|lui|to|for)\b"
)
_RECEIVED = re.compile(
    r"\b(?:am primit|primit\w*|am incasat|incasat\w*|incasare\w*|a platit|au platit|"
    r"a achitat|au achitat|au intrat|a intrat|received|payment from|got paid|paid us|"
    r"paid me|incoming)\b"
)
_WE_PAID = re.compile(r"\b(?:am platit|am achitat|am cumparat|i paid|we paid|paid for|bought)\b")
_OTHER_ACTIVITY = re.compile(
    r"\b(?:alta activitate|alte activitati|other activity|other activities|non it|"
    r"neeligibil\w*|non eligible|not eligible)\b"
)
# Money that is not the company's revenue whoever sent it: the shared reader's question
# about it stands.
_NOT_REVENUE = re.compile(
    r"\b(?:cadou\w*|gift|imprumut\w*|loan|credit|restitui\w+|refund\w*|rambursare\w*|"
    r"dobanda|dobanzi|interest|capital social|aport\w*)\b"
)
_PROFIT_YEAR = re.compile(
    r"\bprofit\w*\s+(?:(?:din|pe|anului|anul|an|of|for|from|year)\s+)*(20\d\d)\b"
)

Q_RECEIPT = (
    "Ce este această sumă? Venitul se numără o singură dată, în luna facturii.",
    "What is this amount? Revenue is counted once, in the month of the invoice.",
)
CHOICES_RECEIPT = (
    (ANSWER_NEW, "Factură nouă (venit din vânzări)", "New invoice (sales revenue)"),
    (
        ANSWER_PAID,
        "Încasarea unei facturi deja trecute (nu schimbă impozitul)",
        "Payment of an invoice already recorded (does not change the tax)",
    ),
    (
        ANSWER_OUTSIDE,
        "Nu este venit (împrumut, bani proprii, restituire)",
        "Not revenue (loan, own money, refund)",
    ),
)


@dataclass(frozen=True)
class ItpTreatment(Treatment):
    """A treatment with the one-tap answers and the short lines the bot shows."""

    choices: tuple[tuple[str, str, str], ...] = ()
    reply_notes_ro: tuple[str, ...] = ()
    reply_notes_en: tuple[str, ...] = ()
    # The tax does not depend on cash or bank: the bot does not ask to confirm "bank".
    payment_irrelevant: bool = True


@dataclass(frozen=True)
class Dividend:
    date: dt.date
    amount: Decimal  # as recorded, taken as the gross dividend
    description: str
    profit_year: int | None  # the year whose profit is distributed, when the user said it


@dataclass(frozen=True)
class DividendTax:
    dividend: Dividend
    rate: Decimal | None  # None: the rate depends on the profit year, which is not known
    withholding: Decimal | None
    legal_ref: str
    needs_review: bool
    # Both possible amounts when the profit year is not known: ((rate, amount), ...)
    options: tuple[tuple[Decimal, Decimal], ...] = ()


@dataclass(frozen=True)
class ItpBook:
    """The year of an IT Park resident, from the records (inside ``MdBook.itp``)."""

    revenue: tuple[Decimal, ...]  # 12 values: all sales revenue, by month of the invoice
    revenue_other: tuple[Decimal, ...]  # 12 values: the part marked "altă activitate"
    receipts: Decimal  # money received for invoices already recorded (not revenue)
    receipts_count: int
    dividends: tuple[Dividend, ...]
    salaries: Decimal
    other_payments: Decimal
    first_period: tuple[int, int] | None = None  # (year, month) of the earliest record
    outside: Decimal = ZERO  # loans, own money, refunds, interest: not revenue, not payments
    outside_count: int = 0


@dataclass(frozen=True)
class ItpMonth:
    month: int
    revenue: Decimal
    revenue_other: Decimal
    percent_tax: Decimal  # rate × revenue
    employees: int | None  # None: the user never said how many
    employees_assumed: bool  # the number was stated for a later month and carried back
    minimum: Decimal | None  # None: not computed (headcount or parameter unknown)
    tax: Decimal  # what is due for the month (the rate leg alone when the minimum is unknown)
    applies: str  # "percent", "minimum", "nothing", "percent_only"
    due: dt.date  # the statutory date: day 25 of the following month
    due_working: dt.date  # the same, moved to Monday when it falls on a weekend
    revenue_ytd: Decimal
    tax_ytd: Decimal
    in_progress: bool = False  # the month of ``Profile.today``: not over yet
    rate: Decimal = ZERO  # the rate applied to the revenue
    per_employee: Decimal | None = None  # the minimum for one employee


# --------------------------------------------------------------------------- reading


def reread(text: str, result: ReadResult) -> ReadResult:
    """The shared reader's result, as a company owner means it.

    The shared reader thinks of a freelancer on a cash basis: it asks whether an invoice
    was collected and reads "factura 12 către Acme" as a payment. For a park resident an
    invoice issued is revenue, salaries and dividends are payments made by the company,
    and money received is settled by one tap (``classify_income``). Anything else is
    returned unchanged.
    """
    if len(result.entries) != 1:
        return result
    entry = result.entries[0]
    words = normalize_text(text or entry.raw)
    shared = _shared_question(result)
    if shared == "internal":
        return ReadResult("unsure", (), INTERNAL_REPLY[0], INTERNAL_REPLY[1])
    if _DIVIDEND.search(words):
        described = entry.description or "Dividende"
        return ReadResult("entries", (replace(entry, kind="expense", description=described),))
    if _SALARY.search(words):
        described = entry.description or "Salarii"
        return ReadResult("entries", (replace(entry, kind="expense", description=described),))
    if invoice_issued(words):
        described = entry.description or ""
        plain = normalize_text(described)
        # The shared reader calls money in "Încasare <client>": an invoice issued is not one.
        generic = plain.startswith(("incasare", "receipt", "payment"))
        if generic or not re.search(r"\bfactur|\binvoice", plain):
            parts = ("Factură", entry.doc_number, entry.counterparty)
            named = " ".join(part for part in parts if part)
            if not described or described == entry.counterparty or generic:
                described = named
            elif entry.counterparty:
                described = f"{named} · {described}"
            else:
                described = f"{named} {described}"
        return ReadResult(
            "entries",
            (replace(entry, kind="income", doc_type="factura", description=described),),
        )
    if _only_names_a_party(entry, result, words):
        # "factura 16 Acme 2000 EUR", "Payoneer 2000 USD": a name and an amount, nothing
        # bought and nobody paying. It may be an invoice issued (revenue) or a supplier's
        # bill: filing it as a payment would understate the month's base, so ask.
        return ReadResult("unsure", result.entries, NAME_ONLY_Q[0], NAME_ONLY_Q[1], "direction")
    if shared in _SHARED_OUTSIDE:
        # A loan, the owner's own money, a refund, interest: no question, a note.
        what = entry.description or _SHARED_OUTSIDE[shared][0]
        kind = "income" if shared in ("nonbiz", "direction_own") else entry.kind
        described = f"{OUTSIDE_MARK}: {what}"
        return ReadResult("entries", (replace(entry, kind=kind, description=described),))
    if result.ask == "direction":
        if _FROM_SOMEONE.search(words) and not _WE_PAID.search(words):
            # "avans de la Acme 2000 EUR": money in; the one-tap question settles what it is.
            return ReadResult("entries", (replace(entry, kind="income"),))
        return result
    if entry.kind == "income" and result.status == "unsure" and not _NOT_REVENUE.search(words):
        # "De la cine?" / "a fost încasată?" are replaced by the one-tap question.
        return ReadResult("entries", (entry,))
    return result


NAME_ONLY_Q = (
    (
        "Mesajul numește doar o firmă sau un cont și o sumă. Este o factură emisă de tine "
        "(venit din vânzări) sau o plată făcută de societate?"
    ),
    (
        "The message names only a company or an account and an amount. Is it an invoice you "
        "issued (sales revenue) or a payment the company made?"
    ),
)
_LEGAL_FORM = frozenset({"srl", "sa", "ii", "ltd", "llc", "inc", "gmbh", "corp", "co", "bv", "ou"})


def _only_names_a_party(entry: Entry, result: ReadResult, words: str) -> bool:
    """True for an expense read from a message that says only who and how much."""
    if result.status != "entries" or entry.kind != "expense":
        return False
    if _WE_PAID.search(words) or _DIVIDEND.search(words) or _SALARY.search(words):
        return False
    tokens = (entry.description or "").split()
    if not tokens:
        return False
    from app.pfa.own_moves import HOLDER_RE

    if HOLDER_RE.match(normalize_text(entry.description)):
        return True
    return all(t[:1].isupper() or t.lower().strip(".") in _LEGAL_FORM for t in tokens)


def _shared_question(result: ReadResult) -> str | None:
    """Which of the shared reader's "is this a business operation?" questions was raised."""
    if result.status != "unsure" or not result.question_ro:
        return None
    from app.pfa import reader as shared

    for key in ("internal", *_SHARED_OUTSIDE):
        if result.question_ro == shared._Q[key][0]:
            return key
    return None


def invoice_issued(words: str) -> bool:
    """True when the (normalised) message says an invoice was issued to a client."""
    if _ISSUED.search(words):
        return True
    named = _INVOICE_TO.search(words) is not None
    return named and not _RECEIVED.search(words) and not _WE_PAID.search(words)


def _words(entry: Entry) -> str:
    return normalize_text(f"{entry.description} {entry.raw}")


# --------------------------------------------------------------------------- treatments


def _lei(value: Decimal) -> str:
    return f"{round_lei(value):,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _lei_en(value: Decimal) -> str:
    return f"{round_lei(value):,.2f}"


def _pct(value: Decimal) -> str:
    return f"{(value * 100).normalize():f}"


def _pct_ro(value: Decimal) -> str:
    return _pct(value).replace(".", ",")


def _revenue(rules: MdRules, other: bool) -> ItpTreatment:
    base, when = rules.rule(P + "base"), rules.rule(P + "recognition")
    rate = rules.rule(P + "rate")
    month_ro = (
        f"Intră în baza de {_pct_ro(rate.number)}% a lunii facturii; dacă factura are altă "
        "dată, scrie data în mesaj."
    )
    month_en = (
        f"It enters the {_pct(rate.number)}% base of the invoice's month; if the invoice has "
        "another date, write the date in the message."
    )
    notes_ro, notes_en = [month_ro], [month_en]
    if other:
        notes_ro.append("Marcat „altă activitate”: se numără la impozit, dar nu la cele 70%.")
        notes_en.append('Marked "other activity": it counts for the tax, not for the 70%.')
    return ItpTreatment(
        category=CAT_REVENUE_OTHER if other else CAT_REVENUE,
        label_ro="venit din vânzări" + (" (altă activitate)" if other else ""),
        label_en="sales revenue" + (" (other activity)" if other else ""),
        deductibility="none",
        share=Decimal(0),
        source=when.legal_ref
        if base.legal_ref in when.legal_ref
        else f"{base.legal_ref}; {when.legal_ref}",
        explanation_ro=when.label_ro,
        explanation_en=when.label_en,
        needs_review=when.needs_review,
        reply_notes_ro=tuple(notes_ro),
        reply_notes_en=tuple(notes_en),
    )


def _outside(rules: MdRules | None, source: str = "") -> ItpTreatment:
    """Money that is not sales revenue (loan, own money, refund, interest): a note."""
    if rules is not None:
        base, other = rules.rule(P + "base"), rules.rule(P + "other_income")
        source = (
            other.legal_ref
            if base.legal_ref in other.legal_ref
            else (f"{base.legal_ref}; {other.legal_ref}")
        )
    return ItpTreatment(
        category=CAT_OUTSIDE,
        label_ro="nu este venit din vânzări: notă, nu schimbă impozitul unic",
        label_en="not sales revenue: a note, does not change the single tax",
        deductibility="none",
        share=Decimal(0),
        source=source,
        needs_review=True,
        reply_notes_ro=(_OUTSIDE_NOTE_RO,),
        reply_notes_en=(_OUTSIDE_NOTE_EN,),
    )


def _is_outside(entry: Entry) -> bool:
    return _OUTSIDE_MARK.search(normalize_text(entry.description or "")) is not None


def _currency_note(treatment: Treatment, entry: Entry) -> Treatment:
    """Say that lei were assumed when the message names no currency."""
    if not entry.raw or _CURRENCY_WORD.search(entry.raw.lower()):
        return treatment
    if not hasattr(treatment, "reply_notes_ro"):
        return treatment
    return replace(
        treatment,
        reply_notes_ro=(*treatment.reply_notes_ro, CURRENCY_ASSUMED[0]),
        reply_notes_en=(*treatment.reply_notes_en, CURRENCY_ASSUMED[1]),
    )


def _keep_currency_note(answered: Treatment, asked: Treatment) -> Treatment:
    """An answer rewrites the short lines; the "lei were assumed" line stays."""
    if CURRENCY_ASSUMED[0] not in getattr(asked, "reply_notes_ro", ()):
        return answered
    if CURRENCY_ASSUMED[0] in getattr(answered, "reply_notes_ro", ()):
        return answered
    return replace(
        answered,
        reply_notes_ro=(*answered.reply_notes_ro, CURRENCY_ASSUMED[0]),
        reply_notes_en=(*answered.reply_notes_en, CURRENCY_ASSUMED[1]),
    )


def classify_income(entry: Entry, profile: Profile) -> Treatment | None:
    """Money in: an invoice issued is revenue; money for an invoice already recorded under
    the number the message gives is its payment; anything else is asked with one tap."""
    if not has_year(profile.tax_year):
        return None
    rules = load_rules(profile.tax_year)
    if _is_outside(entry):
        return _currency_note(_outside(rules), entry)
    words = _words(entry)
    revenue = _revenue(rules, bool(_OTHER_ACTIVITY.search(words)))
    if invoice_issued(words):
        return _currency_note(revenue, entry)
    recorded = {number for number, category in profile.documents if category in REVENUE}
    if entry.doc_number and entry.doc_number in recorded:
        # "am încasat factura 12": invoice 12 is in the journal, so this is its payment.
        paid = _paid(revenue)
        number = entry.doc_number
        return _currency_note(
            replace(
                paid,
                reply_notes_ro=(
                    f"Factura {number} este deja trecută ca venit; suma aceasta nu se mai adună.",
                ),
                reply_notes_en=(
                    f"Invoice {number} is already recorded as revenue; this amount is not added.",
                ),
            ),
            entry,
        )
    asked = replace(
        revenue, question_ro=Q_RECEIPT[0], question_en=Q_RECEIPT[1], choices=CHOICES_RECEIPT
    )
    return _currency_note(asked, entry)


def classify_expense(entry: Entry, profile: Profile, rules: MdRules) -> Treatment:
    """Money out: dividends apart, salaries and everything else as notes."""
    return _currency_note(_expense(entry, profile, rules), entry)


def profit_year(text: str) -> int | None:
    """The year of the profit a dividend message names ("dividende din profitul 2026")."""
    found = _PROFIT_YEAR.search(normalize_text(text or ""))
    return int(found[1]) if found else None


def _expense(entry: Entry, profile: Profile, rules: MdRules) -> Treatment:
    if _is_outside(entry):
        return _outside(rules)
    words = _words(entry)
    base = rules.rule(P + "base")
    if _DIVIDEND.search(words):
        day = entry.date or dt.date(profile.tax_year, 1, 1)
        tax = dividend_tax(rules, Dividend(day, entry.amount, "", profit_year(words)))
        assumed = rules.rule(P + "dividend_assumptions")
        if tax.withholding is not None:
            ro = (
                f"Impozit reținut la dividende: {_pct(tax.rate)}% = {_lei(tax.withholding)} lei, "
                "declarat și plătit separat de societate; nu intră în impozitul unic."
            )
            en = (
                f"Dividend withholding: {_pct(tax.rate)}% = {_lei_en(tax.withholding)} MDL, "
                "declared and paid separately by the company; not part of the single tax."
            )
        else:
            both_ro = " sau ".join(f"{_pct(r)}% = {_lei(a)} lei" for r, a in tax.options)
            both_en = " or ".join(f"{_pct(r)}% = {_lei_en(a)} MDL" for r, a in tax.options)
            ro = (
                f"Impozit reținut la dividende: {both_ro}, după anul profitului (scrie, de "
                "exemplu, „dividende din profitul 2026 …”); nu intră în impozitul unic."
            )
            en = (
                f"Dividend withholding: {both_en}, by the year of the profit (write, for "
                'example, "dividends from profit 2026 …"); not part of the single tax.'
            )
        return ItpTreatment(
            category=CAT_DIVIDEND,
            label_ro="dividende (în afara impozitului unic)",
            label_en="dividends (outside the single tax)",
            deductibility="none",
            share=Decimal(0),
            source=tax.legal_ref,
            needs_review=True,
            reply_notes_ro=(ro, f"⚠ De verificat: {_assumed_ro(assumed)}"),
            reply_notes_en=(en, f"⚠ To be checked (de verificat): {_assumed_en(assumed)}"),
        )
    if _SALARY.search(words):
        covers = rules.rule(P + "covers")
        return ItpTreatment(
            category=CAT_SALARY,
            label_ro="salarii plătite: notă, nu schimbă impozitul unic",
            label_en="salaries paid: a note, does not change the single tax",
            deductibility="none",
            share=Decimal(0),
            source=covers.legal_ref,
            needs_review=covers.needs_review,
            reply_notes_ro=(
                "Impozitul pe salarii și contribuțiile sunt incluse în impozitul unic.",
            ),
            reply_notes_en=(
                "Income tax on salaries and the contributions are inside the single tax.",
            ),
        )
    return ItpTreatment(
        category=CAT_NOTE,
        label_ro="plată notată, nu schimbă impozitul unic",
        label_en="payment noted, does not change the single tax",
        deductibility="none",
        share=Decimal(0),
        source=base.legal_ref,
        explanation_ro=base.note_ro,
        explanation_en=base.note_en,
        needs_review=base.needs_review,
    )


def _assumed_ro(rule: Rule) -> str:
    return f"{rule.label_ro[0].lower()}{rule.label_ro[1:]} ({rule.legal_ref}). {rule.note_ro}"


def _assumed_en(rule: Rule) -> str:
    return f"{rule.label_en[0].lower()}{rule.label_en[1:]} ({rule.legal_ref}). {rule.note_en}"


def apply_answer(treatment: Treatment, answer: str, rules: MdRules | None = None) -> Treatment:
    """The tap on "factură nouă" / "încasarea unei facturi deja trecute" / "nu este venit"."""
    settled = replace(treatment, question_ro=None, question_en=None, needs_share=False)
    if hasattr(settled, "choices"):
        settled = replace(settled, choices=())
    if treatment.category not in REVENUE:
        return settled
    if answer == ANSWER_OUTSIDE:
        return _keep_currency_note(_outside(rules, treatment.source), treatment)
    if answer != ANSWER_PAID:
        return settled
    return _keep_currency_note(_paid(settled), treatment)


def _paid(settled: Treatment) -> Treatment:
    return replace(
        settled,
        category=CAT_RECEIPT,
        label_ro="încasarea unei facturi deja trecute, nu schimbă impozitul",
        label_en="payment of an invoice already recorded, does not change the tax",
        reply_notes_ro=("Venitul a fost numărat la factură; suma aceasta nu se mai adună.",),
        reply_notes_en=("The revenue was counted with the invoice; this amount is not added.",),
    )


# --------------------------------------------------------------------------- headcount


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def employees_in(
    headcount: Sequence[tuple[str, int]], year: int, month: int
) -> tuple[int | None, bool]:
    """(employees counted in that month, whether the number was carried back).

    ("2026-03", 2) holds from March 2026 until a later entry; ("=2026-05", 3) holds for
    May 2026 only. A month before the first entry uses the first entry's number, marked as
    assumed. No entry at all: None (the minimum is not computed).
    """
    key = month_key(year, month)
    since: list[tuple[str, int]] = []
    for name, value in headcount:
        if name == "=" + key:
            return int(value), False
        if not name.startswith("="):
            since.append((name, int(value)))
    since.sort()
    earlier = [value for name, value in since if name <= key]
    if earlier:
        return earlier[-1], False
    if since:
        return since[0][1], True
    return None, False


# --------------------------------------------------------------------------- the year


def build(records: Sequence[Record], year: int) -> ItpBook:
    revenue, other = [ZERO] * 12, [ZERO] * 12
    receipts = salaries = payments = outside = ZERO
    count = outside_count = 0
    dividends: list[Dividend] = []
    first: tuple[int, int] | None = None
    for record in records:
        period = (record.date.year, record.date.month)
        first = period if first is None or period < first else first
        if record.date.year != year:
            continue
        amount = round_lei(record.amount)
        index = record.date.month - 1
        if record.category == CAT_OUTSIDE:
            outside += amount
            outside_count += 1
        elif record.kind == "income":
            if record.category == CAT_RECEIPT:
                receipts += amount
                count += 1
                continue
            revenue[index] += amount
            if record.category == CAT_REVENUE_OTHER:
                other[index] += amount
        elif record.category == CAT_DIVIDEND:
            described = record.description or ""
            dividends.append(Dividend(record.date, amount, described, profit_year(described)))
        elif record.category == CAT_SALARY:
            salaries += amount
        else:
            payments += amount
    dividends.sort(key=lambda item: item.date)
    return ItpBook(
        revenue=tuple(revenue),
        revenue_other=tuple(other),
        receipts=receipts,
        receipts_count=count,
        outside=outside,
        outside_count=outside_count,
        dividends=tuple(dividends),
        salaries=salaries,
        other_payments=payments,
        first_period=first,
    )


def due_dates(year: int, month: int, day: int) -> tuple[dt.date, dt.date]:
    """(statutory date: ``day`` of the month after ``month``; the same moved past a weekend)."""
    due = dt.date(year + 1, 1, day) if month == 12 else dt.date(year, month + 1, day)
    working = due + dt.timedelta(days={5: 2, 6: 1}.get(due.weekday(), 0))
    return due, working


def minimum_per_employee(rules: MdRules) -> Decimal | None:
    share, salary = rules.number(P + "minimum_share"), rules.number(P + "forecast_salary")
    if share is None or salary is None:
        return None
    return round_lei(share * salary)


def month_tax(
    revenue: Decimal, employees: int | None, rate: Decimal, per_employee: Decimal | None
) -> tuple[Decimal, Decimal | None, Decimal, str]:
    """(rate × revenue, the minimum or None, what is due, which one applies)."""
    percent = round_lei(revenue * rate)
    if employees is None or per_employee is None:
        return percent, None, percent, "percent_only"
    minimum = round_lei(per_employee * employees)
    if percent >= minimum:
        return percent, minimum, percent, "percent" if percent > 0 else "nothing"
    return percent, minimum, minimum, "minimum"


def months(itp: ItpBook, rules: MdRules, profile: Profile, year: int) -> tuple[ItpMonth, ...]:
    """Month by month: from the user's first record or first stated headcount, up to the
    current month (``profile.today``) or the end of a year that is over."""
    rate = rules.number(P + "rate")
    day = int(rules.number(P + "payment_day"))
    per_employee = minimum_per_employee(rules)
    today = profile.today
    last = 12 if today is None or year < today.year else (today.month if year == today.year else 0)
    starts = [itp.first_period] if itp.first_period else []
    starts += [
        (int(name[:4]), int(name[5:7])) for name, _ in profile.headcount if not name.startswith("=")
    ]
    start = min(starts) if starts else None
    out: list[ItpMonth] = []
    revenue_ytd = tax_ytd = ZERO
    for month in range(1, 13):
        revenue = itp.revenue[month - 1]
        shown = start is not None and (year, month) >= start and month <= last
        if not shown and revenue == 0:
            continue
        employees, assumed = employees_in(profile.headcount, year, month)
        percent, minimum, tax, applies = month_tax(revenue, employees, rate, per_employee)
        revenue_ytd += revenue
        tax_ytd += tax
        due, working = due_dates(year, month, day)
        out.append(
            ItpMonth(
                month,
                revenue,
                itp.revenue_other[month - 1],
                percent,
                employees,
                assumed,
                minimum,
                tax,
                applies,
                due,
                working,
                revenue_ytd,
                tax_ytd,
                in_progress=today is not None and (today.year, today.month) == (year, month),
                rate=rate,
                per_employee=per_employee,
            )
        )
    return tuple(out)


def dividend_tax(rules: MdRules, dividend: Dividend) -> DividendTax:
    """The withholding on one dividend, by the rules of the year it is paid in."""
    new = rules.rule(P + "dividend_rate")
    earlier = rules.rules.get(P + "dividend_rate_earlier")
    first_year = rules.rules.get(P + "dividend_new_from_profit_year")
    if earlier is None or first_year is None or first_year.value is None:
        chosen: Rule | None = new
    elif dividend.profit_year is None:
        chosen = None
    else:
        chosen = new if dividend.profit_year >= int(first_year.value) else earlier
    if chosen is not None and chosen.number is not None:
        return DividendTax(
            dividend,
            chosen.number,
            round_lei(dividend.amount * chosen.number),
            chosen.legal_ref,
            True,  # the amount is taken as gross, paid to a resident individual
        )
    options = tuple(
        (rule.number, round_lei(dividend.amount * rule.number))
        for rule in (earlier, new)
        if rule is not None and rule.number is not None
    )
    return DividendTax(dividend, None, None, new.legal_ref, True, options)


def dividend_alternatives(
    items: Sequence[DividendTax],
) -> tuple[Decimal, tuple[tuple[Decimal, Decimal], ...]]:
    """(withholding already known, ((rate, total withholding of the year at that rate), ...)).

    Every alternative holds the known withholding plus the dividends whose profit year is
    not known, taken at that rate."""
    settled = sum((item.withholding for item in items if item.withholding is not None), ZERO)
    undecided: dict[Decimal, Decimal] = {}
    for item in items:
        if item.withholding is None:
            for value, amount in item.options:
                undecided[value] = undecided.get(value, ZERO) + amount
    return settled, tuple((value, settled + amount) for value, amount in sorted(undecided.items()))


def month_name(year: int, month: int, lang: str) -> str:
    """ "noiembrie" / "November"."""
    return fmt_date_long(dt.date(year, month, 1), lang).split(" ")[1]


def weekday_name(day: dt.date, lang: str) -> str:
    ro = ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică")
    en = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
    return (en if lang == "en" else ro)[day.weekday()]


# --------------------------------------------------------------------------- the estimate


def estimate(book, rules: MdRules, profile: Profile):
    """The single tax month by month and year to date; dividends apart; what to check."""
    from app.pfa.md.books import CEILING_WARN, MdTaxes, Note, _fig, _plain

    itp: ItpBook = book.itp
    year = book.year
    rate_rule, base = rules.rule(P + "rate"), rules.rule(P + "base")
    share_rule, salary_rule = rules.rule(P + "minimum_share"), rules.rule(P + "forecast_salary")
    per_rule = rules.rule(P + "minimum_per_employee")
    per_employee = minimum_per_employee(rules)
    rate = rate_rule.number
    rows = months(itp, rules, profile, year)
    total = rows[-1].tax_ytd if rows else ZERO
    gross = book.gross_income
    notes: list[Note] = []
    missing_ro: list[str] = []
    missing_en: list[str] = []
    figures = [
        _fig(
            "income",
            base,
            gross,
            label_ro="Venit din vânzări (facturat), de la începutul anului",
            label_en="Sales revenue (invoiced), year to date",
            note_ro="",
            note_en="",
        ),
        _fig(
            "single_tax",
            rate_rule,
            total,
            in_total=True,
            label_ro="Impozit unic, de la începutul anului",
            label_en="Single tax, year to date",
            note_ro=f"pe fiecare lună: {_pct(rate)}% din venit, dar nu mai puțin decât minimul",
            note_en=f"each month: {_pct(rate)}% of revenue, but not less than the minimum",
        ),
        _fig(
            "minimum_per_employee",
            per_rule,
            per_employee,
            label_ro="Minimul pe angajat și lună",
            label_en="Minimum per employee per month",
            note_ro=f"{_pct(share_rule.number)}% × {_lei(salary_rule.number)} lei ({salary_rule.legal_ref})",
            note_en=f"{_pct(share_rule.number)}% × {_lei_en(salary_rule.number)} MDL ({salary_rule.legal_ref})",
        ),
    ]

    # The 70% condition, cumulative from 1 January, only when something was marked.
    other = sum(itp.revenue_other, ZERO)
    threshold_rule = rules.rule(P + "eligible_share")
    threshold = threshold_rule.number
    if other > 0 and gross > 0:
        share = ((gross - other) / gross).quantize(Decimal("0.0001"))
        shown = _pct(share.quantize(Decimal("0.001")))
        shown_ro = shown.replace(".", ",")
        figures.append(
            _fig(
                "eligible_revenue",
                threshold_rule,
                gross - other,
                label_ro=f"Venit din activitățile eligibile: {shown_ro}% din vânzări "
                f"(condiția: cel puțin {_pct(threshold)}%)",
                label_en=f"Revenue from eligible activities: {shown}% of sales "
                f"(condition: at least {_pct(threshold)}%)",
                note_ro="",
                note_en="",
                needs_review=True,
            )
        )
        method = rules.rule(P + "eligible_method")
        if share < threshold:
            notes.append(
                Note(
                    "eligible_below",
                    f"Atenție: doar {shown_ro}% din venitul din vânzări de la începutul anului vine "
                    f"din activitățile eligibile, sub pragul de {_pct(threshold)}% pentru "
                    "păstrarea statutului de rezident. Eligibilitatea o stabilesc MITP și "
                    "verificarea anuală, nu botul.",
                    f"Warning: only {shown}% of sales revenue since 1 January comes from "
                    f"eligible activities, under the {_pct(threshold)}% needed to keep resident "
                    "status. Eligibility is decided by MITP and the yearly verification, not "
                    "by the bot.",
                    f"{threshold_rule.legal_ref}; {method.legal_ref}",
                )
            )
        else:
            notes.append(
                Note(
                    "eligible_tracked",
                    f"Ai marcat {_lei(other)} lei ca „altă activitate”: intră în baza "
                    f"impozitului, dar nu în cele {_pct(threshold)}%.",
                    f'You marked {_lei_en(other)} MDL as "other activity": it is in the tax '
                    f"base but not in the {_pct(threshold)}%.",
                    threshold_rule.legal_ref,
                    review=False,
                )
            )

    # Dividends: apart, never in the total.
    taxes_on_dividends = tuple(dividend_tax(rules, item) for item in itp.dividends)
    if taxes_on_dividends:
        paid = sum((item.amount for item in itp.dividends), ZERO)
        new = rules.rule(P + "dividend_rate")
        figures.append(
            _plain(
                "dividends",
                "Dividende luate de proprietar (în afara impozitului unic)",
                "Dividends taken by the owner (outside the single tax)",
                paid,
            )
        )
        known = all(item.withholding is not None for item in taxes_on_dividends)
        rates = sorted({item.rate for item in taxes_on_dividends if item.rate is not None})
        rate_text = " / ".join(f"{_pct(value)}%" for value in rates)
        figures.append(
            _fig(
                "dividend_withholding",
                new,
                sum((item.withholding for item in taxes_on_dividends), ZERO) if known else None,
                label_ro=f"Impozit reținut la dividende{f' ({rate_text})' if known else ''}, "
                "plătit separat de societate",
                label_en=f"Dividend withholding{f' ({rate_text})' if known else ''}, paid "
                "separately by the company",
                note_ro="nu se adună la impozitul unic; suma trecută luată ca brută, "
                "persoană fizică rezidentă",
                note_en="never added to the single tax; the amount recorded taken as gross, "
                "a resident individual",
                legal_ref="; ".join(dict.fromkeys(item.legal_ref for item in taxes_on_dividends)),
                needs_review=True,
            )
        )
        if not known:
            settled, options = dividend_alternatives(taxes_on_dividends)
            ro = " sau ".join(f"{_lei(a)} lei (la {_pct(v)}%)" for v, a in options)
            en = " or ".join(f"{_lei_en(a)} MDL (at {_pct(v)}%)" for v, a in options)
            if settled > 0:
                ro += f"; ambele sume cuprind {_lei(settled)} lei de la dividendele cu cota știută"
                en += f"; both amounts include {_lei_en(settled)} MDL on dividends whose rate is known"
            notes.append(
                Note(
                    "dividend_profit_year",
                    "Impozitul reținut la dividende depinde de anul profitului distribuit. "
                    f"Pe toate dividendele anului: {ro}. Scrie anul în mesaj („dividende din "
                    "profitul 2026 …”) ca să aleg cota.",
                    "The dividend withholding depends on the year of the profit distributed. "
                    f'On all dividends of the year: {en}. Write the year ("dividends from '
                    'profit 2026 …") so the rate can be chosen.',
                    new.legal_ref,
                )
            )
        assumed_rule = rules.rule(P + "dividend_assumptions")
        notes.append(
            Note(
                "dividend_gross",
                f"Dividende: {_assumed_ro(assumed_rule)}",
                f"Dividends: {_assumed_en(assumed_rule)}",
                assumed_rule.legal_ref,
            )
        )

    # Headcount: unknown or carried back.
    unknown = [row.month for row in rows if row.employees is None]
    assumed = [row.month for row in rows if row.employees_assumed]
    counted = rules.rule(P + "employee_counted")
    if unknown:
        notes.append(
            Note(
                "headcount_unknown",
                "Nu știu câți angajați ai avut, deci nu am calculat minimul: am arătat doar "
                f"{_pct(rate)}% din venit. Spune-mi cu /angajati 2 (sau /angajati "
                f"{month_key(year, unknown[0])} 2 pentru o lună).",
                f"The number of employees is not known, so the minimum was not computed: only "
                f"{_pct(rate)}% of revenue is shown. Send /angajati 2 (or /angajati "
                f"{month_key(year, unknown[0])} 2 for one month).",
                counted.legal_ref,
            )
        )
        missing_ro.append("minimul pe angajat în lunile fără număr de angajați")
        missing_en.append("the minimum per employee in months with no headcount")
    if assumed:
        first, last = month_name(year, assumed[0], "ro"), month_name(year, assumed[-1], "ro")
        first_en, last_en = month_name(year, assumed[0], "en"), month_name(year, assumed[-1], "en")
        span_ro = first if first == last else f"{first}–{last}"
        span_en = first_en if first_en == last_en else f"{first_en}–{last_en}"
        number = rows[[row.month for row in rows].index(assumed[0])].employees
        notes.append(
            Note(
                "headcount_assumed",
                f"Pentru {span_ro} am folosit același număr de angajați ({number}) pe care l-ai "
                f"dat mai târziu. Corectează o lună cu /angajati {month_key(year, assumed[0])} N.",
                f"For {span_en} the same number of employees ({number}) that you gave later "
                f"was used. Correct a month with /angajati {month_key(year, assumed[0])} N.",
                counted.legal_ref,
            )
        )
    if any(row.employees == 0 for row in rows):
        founder = rules.rule(P + "founder_without_contract")
        notes.append(
            Note(
                "headcount_zero",
                "Cu 0 angajați minimul este 0 și se datorează doar cota din venit. De verificat "
                "dacă ești administrator-fondator de SRL fără contract de muncă: nu este "
                f"confirmat dacă te numeri la minim. {founder.note_ro}",
                "With 0 employees the minimum is 0 and only the rate on revenue is due. To be "
                "checked if you are the founder-administrator of an SRL without an employment "
                f"contract: whether you count for the minimum is not confirmed. {founder.note_en}",
                f"{counted.legal_ref}; {founder.legal_ref}",
            )
        )
    skipped = rows[0].month - 1 if rows else 0
    if rows and skipped and itp.first_period and itp.first_period[0] == year:
        until_ro, until_en = month_name(year, skipped, "ro"), month_name(year, skipped, "en")
        notes.append(
            Note(
                "months_before_start",
                f"Lunile dinaintea primei tale înregistrări (până în {until_ro}) nu sunt "
                "arătate. Dacă societatea era rezidentă și avea angajați, minimul se datorează "
                f"și pentru ele: adaugă-le cu /angajati {month_key(year, 1)} N sau trece facturile.",
                f"The months before your first record (up to {until_en}) are not shown. If the "
                "company was a resident with employees, the minimum is due for them too: add "
                f"them with /angajati {month_key(year, 1)} N or record their invoices.",
                rules.rule(P + "zero_month").legal_ref,
                review=False,
            )
        )
        missing_ro.append("lunile dinaintea primei înregistrări")
        missing_en.append("the months before the first record")

    notes.append(
        Note(
            "company_books",
            "Societatea își ține contabilitatea și depune singură IU17 la Serviciul Fiscal de "
            "Stat (SFS). Aici este o evidență de lucru și o estimare; taxa de rezident a "
            "parcului și dividendele nu sunt în total.",
            "The company keeps its own accounting and files the IU17 itself with the State Tax "
            "Service (SFS). This is a working record and an estimate; the park resident fee "
            "and dividends are not in the total.",
            f"{rules.rule(P + 'accounting').legal_ref}; {rules.rule(P + 'filing_channel').legal_ref}",
            review=False,
        )
    )
    if itp.salaries > 0 or itp.other_payments > 0:
        notes.append(
            Note(
                "expenses_do_not_count",
                f"Note care nu schimbă impozitul unic: salarii {_lei(itp.salaries)} lei, alte "
                f"plăți {_lei(itp.other_payments)} lei.",
                f"Notes that do not change the single tax: salaries {_lei_en(itp.salaries)} MDL, "
                f"other payments {_lei_en(itp.other_payments)} MDL.",
                base.legal_ref,
                review=False,
            )
        )
    if itp.receipts_count:
        one = itp.receipts_count == 1
        notes.append(
            Note(
                "receipts_not_added",
                f"{'O încasare' if one else f'{itp.receipts_count} încasări'} de facturi deja "
                f"trecute, {_lei(itp.receipts)} lei: nu se adună la venit.",
                f"{itp.receipts_count} payment{'' if one else 's'} of invoices already recorded, "
                f"{_lei_en(itp.receipts)} MDL: not added to revenue.",
                base.legal_ref,
                review=False,
            )
        )
    if itp.outside_count:
        other_income = rules.rule(P + "other_income")
        one = itp.outside_count == 1
        notes.append(
            Note(
                "outside_not_added",
                f"{'O sumă' if one else f'{itp.outside_count} sume'} care nu "
                f"{'este' if one else 'sunt'} venit din vânzări (împrumut, bani proprii, "
                f"restituire, dobândă), {_lei(itp.outside)} lei: nu "
                "intră în baza impozitului unic.",
                f"{itp.outside_count} amount{'' if one else 's'} that "
                f"{'is' if one else 'are'} not sales revenue (loan, own money, refund, "
                f"interest), {_lei_en(itp.outside)} MDL: not in the single-tax base.",
                f"{base.legal_ref}; {other_income.legal_ref}",
            )
        )
    if rows:
        rule = rules.rule(P + "next_working_day")
        notes.append(
            Note(
                "weekend",
                "Termenul este ziua 25 a lunii următoare; unde cade sâmbăta sau duminica am "
                "arătat și următoarea zi lucrătoare. " + rule.note_ro,
                "The date is the 25th of the following month; where it falls on a Saturday or "
                "Sunday the next working day is shown too. " + rule.note_en,
                rule.legal_ref,
                review=False,
            )
        )
    when = rules.rule(P + "recognition")
    if gross > 0:
        notes.append(
            Note(
                "recognition",
                "Venitul este trecut în luna facturii (a datei din mesaj), nu a încasării. "
                + when.note_ro,
                "Revenue is filed in the month of the invoice (the date in the message), not "
                "of the payment. " + when.note_en,
                when.legal_ref,
            )
        )
    if book.converted:
        fx, prepaid = rules.rule(P + "fx"), rules.rule(P + "fx_prepaid")
        notes.append(
            Note(
                "fx",
                (
                    "O înregistrare în valută a fost trecută"
                    if book.converted == 1
                    else f"{book.converted} înregistrări în valută au fost trecute"
                )
                + " în lei la cursul oficial BNM din ziua facturii (data din mesaj). Regula "
                "este de verificat; la o factură plătită în avans cursul poate fi cel din ziua "
                "avansului.",
                (
                    "1 foreign-currency record was"
                    if book.converted == 1
                    else f"{book.converted} foreign-currency records were"
                )
                + " converted to lei at the BNM official rate of the invoice day (the date in "
                "the message). The rule is to be checked; for a prepaid invoice the rate of "
                "the day of the advance may apply.",
                f"{fx.legal_ref}; {prepaid.label_ro}: neconfirmat",
            )
        )
    if rows:
        trueup = rules.rule(P + "monthly_no_trueup")
        notes.append(
            Note("no_trueup", trueup.label_ro + ".", trueup.label_en + ".", trueup.legal_ref)
        )
    vat = rules.rule(P + "vat_threshold")
    if vat.number is not None and gross >= vat.number * CEILING_WARN:
        notes.append(
            Note(
                "vat",
                f"Venitul anului se apropie de pragul de TVA de {_lei(vat.number)} lei sau l-a "
                f"depășit. {vat.note_ro}",
                f"The year's revenue is near or over the VAT threshold of {_lei_en(vat.number)} "
                f"MDL. {vat.note_en}",
                vat.legal_ref,
            )
        )
    late, fine = rules.rule(P + "late_interest"), rules.rule(P + "late_filing_fine")
    late_ro = (
        f"majorare de {_pct_ro(late.number)}% pe zi"
        if late.number is not None
        else f"majorare de întârziere (cota pentru {year}: neconfirmată)"
    )
    late_en = (
        f"interest of {_pct(late.number)}% a day"
        if late.number is not None
        else f"late-payment interest (the {year} rate: not confirmed)"
    )
    notes.append(
        Note(
            "late",
            f"La plata cu întârziere se aplică o {late_ro}; pentru IU17 depus târziu se aplică "
            "o amendă a cărei sumă nu apare în surse. Nu am calculat niciuna.",
            f"Paying late brings {late_en}; filing the IU17 late brings a fine whose amount is "
            "not in the sources. Neither is computed.",
            f"{late.legal_ref}; {fine.legal_ref}",
        )
    )
    return MdTaxes(
        year,
        REGIME,
        tuple(figures),
        (),
        total,
        bool(missing_ro),
        tuple(notes),
        missing_ro=tuple(missing_ro),
        missing_en=tuple(missing_en),
        itp_months=rows,
        dividends=taxes_on_dividends,
    )


def applies_text(row: ItpMonth, lang: str) -> str:
    """Which leg applies in a month, in words."""
    en = lang == "en"
    if row.applies == "minimum":
        return "the minimum applies" if en else "se aplică minimul"
    if row.applies == "percent":
        return "the rate applies" if en else "se aplică cota"
    if row.applies == "nothing":
        return "nothing due, the return is still filed" if en else "nimic de plată, IU17 se depune"
    return "minimum not computed" if en else "minim necalculat"


# --------------------------------------------------------------------------- deadlines


def deadlines(records: Sequence[Record], profile: Profile, today: dt.date) -> list:
    """The next IU17 dates with the month's amount, the withholding return for dividends,
    the park fee and the yearly filings the rules give a date for."""
    from app.pfa.md.books import Deadline, _year_books

    current = load_rules(today.year)
    scoped = replace(profile, today=today)
    out: list = []
    books: dict[int, object] = {}

    def year_books(year: int):
        if year not in books:
            books[year] = _year_books(records, scoped, year) if has_year(year) else None
        return books[year]

    # The month whose IU17 is due next, and the month in progress.
    previous = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    periods = [previous, (today.year, today.month)]
    for year, month in periods:
        if not has_year(year):
            continue
        rules = load_rules(year)
        pay = rules.rule(P + "payment_day")
        due, working = due_dates(year, month, int(pay.number))
        if working < today:
            continue
        taxes = year_books(year)
        row = next((item for item in taxes.itp_months if item.month == month), None)
        stamp = f"{month:02d}.{year}"
        ro = f"Impozit unic pentru luna {stamp}: declarația IU17 (la SFS) și plata"
        en = f"Single tax for month {stamp}: the IU17 return (to SFS) and payment"
        amount = None
        if row is None:
            ro += " — nicio înregistrare pentru această lună"
            en += " — no record for this month"
        else:
            amount = row.tax
            detail_ro, detail_en = _legs(row, rules)
            ro += f" — {detail_ro}"
            en += f" — {detail_en}"
            if row.in_progress:
                ro += "; luna este în curs"
                en += "; the month is not over"
        if working != due:
            ro += (
                f". 25 cade {weekday_name(due, 'ro')}: următoarea zi lucrătoare este "
                f"{weekday_name(working, 'ro')}, {fmt_date_long(working, 'ro')}"
            )
            en += (
                f". The 25th is a {weekday_name(due, 'en')}: the next working day is "
                f"{weekday_name(working, 'en')}, {fmt_date_long(working, 'en')}"
            )
        if row is not None and row.employees == 0:
            ro += "; cu 0 angajați, de verificat dacă administratorul-fondator fără contract se numără"
            en += "; with 0 employees, check whether a founder-administrator without a contract counts"
        ro += ". Sărbătorile legale nu sunt luate în calcul"
        en += ". Public holidays are not taken into account"
        review = pay.needs_review or (row is not None and row.minimum in (None, ZERO))
        out.append(Deadline(due, ro, en, pay.legal_ref, pay.confidence, review, amount))

    # Dividends paid: the withholding is declared and paid the month after.
    for year in sorted({previous[0], today.year}):
        taxes = year_books(year)
        if taxes is None:
            continue
        rule = load_rules(year).rule(P + "dividend_return")
        by_month: dict[int, list] = {}
        for item in taxes.dividends:
            by_month.setdefault(item.dividend.date.month, []).append(item)
        for month, items in sorted(by_month.items()):
            due, working = due_dates(year, month, int(rule.number))
            if working < today:
                continue
            known = all(item.withholding is not None for item in items)
            amount = sum((item.withholding for item in items), ZERO) if known else None
            stamp = f"{month:02d}.{year}"
            out.append(
                Deadline(
                    due,
                    f"Impozitul reținut la dividendele plătite în {stamp} (IPC21), în afara "
                    "impozitului unic" + ("" if known else "; cota depinde de anul profitului"),
                    f"Withholding on dividends paid in {stamp} (IPC21), outside the single tax"
                    + ("" if known else "; the rate depends on the profit year"),
                    rule.legal_ref,
                    rule.confidence,
                    True,
                    amount,
                )
            )

    # The park fee: not a tax; the amount is in the resident's own contract.
    fee = current.rule(P + "park_fee_day")
    day = int(fee.number)
    fee_due = dt.date(today.year, today.month, day)
    if fee_due < today:
        fee_due = (
            dt.date(today.year + 1, 1, day)
            if today.month == 12
            else dt.date(today.year, today.month + 1, day)
        )
    out.append(
        Deadline(
            fee_due,
            "Taxa de rezident către administrația parcului (nu este impozit): suma din "
            "contractul tău, cel puțin 150 lei pe lună",
            "Resident fee to the park administration (not a tax): the amount in your "
            "contract, at least 150 MDL a month",
            fee.legal_ref,
            fee.confidence,
            True,
        )
    )

    # Yearly filings for the year before, where the rules of that year give a date.
    for income_year in (today.year - 1, today.year):
        if not has_year(income_year):
            continue
        rules = load_rules(income_year)
        for key in ("isapti17", "annual_verification"):
            rule = rules.rule(P + key)
            if rule.month_day is None:
                if income_year == today.year:
                    out.append(
                        Deadline(
                            None,
                            f"{rule.label_ro} (anul {income_year}): termen neconfirmat",
                            f"{rule.label_en} (year {income_year}): date not confirmed",
                            rule.legal_ref,
                            rule.confidence,
                            True,
                        )
                    )
                continue
            month, day = rule.month_day
            due = dt.date(income_year + 1, month, day)
            if due < today:
                continue
            out.append(
                Deadline(
                    due,
                    f"{rule.label_ro} (anul {income_year})",
                    f"{rule.label_en} (year {income_year})",
                    rule.legal_ref,
                    rule.confidence,
                    True,
                )
            )
    return out


def _legs(row: ItpMonth, rules: MdRules) -> tuple[str, str]:
    """ "7% × 150.000,00 = 10.500,00; minim 1 × 5.220,00 = 5.220,00: se aplică cota"."""
    rate = rules.number(P + "rate")
    per_employee = minimum_per_employee(rules)
    ro = f"{_pct(rate)}% × {_lei(row.revenue)} = {_lei(row.percent_tax)}"
    en = f"{_pct(rate)}% × {_lei_en(row.revenue)} = {_lei_en(row.percent_tax)}"
    if row.minimum is None:
        return (
            f"{ro}; minim necalculat (spune numărul de angajați cu /angajati N)",
            f"{en}; minimum not computed (send the number of employees with /angajati N)",
        )
    ro += f"; minim {row.employees} × {_lei(per_employee)} = {_lei(row.minimum)}"
    en += f"; minimum {row.employees} × {_lei_en(per_employee)} = {_lei_en(row.minimum)}"
    return f"{ro}: {applies_text(row, 'ro')}", f"{en}: {applies_text(row, 'en')}"
