"""The bookkeeping core as the platform sees it: a bundle of injected callables.

The platform never imports ``app.pfa.reader`` and friends at import time; the real
functions are resolved inside ``load_core`` so tests can pass fakes and the app
still starts while the public bot is disabled.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.pfa.types import Entry, Profile, ReadResult, Record, Treatment


@dataclass(frozen=True)
class PfaCore:
    read_message: Callable[[str, date], ReadResult]
    read_receipt_image: Callable[[bytes, str, date], Awaitable[ReadResult]]
    rate_to_ron: Callable[[str, date], Awaitable[Decimal | None]]
    classify: Callable[[Entry, Profile], Treatment]
    build_journal: Callable[[Sequence[Record], int], Any]
    build_fiscal_register: Callable[[Sequence[Record], Profile], Any]
    estimate_taxes: Callable[[Any, Profile], Any]
    export_xlsx: Callable[[Any, Any, Any, str], bytes]
    export_pdf: Callable[[Any, Any, Any, str], bytes]
    year_summary_text: Callable[[Any, Any, str], str]


def load_core() -> PfaCore:
    from app.pfa import classifier, export, fx, ocr, reader, register, summary

    return PfaCore(
        read_message=reader.read_message,
        read_receipt_image=ocr.read_receipt_image,
        rate_to_ron=fx.rate_to_ron,
        classify=classifier.classify,
        build_journal=register.build_journal,
        build_fiscal_register=register.build_fiscal_register,
        estimate_taxes=register.estimate_taxes,
        export_xlsx=export.export_xlsx,
        export_pdf=export.export_pdf,
        year_summary_text=summary.year_summary_text,
    )
