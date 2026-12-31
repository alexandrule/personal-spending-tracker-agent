"""Shared data types for the PFA bookkeeping core.

Everything under ``app/pfa`` is plain Python (standard library only, apart from
the export module) so it can be tested without a database and reused outside
the API. Money is always ``Decimal``. The books are kept in the country's own currency
(the "book currency": RON for Romania, MDL for Moldova; see ``app/pfa/countries.py``).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

EntryKind = Literal["expense", "income"]
Payment = Literal["cash", "bank"]
DocType = Literal["factura", "bon", "chitanta", "extras", "contract", "other"]
Deductibility = Literal["full", "limited", "none", "depreciation"]


@dataclass(frozen=True)
class Entry:
    """One payment made or received, as understood from a message, receipt or statement."""

    kind: EntryKind
    amount: Decimal  # total paid or received, VAT included, in ``currency``
    currency: str = "RON"
    date: dt.date | None = None  # None: the reader could not tell; the caller uses today
    description: str = ""
    counterparty: str | None = None  # supplier (expense) or client (income)
    counterparty_tax_id: str | None = None  # CUI / CIF when known
    payment: Payment | None = None  # numerar or bancă; None when unknown
    doc_type: DocType | None = None
    doc_number: str | None = None
    vat_amount: Decimal | None = None
    confidence: Decimal = Decimal("0.800")
    raw: str = ""
    # Receipts only: True/False when the reader could tell whether the buyer's fiscal code
    # (CUI / CIF / CNP) is printed on the receipt; None when unknown or not a receipt.
    buyer_code_on_receipt: bool | None = None


@dataclass(frozen=True)
class ReadResult:
    """What the reader made of one message or document.

    ``entries``: one or more entries to file.
    ``not_an_entry``: a question, chatter or command; nothing to file.
    ``unsure``: something looks like money but must not be saved without asking;
    ``entries`` then holds the best guess and the question says what to confirm.
    """

    status: Literal["entries", "not_an_entry", "unsure"]
    entries: tuple[Entry, ...] = ()
    question_ro: str | None = None
    question_en: str | None = None
    # "direction": the reader cannot tell whether money came in or went out. The caller
    # must ask with one-tap answers (business income / payment / not a business operation)
    # and must not use the ``kind`` of the best guess.
    ask: str | None = None


@dataclass(frozen=True)
class Profile:
    """Tax facts about one freelancer that change how entries are treated."""

    tax_year: int
    vat_payer: bool = False
    # True when the person is also an employee or pensioner (changes social contributions).
    has_other_insurance: bool = False
    # Which country's rules apply (key in ``app.pfa.countries``) and the tax regime chosen
    # at sign-up (one of that country's ``regimes`` keys, or "unknown").
    country: str = "RO"
    regime: str = "sistem_real"
    # Finer facts behind ``has_other_insurance``; None means the user was not asked.
    salary_at_least_6_min_wages: bool | None = None
    pensioner: bool = False
    # Fiscal losses of earlier years still available, in the book currency.
    carried_losses: Decimal = Decimal(0)
    # The personal exemption was already used at a workplace this year (Moldova, a person
    # declaring through CET18: it is then not applied again). None: the user was not asked.
    exemption_used_at_work: bool | None = None
    # Moldova, IT Park resident: the number of employees who worked at least one day in a
    # month under an employment contract, as stated by the user. ("2026-03", 2) holds
    # from March 2026 on; ("=2026-03", 3) holds for March 2026 only. Empty: never stated.
    headcount: tuple[tuple[str, int], ...] = ()
    # (document number, category) of the user's other filed income records, where the
    # caller gives them: a regime that asks whether money received pays an invoice already
    # recorded uses it to skip the question when the message names that invoice.
    documents: tuple[tuple[str, str], ...] = ()
    # The day the books are looked at. A regime that owes something for a month with no
    # records (a monthly minimum) uses it to stop at the current month. None: the whole
    # ``tax_year`` is shown.
    today: dt.date | None = None


@dataclass(frozen=True)
class Treatment:
    """How one expense is treated for income tax."""

    category: str  # key in the rules data, for example "consumabile"
    label_ro: str
    deductibility: Deductibility
    share: Decimal  # part of the amount deductible before yearly caps, 0..1
    cap_key: str | None = None  # yearly cap applied in the fiscal register, if any
    confidence: Decimal = Decimal("0.800")
    question_ro: str | None = None  # asked when business use is unclear
    question_en: str | None = None
    source: str = ""  # the legal reference this treatment rests on
    explanation_ro: str = ""
    label_en: str = ""
    explanation_en: str = ""
    needs_review: bool = False  # the rule is not confirmed: the bot shows "de verificat"
    # "mixed" was answered and the law gives no percentage: ``share`` is 0 until the user
    # states the business part; ``question_ro``/``question_en`` hold the follow-up question.
    needs_share: bool = False


@dataclass(frozen=True)
class Record:
    """One filed entry, in the book currency of the user's country, ready for the registers."""

    id: str
    kind: EntryKind
    date: dt.date
    amount: Decimal  # VAT included, in the book currency (RON for Romania, MDL for Moldova)
    payment: Payment
    doc_type: str
    doc_number: str
    description: str
    counterparty: str | None = None
    vat_amount: Decimal | None = None  # in the book currency
    # Expense treatment (ignored for income).
    category: str = ""
    deductibility: Deductibility = "full"
    share: Decimal = Decimal(1)
    cap_key: str | None = None
    # Original amount when the payment was not in the book currency.
    original_amount: Decimal | None = None
    original_currency: str | None = None
    fx_rate: Decimal | None = None
    # Fixed assets: the useful life chosen by the user (years) and the date the asset was
    # put into use; None means "use the catalogue default" and "the purchase date".
    useful_life_years: int | None = None
    put_into_use: dt.date | None = None
    # Receipts: whether the buyer's fiscal code is printed on it (None: unknown).
    buyer_code_on_receipt: bool | None = None
