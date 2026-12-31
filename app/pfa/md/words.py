"""Moldovan usage on top of the shared message reader.

Used only when the bare word "lei" means MDL for the user (``lei_means="MDL"``); the
Romanian path never comes through here. It does three small things:

1. rewrites Moldovan wording into words the shared reader already knows: "12 lei 50 b"
   (bani), "lei românești" (RON), "lei moldovenești" (MDL), and a few Russian-influenced
   words written in Latin letters (zarplata, nalicica, perecislit, predoplata);
2. treats Payoneer, Wise, Paynet and the Moldovan banks (MAIB, MICB, Victoriabank) as
   payment by bank, and money received through them from someone as income from a client;
3. refuses to guess a message written in Cyrillic: nothing is filed and the bot asks.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date

from app.pfa.reader import is_own_account_move
from app.pfa.types import ReadResult

Reader = Callable[[str, date, str, str], ReadResult]

_CYRILLIC = re.compile(r"[\u0400-\u04FF]")
_FLAGS = re.IGNORECASE
# "12 lei 50 b" / "12 lei si 50 b." -> "12 lei 50 bani"
_BANI_SHORT = re.compile(r"(\d\s*(?:lei|leu|mdl)\s+(?:[sș]i\s+)?\d{1,2})\s*b\b\.?", _FLAGS)
_LEI_RO = re.compile(r"\b(?:lei|leu)\s+(?:rom[aâ]ne[sș]ti|rom[aâ]ni|rom\b\.?|ro\b)", _FLAGS)
_LEI_MD = re.compile(r"\b(?:lei|leu)\s+(?:moldovene[sș]ti|mold\b\.?|md\b)", _FLAGS)
_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bmi[- ]?au\s+perecisl\w*", _FLAGS), "mi-au intrat prin transfer"),
    (re.compile(r"\bmi[- ]?a\s+perecisl\w*", _FLAGS), "mi-au intrat prin transfer"),
    (re.compile(r"\bam\s+perecisl\w*", _FLAGS), "am plătit prin transfer"),
    (re.compile(r"\bperecisl\w*", _FLAGS), "transfer"),
    (re.compile(r"\bzarplat[aăey]\b", _FLAGS), "salariu"),
    (re.compile(r"\b(?:cu\s+)?nali[cč]i?[ck]?[aăi]\b", _FLAGS), "numerar"),
    (re.compile(r"\bnalicn\w*", _FLAGS), "numerar"),
    (re.compile(r"\bpredoplat[aă]\b", _FLAGS), "avans"),
)
PROVIDERS = {
    "payoneer": "Payoneer",
    "wise": "Wise",
    "paynet": "Paynet",
    "maib": "MAIB",
    "moldova agroindbank": "MAIB",
    "micb": "MICB",
    "moldindconbank": "MICB",
    "victoriabank": "Victoriabank",
}
_PROVIDER = re.compile(r"\b(" + "|".join(re.escape(name) for name in PROVIDERS) + r")\b", _FLAGS)
_FROM = re.compile(r"\b(?:de la|din partea|from)\s+\S", _FLAGS)
_CLIENT = re.compile(
    r"\b(?:client\w*|customer\w*|comand\w+|proiect\w*|project\w*|firm[aăe]\w*|compani\w+"
    r"|company)\b",
    _FLAGS,
)
_RECEIVED = re.compile(
    r"\b(?:am primit|primit|mi[- ]au intrat|mi[- ]a intrat|au intrat|a intrat|[iî]ncasat\w*|"
    r"received|got|incoming)\b",
    _FLAGS,
)
_PAID = re.compile(
    r"\b(?:am pl[aă]tit|pl[aă]tit|am achitat|achitat|am cump[aă]rat|cump[aă]rat|am trimis|"
    r"trimis|paid|bought|sent|comision\w*|fee|abonament\w*|subscription)\b",
    _FLAGS,
)
# Money that is not business income whoever sent it: the shared reader asks about these.
_NOT_BUSINESS = re.compile(
    r"\b(?:salari\w+|salary|wage\w*|mama|tata|p[aă]rin[tț]\w+|so[tț]\w+|frate\w*|sor[aă]|"
    r"prieten\w*|cadou\w*|gift|[iî]mprumut\w*|loan|restitui\w+|refund\w*|bursa|burs[aă])\b",
    _FLAGS,
)

Q_CYRILLIC = (
    (
        "Nu citesc încă mesaje în rusă. Scrie-mi, te rog, în română sau în engleză, de exemplu: "
        "„am primit 500 EUR de la Acme prin Payoneer”."
    ),
    (
        "I cannot read Russian yet. Please write in Romanian or English, for example: "
        '"received 500 EUR from Acme via Payoneer".'
    ),
)
Q_TRANSFER = (
    "Am înțeles o încasare prin {provider}. O trec ca încasare de la client, din activitate?",
    ("I understood money received through {provider}. Should I file it as income from a client?"),
)


def prepare(text: str) -> str:
    """Rewrite Moldovan wording into words the shared reader knows."""
    out = _BANI_SHORT.sub(lambda m: f"{m.group(1)} bani", text)
    out = _LEI_RO.sub("RON", out)
    out = _LEI_MD.sub("MDL", out)
    for pattern, word in _WORDS:
        out = pattern.sub(word, out)
    return out


def provider_in(text: str) -> str | None:
    found = _PROVIDER.search(text)
    return PROVIDERS[found.group(1).lower()] if found else None


def read(text: str, today: date, default_currency: str, base_reader: Reader) -> ReadResult:
    """Read one message from a Moldovan user. ``base_reader`` is the shared reader."""
    raw = (text or "").strip()
    if _CYRILLIC.search(raw):
        return ReadResult(status="unsure", question_ro=Q_CYRILLIC[0], question_en=Q_CYRILLIC[1])
    prepared = prepare(raw)
    result = base_reader(prepared, today, default_currency, "MDL")
    if prepared != raw and result.entries:
        result = replace(
            result,
            entries=tuple(
                replace(entry, raw=raw) if entry.raw == prepared else entry
                for entry in result.entries
            ),
        )
    provider = provider_in(prepared)
    if provider is None or not result.entries or _NOT_BUSINESS.search(prepared):
        return result
    if is_own_account_move(prepared):
        # Money moved between the user's own accounts: the shared reader's question stands,
        # and a bank named in it does not make it income from a client.
        return result
    entries = tuple(
        replace(entry, payment="bank") if entry.payment is None else entry
        for entry in result.entries
    )
    result = replace(result, entries=entries)
    if len(entries) != 1:
        return result
    entry = entries[0]
    from_someone = bool(_FROM.search(prepared)) or entry.counterparty is not None
    received = bool(_RECEIVED.search(prepared))
    paid = bool(_PAID.search(prepared))
    if paid or not (from_someone or received):
        return result
    as_income = replace(entry, kind="income", description=_describe(entry, provider))
    sure = from_someone and (received or bool(_CLIENT.search(prepared)))
    settled = result.status == "entries" or entry.kind == "income" or result.ask == "direction"
    if sure and settled:
        return ReadResult(status="entries", entries=(as_income,))
    return ReadResult(
        status="unsure",
        entries=(as_income,),
        question_ro=Q_TRANSFER[0].format(provider=provider),
        question_en=Q_TRANSFER[1].format(provider=provider),
    )


def _describe(entry, provider: str) -> str:
    """ "Încasare Acme (Payoneer)" when the reader kept only the provider's name."""
    description = (entry.description or "").strip()
    bare = _PROVIDER.sub("", description).strip(" ,.;:-").lower()
    if bare in ("", "via", "prin", "pe", "de la client", "client", "transfer", "on", "through"):
        who = f" {entry.counterparty}" if entry.counterparty else ""
        return f"Încasare{who} ({provider})"
    return description
