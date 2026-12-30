"""Shared data types for the PFA bookkeeping core.

Everything under ``app/pfa`` is plain Python (standard library only, apart from
the export module) so it can be tested without a database and reused outside
the API. Money is always ``Decimal``; the books are kept in RON.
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


@dataclass(frozen=True)
class Profile:
    """Tax facts about one freelancer that change how entries are treated."""

    tax_year: int
    vat_payer: bool = False
    # True when the person is also an employee or pensioner (changes social contributions).
    has_other_insurance: bool = False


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


@dataclass(frozen=True)
class Record:
    """One filed entry, in RON, ready for the registers."""

    id: str
    kind: EntryKind
    date: dt.date
    amount_ron: Decimal  # VAT included
    payment: Payment
    doc_type: str
    doc_number: str
    description: str
    counterparty: str | None = None
    vat_amount_ron: Decimal | None = None
    # Expense treatment (ignored for income).
    category: str = ""
    deductibility: Deductibility = "full"
    share: Decimal = Decimal("1")
    cap_key: str | None = None
    # Original amount when the payment was not in RON.
    original_amount: Decimal | None = None
    original_currency: str | None = None
    fx_rate: Decimal | None = None
