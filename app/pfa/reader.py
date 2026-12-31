"""Reader: what a freelancer types (Romanian or English) -> ``Entry`` objects.

Rule-based: no network, no model call, standard library only. The reader never
decides the tax category; it extracts the facts (kind, amount, currency, date,
document, payment method, counterparty, VAT) and a clean description.

Safety rule: an amount that is not certain is never returned with status
``entries``; the result is ``unsure`` with a question and the best guess.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from app.pfa.own_moves import HOLDER_RE, is_own_move
from app.pfa.types import Entry, ReadResult

_DIA = str.maketrans(
    "ăâîșşțţáéíóúàèìòùäöü’`‘–—\u00a0×",
    "aaissttaeiouaeiouaou'''-- x",
)


def normalize(text: str) -> str:
    """Lower-case and strip diacritics, keeping the string the same length."""
    low = text.lower()
    if len(low) != len(text):
        low = "".join(c.lower() if len(c.lower()) == 1 else c for c in text)
    return low.translate(_DIA)


def _ws(words: str) -> frozenset[str]:
    return frozenset(words.split())


def _rx(pattern: str, flags: int = 0) -> re.Pattern[str]:
    """Compile a pattern in which a plain space means "any run of whitespace"."""
    return re.compile(pattern.replace(" ", r"\s+"), flags)


class _Buf:
    """Two aligned strings: ``work`` (normalized) and ``disp`` (as typed)."""

    __slots__ = ("disp", "work")

    def __init__(self, work: str, disp: str) -> None:
        self.work = work
        self.disp = disp

    def blank(self, a: int, b: int) -> None:
        pad = " " * (b - a)
        self.work = self.work[:a] + pad + self.work[b:]
        self.disp = self.disp[:a] + pad + self.disp[b:]

    def put(self, a: int, b: int, repl: str, right: bool = False) -> bool:
        if len(repl) > b - a:
            return False
        repl = repl.rjust(b - a) if right else repl.ljust(b - a)
        self.work = self.work[:a] + repl + self.work[b:]
        self.disp = self.disp[:a] + repl + self.disp[b:]
        return True

    def scan(self, rx: re.Pattern[str], fn) -> None:
        """Blank every match of ``rx`` for which ``fn(match)`` is true."""
        for m in list(rx.finditer(self.work)):
            if fn(m):
                self.blank(m.start(), m.end())


# ---------------------------------------------------------------- number words
_UNITS = {
    "zero": 0, "unu": 1, "doi": 2, "doua": 2, "trei": 3, "patru": 4, "cinci": 5, "sase": 6,
    "sapte": 7, "opt": 8, "noua": 9, "zece": 10, "unsprezece": 11, "unspe": 11,
    "doisprezece": 12, "douasprezece": 12, "doispe": 12, "douaspe": 12, "treisprezece": 13,
    "treispe": 13, "paisprezece": 14, "paispe": 14, "cincisprezece": 15, "cinspe": 15,
    "saisprezece": 16, "saispe": 16, "saptesprezece": 17, "saptespe": 17, "optsprezece": 18,
    "optspe": 18, "nouasprezece": 19, "nouaspe": 19, "douazeci": 20, "treizeci": 30,
    "patruzeci": 40, "cincizeci": 50, "saizeci": 60, "saptezeci": 70, "optzeci": 80,
    "nouazeci": 90, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_ARTICLES = {"o", "un", "una", "a", "an"}
_MULT = {"suta": 100, "sute": 100, "hundred": 100, "mie": 1000, "mii": 1000, "thousand": 1000,
         "grand": 1000, "miare": 1000}
_HALF = {"jumate", "jumatate", "juma", "jumatea"}
_CUR_WORDS = {
    "lei": "LEI", "leu": "LEI", "leii": "LEI", "leuti": "LEI", "ron": "RON", "roni": "RON",
    "mdl": "MDL", "eur": "EUR", "euro": "EUR", "euros": "EUR", "euroi": "EUR", "eurosi": "EUR",
    "usd": "USD", "dollar": "USD", "dollars": "USD", "dolari": "USD", "dolar": "USD",
    "bucks": "USD", "gbp": "GBP", "pounds": "GBP", "pound": "GBP", "lire": "GBP", "quid": "GBP",
}
_CUR_SYM = {"$": "USD", "€": "EUR", "£": "GBP"}
_CUR_ALT = "|".join(sorted(_CUR_WORDS, key=len, reverse=True))
_TOK = re.compile(r"\d+(?:[.,]\d+)?|[a-z]+|\S")
_TENS_HYPHEN = re.compile(r"(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)-(?=[a-z])")
_HALF_OF = _rx(r"\b(?:juma|jumate|jumatate|jumatea) de (mie|suta)\b|\bhalf a (grand|hundred)\b")
_ONE_LEU = _rx(r"\b(?:un|1) leu\b")
_AND_HALF = _rx(r"\b(\d+) (" + _CUR_ALT + r") (?:si )?(?:jumate|jumatate|juma)\b")
_AND_BANI = _rx(r"\b(\d+) (lei|leu|ron) (?:si )?(\d{1,2}) (?:de )?bani\b")


def _fmt(value: float) -> str:
    return f"{value:f}".rstrip("0").rstrip(".")


def _number_words(buf: _Buf) -> None:
    """Rewrite number words as digits in place ("doua sute" -> "200")."""
    for m in list(_HALF_OF.finditer(buf.work)):
        word = m.group(1) or m.group(2)
        buf.put(m.start(), m.end(), "500" if word in ("mie", "grand") else "50", True)
    for m in list(_ONE_LEU.finditer(buf.work)):
        buf.put(m.start(), m.end(), "1 leu")
    t = _TENS_HYPHEN.sub(lambda m: m.group(1) + " ", buf.work)
    toks = [(m.group(0), m.start(), m.end()) for m in _TOK.finditer(t)]
    n = len(toks)
    i = 0
    while i < n:
        j, total, cur, used_mult, last_mult = i, 0.0, 0.0, False, 0
        only_article, started = True, False
        while j < n:
            w = toks[j][0]
            if j > i and t[toks[j - 1][2]:toks[j][1]] not in ("", " "):
                break
            nxt = toks[j + 1][0] if j + 1 < n else ""
            nxt2 = toks[j + 2][0] if j + 2 < n else ""
            if w in _UNITS and not (
                w == "noua" and not started and nxt not in _MULT and nxt not in _CUR_WORDS
                and nxt != "de"
            ):
                cur += _UNITS[w]
                only_article = False
            elif w in _ARTICLES and not started and nxt in _MULT:
                cur += 1
            elif w[0].isdigit() and not started and nxt in _MULT:
                cur += float(w.replace(",", "."))
                only_article = False
            elif (
                w[0].isdigit() and started and last_mult and "." not in w and "," not in w
                and float(w) < last_mult and nxt not in _MULT
            ):
                cur += float(w)
                j += 1
                break
            elif w in _MULT and started:
                if cur == 0:
                    cur = 1
                if _MULT[w] == 1000:
                    total += cur * 1000
                    cur = 0
                else:
                    cur *= 100
                used_mult, last_mult = True, _MULT[w]
            elif w in ("suta", "hundred", "grand") and not started:
                total, cur = (1000.0, 0.0) if _MULT[w] == 1000 else (0.0, 100.0)
                used_mult, last_mult = True, _MULT[w]
            elif w in _HALF and last_mult:
                cur += last_mult / 2
                j += 1
                break
            elif (
                w in ("si", "and") and started and (nxt in _UNITS or nxt in _HALF)
                and not (nxt2 in _MULT and total == 0 and not used_mult)
            ):
                pass
            else:
                break
            started = True
            j += 1
        while j > i and toks[j - 1][0] in ("si", "and"):
            j -= 1
        value = total + cur
        ok = False
        if j > i and value > 0:
            nxt = toks[j][0] if j < n else ""
            nxt2 = toks[j + 1][0] if j + 1 < n else ""
            followed_by_cur = (
                nxt in _CUR_WORDS or nxt in _CUR_SYM or (nxt == "de" and nxt2 in _CUR_WORDS)
            )
            digit_only = j == i + 1 and toks[i][0][0].isdigit()
            ok = (used_mult or (followed_by_cur and not only_article)) and not digit_only
        if ok and buf.put(toks[i][1], toks[j - 1][2], _fmt(value), True):
            i = j
        else:
            i += 1
    for m in list(_AND_BANI.finditer(buf.work)):
        buf.put(m.start(), m.end(), f"{m.group(1)}.{int(m.group(3)):02d} {m.group(2)}")
    for m in list(_AND_HALF.finditer(buf.work)):
        buf.put(m.start(), m.end(), f"{m.group(1)}.5 {m.group(2)}")


# ---------------------------------------------------------------- dates
_MONTHS: dict[str, int] = {}
for _i, _names in enumerate(
    [
        "ianuarie ian january jan", "februarie feb february", "martie mar march",
        "aprilie apr april", "mai may", "iunie iun june jun", "iulie iul july jul",
        "august aug", "septembrie sept sep september", "octombrie oct october",
        "noiembrie noi nov november", "decembrie dec december",
    ],
    1,
):
    for _n in _names.split():
        _MONTHS[_n] = _i
_MONTH_ALT = "|".join(sorted(_MONTHS, key=len, reverse=True))
_WD = {
    "luni": 0, "lunea": 0, "monday": 0, "mon": 0, "marti": 1, "martea": 1, "tuesday": 1,
    "tue": 1, "tues": 1, "miercuri": 2, "miercurea": 2, "wednesday": 2, "wed": 2, "joi": 3,
    "joia": 3, "thursday": 3, "thu": 3, "thurs": 3, "vineri": 4, "vinerea": 4, "friday": 4,
    "fri": 4, "sambata": 5, "saturday": 5, "sat": 5, "duminica": 6, "sunday": 6,
}
_WD_ALT = "|".join(sorted(_WD, key=len, reverse=True))
_SMALL = {
    "o": 1, "un": 1, "una": 1, "a": 1, "an": 1, "one": 1, "doua": 2, "doi": 2, "two": 2,
    "trei": 3, "three": 3, "patru": 4, "four": 4, "cinci": 5, "five": 5, "sase": 6, "six": 6,
    "sapte": 7, "seven": 7, "couple": 2, "cateva": 3,
}
_N = r"(\d{1,2}|" + "|".join(_SMALL) + r")"
_CUR_AFTER = r"(?! ?(?:" + _CUR_ALT + r")\b)"

_D_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_D_DMY = re.compile(r"(?<![\d.,/-])(\d{1,2})([./-])(\d{1,2})\2(\d{4}|\d{2})(?![\d/-])")
_D_DAY_MONTH = _rx(
    r"\b(?:(?:pe|din|in|on|la|data de|the) )*(\d{1,2})(?:st|nd|rd|th)? (?:of )?("
    + _MONTH_ALT + r")\b\.?(?: (20\d{2})\b)?"
)
_D_MONTH_DAY = _rx(
    r"\b(?:(?:on|in) )?(" + _MONTH_ALT + r")\.? (?:the )?(\d{1,2})(?:st|nd|rd|th)?\b"
    r"(?!\s?(?:lei|ron|eur|usd|mdl|[.,]\d))(?:,? (20\d{2})\b)?"
)
_D_PREP_DM = _rx(
    r"\b(?:pe data de|in data de|data de|din data de|pe|din|on|data) (\d{1,2})[./](\d{1,2})\b"
    r"(?![.,]?\d)" + _CUR_AFTER
)
_D_SLASH = re.compile(r"(?<![\d.,/])(\d{1,2})/(\d{1,2})(?![\d/])")
_D_ORD = _rx(r"\b(?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)\b")
_D_PE = _rx(
    r"\b(?:pe data de|in data de|pe|on the) (\d{1,2})\b"
    r"(?=\s*$|\s*[,;:!.]|\s+(?:am|la|cu|pentru|in|si|i|for|at|luna|prin|by|via|din|numerar"
    r"|cash|card|transfer|a|ale|curent\w*)\b)"
)
_D_DBY = _rx(
    r"\b(?:alaltaieri|alaltaeri|alalta ieri|alataieri|(?:the )?day before yesterday)\b"
)
_D_DAYS_AGO = _rx(
    r"\bacum " + _N + r" (?:de )?zile\b|\b" + _N + r" (?:de )?zile in urma\b|\b" + _N
    + r" (?:of )?days? (?:ago|back)\b"
)
_D_WEEKS_AGO = _rx(r"\bacum " + _N + r" saptaman[ia]\b|\b" + _N + r" weeks? ago\b")
_D_WEEK_WD = _rx(
    r"\b(?:saptamana trecuta|last week)(?: on| pe)? (" + _WD_ALT + r")\b|\b(" + _WD_ALT
    + r") (?:din |of )?(?:saptamana trecuta|last week)\b"
)
_D_LAST_WEEK = _rx(r"\b(?:saptamana trecuta|last week)\b")
_D_ONE_DAY = _rx(r"\bacum o zi\b|\ba day ago\b")
_D_WD = _rx(
    r"(?<![a-z0-9])(?<!\d\x20)(last |past |this |on |de )?(" + _WD_ALT
    + r")(?![a-z])( (?:trecuta|trecut|asta|aceasta))?"
)
_D_YESTERDAY = _rx(
    r"\b(?:ieri seara|ieri dimineata|ieri|yesterday|yesteday|yesterdy|yday|aseara|asear"
    r"|last night)\b"
)
_D_TODAY = _rx(
    r"\b(?:azi dimineata|in seara asta|azi|astazi|today|tonight|diseara|this morning"
    r"|this evening|dimineata|adineauri|earlier today|just now)\b"
)
_IN_USE_DATE = _rx(
    r"\b(?:pus[ae]? in functiune|dat[ae]? in folosinta|punere[a]? in functiune|put into use"
    r"|commissioned|in use (?:from|since))(?: (?:la|pe|din|in|on|from|since))?(?: data de)? "
    r"(?P<day>\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{1,2}-\d{1,2}"
    r"|\d{1,2} (?:" + _MONTH_ALT + r")(?: \d{4})?)"
)
_LUNI_COUNT = re.compile(r"(?:\d|cateva|multe|doua|trei|de)\s+$")


def _safe(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _past_md(today: date, m: int, d: int, y: int | None = None) -> date | None:
    """Day and month -> the most recent such date that is not in the future."""
    if y is not None:
        return _safe(y if y > 99 else 2000 + y, m, d)
    c = _safe(today.year, m, d)
    if c is None:
        return None
    if c > today + timedelta(days=1):
        c = _safe(today.year - 1, m, d)
    return c


def _num(s: str) -> int:
    return int(s) if s.isdigit() else _SMALL[s]


def _extract_date(buf: _Buf, today: date) -> date | None:
    """Find a date expression, blank it out of the text, return the date."""
    found: list[date] = []

    def take(dt: date | None) -> bool:
        if dt is None:
            return False
        if not found:
            found.append(dt)
        return True

    def dmy(m: re.Match[str]) -> bool:
        d, mo, y = int(m[1]), int(m[3]), int(m[4])
        dt = _past_md(today, mo, d, y)
        if dt is None and mo > 12 and d <= 12:
            # Not Romanian order (month first, as in 03/14/2026): only one reading is valid.
            dt = _past_md(today, d, mo, y)
        return take(dt)

    def dom(m: re.Match[str]) -> bool:
        d = int(m[1])
        if not 1 <= d <= 31:
            return False
        y, mo = today.year, today.month
        if d > today.day:
            mo -= 1
            if mo == 0:
                y, mo = y - 1, 12
        return take(_safe(y, mo, d))

    def week_wd(m: re.Match[str]) -> bool:
        w = _WD[m[1] or m[2]]
        monday = today - timedelta(days=today.weekday())
        return take(monday - timedelta(days=7) + timedelta(days=w))

    def wd(m: re.Match[str]) -> bool:
        if m[2] == "luni" and _LUNI_COUNT.search(buf.work[:m.start()] + (m[1] or "")):
            return False  # "3 luni" = three months, not Monday
        delta = (today.weekday() - _WD[m[2]]) % 7
        if delta == 0 and (m[1] in ("last ", "past ") or (m[3] and "trecut" in m[3])):
            delta = 7
        return take(today - timedelta(days=delta))

    buf.scan(_D_ISO, lambda m: take(_safe(int(m[1]), int(m[2]), int(m[3]))))
    buf.scan(_D_DMY, dmy)
    buf.scan(
        _D_DAY_MONTH,
        lambda m: take(_past_md(today, _MONTHS[m[2]], int(m[1]), int(m[3]) if m[3] else None)),
    )
    buf.scan(
        _D_MONTH_DAY,
        lambda m: take(_past_md(today, _MONTHS[m[1]], int(m[2]), int(m[3]) if m[3] else None)),
    )
    buf.scan(_D_PREP_DM, lambda m: take(_past_md(today, int(m[2]), int(m[1]))))
    buf.scan(_D_SLASH, lambda m: take(_past_md(today, int(m[2]), int(m[1]))))
    buf.scan(_D_ORD, dom)
    buf.scan(_D_PE, dom)
    buf.scan(_D_DBY, lambda m: take(today - timedelta(days=2)))
    buf.scan(
        _D_DAYS_AGO, lambda m: take(today - timedelta(days=_num(m[1] or m[2] or m[3])))
    )
    buf.scan(_D_WEEKS_AGO, lambda m: take(today - timedelta(days=7 * _num(m[1] or m[2]))))
    buf.scan(_D_WEEK_WD, week_wd)
    buf.scan(_D_LAST_WEEK, lambda m: take(today - timedelta(days=7)))
    buf.scan(_D_ONE_DAY, lambda m: take(today - timedelta(days=1)))
    buf.scan(_D_WD, wd)
    buf.scan(_D_YESTERDAY, lambda m: take(today - timedelta(days=1)))
    buf.scan(_D_TODAY, lambda m: take(today))
    return found[0] if found else None


# ---------------------------------------------------------------- facts around the amount
_TAX_ID = _rx(
    r"\b(?:c\.?u\.?i\.?|c\.?i\.?f\.?|cod fiscal|cod unic(?: de inregistrare)?|vat id|tax id"
    r"|cod tva)\s?[:=]?\s?(ro\s?)?(\d{2,10})\b"
)
_PERCENT = re.compile(r"\d+(?:[.,]\d+)?\s?(?:%|la suta\b|percent\b|procente?\b)")
_VAT_WORD = r"(?:t\.?v\.?a\.?|vat)"
_NUM = r"(\d{1,3}(?:[ .,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
_VAT_AFTER = _rx(
    r"(?:\b(?:din care|of which|incl\.?|inclusiv|including|cu|with) )?\b" + _VAT_WORD
    + r"(?: de| of| in valoare de| inclus| included)?\s?[:=]?\s?" + _NUM
    + r"(?![\d.,]*\d)(?: ?(?:" + _CUR_ALT + r")\b)?"
)
_VAT_BEFORE = _rx(
    r"\b(?:din care|of which|including|inclusiv|incl\.?) " + _NUM + r"(?: (?:" + _CUR_ALT
    + r"))?(?: de)? " + _VAT_WORD + r"\b"
)
_VAT_EXTRA = _rx(
    r"(?:\+|\bplus|\bfara|\bfar|\bexcl\.?|\bexclusiv|\bexcluding|\bwithout|\bex|\bnet of"
    r"|\bbefore) ?" + _VAT_WORD + r"\b"
)
_VAT_LEFT = _rx(
    r"\b(?:(?:cu|with|incl\.?|inclusiv|including) )?" + _VAT_WORD + r"(?: inclus| included)?\b"
)

_DOC_WORD = (
    r"(?P<w>factur\w*|fact\b\.?|fct\b\.?|invoice\w*|inv\b\.?|bonul fiscal|bon fiscal|bonul|bon(?![a-z])"
    r"|receipt|chitant\w*|extrasul de cont|extras de cont|extrasul|extras|bank statement"
    r"|statement|contractul|contract)"
)
_DOC_RE = re.compile(
    r"(?<![a-z])" + _DOC_WORD
    + r"(?:\s+fiscal[ae]?)?(?P<ref>\s*(?:(?P<sm>seria|serie|ser\.?)\s*(?P<series>[a-z]{1,8})"
    r"\s*,?\s*)?"
    r"(?:(?P<nr>nr\b\.?|numarul|numar|number|no\b\.?|#)\s*)?"
    r"(?P<num>(?:[a-z]{1,6}[-/]?(?=\d)|(?P<sp>[a-z]{2,4}\s(?=\d{2,})))?\d+(?:[/-]\d+)*))?"
)
_DOC_NR_LATER = re.compile(
    r"(?<![a-z])" + _DOC_WORD.replace("?P<w>", "?:")
    + r"(?:\s+[a-z][\w&.-]*){1,3}?\s+(?P<mark>(?:seria\s+(?P<series>[a-z]{1,8})\s*,?\s*)?"
    r"(?:nr\b\.?|numarul|numar|#)\s*(?P<num>[a-z]{0,6}[-/]?\d+(?:[/-]\d+)*))"
)
_DOC_NUM_IS_AMOUNT = re.compile(
    r"[.,]\d|\s?k\b|\s?(?:de\s)?(?:" + _CUR_ALT + r")\b|\s?[$€£]|[ .,]\d{3}\b|\s?(?:"
    + _MONTH_ALT + r"|buc|x)\b"
)
_LOOKS_DATE = re.compile(r"\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?")
_DOC_TYPES = (
    ("fact", "factura"), ("fct", "factura"), ("inv", "factura"), ("bon", "bon"),
    ("receipt", "bon"), ("chitant", "chitanta"), ("extras", "extras"), ("bank", "extras"),
    ("statement", "extras"), ("contract", "contract"),
)
_DOC_LABEL = {
    "factura": "factura", "bon": "bon", "chitanta": "chitanța", "extras": "extras",
    "contract": "contract",
}

_PAY_CASH = _rx(
    r"\b(?:(?:in |cu |prin |by |with |paid )?(?:numerar|cash|bani gheata|bani lichizi)|in mana)\b"
)
_PAY_BANK = _rx(
    r"\b(?:(?:cu |prin |pe |by |via |with |din |in |on )?(?:the )?(?:cardul|card|transfer bancar"
    r"|bank transfer|wire transfer|transfer|virament bancar|virament|wire|ordin de plata|op"
    r"|banca|bank|revolut|bt pay|apple pay|google pay|pos|contactless|internet banking"
    r"|online banking|home banking|iban|paypal|wise|stripe)|(?:in|pe|din) cont(?:ul)?)\b"
)
# "am virat 500 lei", "mi-au transferat", "wired": the verb itself says bank transfer.
_PAY_TRANSFER_VERB = _rx(r"\b(?:virat[ae]?|transferat[ae]?|wired|transferred)\b")
_PAY_KEEP = re.compile(r"banca|bank|card|cardul|pos|transfer|paypal|stripe|revolut|wise")
_PAY_KEEP_BEFORE = re.compile(r"(?:comision\w*|tax[ae]|dobanda|fees?|abonament|cont|charges?)\s+$")
_PAY_KEEP_AFTER = re.compile(r"\s+(?:fees?|comision\w*|charges?|statement)\b")
_OP_NUM = re.compile(r"\b(?:op|ordin de plata|ordinul de plata)\s*(?:nr\b\.?\s*)?(\d+)\b")
_NOT_CARD = _rx(
    r"\bcard(?:ul|uri)? (?:de memorie|sd|video|grafic|de vizita|cadou)\b"
    r"|\b(?:memory|sd|business|gift|graphics|video|sim) cards?\b|\bcarti de vizita\b"
)

_CUE_RX = {
    "bill": _rx(
        r"\b(?:am primit|a venit|mi[- ]?a venit|a sosit|received|got) (?:o |noua |an? |the |my )?"
        r"(?:factura|bill|invoice)\b"
    ),
    "income": _rx(
        r"\b(?:am incasat|incasat[ae]?|incasarea|incasare|incasari"
        r"|mi[- ]?a(?:u)? (?:platit|virat|achitat|transferat|intrat|trimis|facut plata)"
        r"|ne[- ]?a(?:u)? (?:platit|virat|achitat)|mi s[- ]?a(?:u)? (?:platit|virat|achitat)"
        r"|(?:a|au) intrat|(?:a|au) (?:platit|achitat|virat)|(?:platit|achitat)[ae]? de(?! mine)"
        r"|got paid|paid me|pays me|payment (?:received|from)|plata (?:primita|de la)"
        r"|received (?:a |the )?payment|invoice paid|(?:was|been) paid|collected|cashed in"
        r"|paid by(?! (?:the |my |a )?(?:card|cash|bank|wire|transfer|paypal|revolut|credit"
        r"|debit|check))"
        r"|client(?:ul)? (?:\S+ )?(?:paid|has paid)|payout|plata incasata)\b"
    ),
    "received": _rx(
        r"\b(?:am primit|primit[ae]?|received|recieved"
        r"|mi[- ]?a(?:u)? (?:dat|returnat|intors|restituit|inapoiat|venit|aruncat|bagat|adus"
        r"|expediat|remis)"
        r"|am vandut|vandut|sold|earned|am castigat|castigat|gave me|sent me"
        r"|got (?:my |a |the |paid )?(?=\S+ .*\bfrom\b)"
        r"|got (?:an? |the |my )?(?:advance|payment|deposit|transfer|wire|money|avans))\b"
    ),
    "issued": _rx(
        r"\b(?:am emis|emis[ae]?|am facturat|facturat|am trimis factura|issued|invoiced"
        r"|sent (?:an? |the )?invoice|billed)\b"
    ),
    "expense": _rx(
        r"\b(?:am platit|platit[ae]?|am achitat|achitat[ae]?|am cumparat|cumparat[ae]?|am luat"
        r"|luat|am dat|dat|am cheltuit|cheltuit|m[- ]?a costat|a costat|costat|am comandat"
        r"|comandat|plata|i(?:'ve| have)? paid|paid|pay|i(?:'ve| have)? bought|bought|buy"
        r"|purchased|purchase|i(?:'ve| have)? spent|spent|ordered|payment|cost me|grabbed"
        r"|expense|cheltuial[ae]|am alimentat|alimentat|am facut plinul|am pus|achizitionat"
        r"|achizitie|am scos|am bagat|am spart|am tocat|am ars|am papat|am aruncat|blew"
        r"|shelled out|forked out|splurged)\b"
    ),
    "pure": _rx(
        r"\b(?:salari\w*|salar|leafa|salary|paycheck|payday|wages?|pensi[ea]|pension|alocati[ea]"
        r"|bursa|scholarship|dividend\w*|dobanda|dobanzi|cashback|refund\w*|ramburs\w*"
        r"|restitui\w*|retur\w*|reimburse\w*|decont\w*|somaj|indemnizati\w*|mostenire"
        r"|inheritance|tax return|bonus\w*|prima de (?:craciun|paste|vacanta))\b"
    ),
    "soft": _rx(
        r"\b(?:cadou\w*|gift\w*|mama|tata|mami|tati|mom|dad|mum|mother|father|parinti\w*|parents"
        r"|sotia|sotul|wife|husband|prieten\w*|friend\w*|frate\w*|sora|brother|sister|bunic\w*"
        r"|grandma|grandpa|ziua mea|birthday|inapoi|back|datori[ea]|loto|lottery|pariu\w*"
        r"|chirias\w*|tenant|am gasit|found|coleg\w*|colleague|vecin\w*|neighbou?r|iubit\w*"
        r"|girlfriend|boyfriend|unchi\w*|matus\w*|olx|vinted)\b"
    ),
    "loan": _rx(
        r"\b(?:imprumut\w*|loan|lent|borrowed|credit (?:de nevoi|bancar|ipotecar)|rata la credit"
        r"|un credit|a credit(?! note| card)|linie de credit|overdraft|descoperit de cont)\b"
    ),
    "internal": _rx(
        r"\b(?:bancomat\w*|atm|retragere\w*|am retras|retras|am scos (?:bani|numerar|cash|\d)"
        r"|am ridicat (?:bani|numerar|cash)|ridicare (?:de )?numerar|cash(?:ed)? out"
        r"|withdrew|withdrawal|withdrawn|am depus|depunere|depus|deposited|cash deposit"
        r"|intre conturi|between (?:my )?accounts|alimentare cont|am alimentat contul|top[- ]?up"
        r"|schimb valutar|am schimbat|exchanged|currency exchange)\b"
    ),
    "biz": _rx(
        r"\b(?:client\w*|customer|factur\w*|fact|invoice\w*|srl|s\.r\.l|pfa|proiect\w*|project"
        r"|servici\w*|services?|contract\w*|onorari\w*|fee|avans|advance|deposit|prestar\w*"
        r"|prestat\w*|consultanta|consulting|lucrare\w*|comanda|upwork|fiverr|freelance\w*"
        r"|colaborare|comision\w*|commission|royalt\w*|drepturi de autor|chitant\w*|transa"
        r"|milestone|retainer|sedinta|sesiune|session|work|munca|gig)\b"
    ),
}

# ---------------------------------------------------------------- direction of the money
# The reader never guesses whether money came in or went out. A message is filed without a
# question only when it has a recognised paying context (a pay verb, a known expense word,
# a supplier document, a shop) or a recognised receiving context; everything else, and
# every message whose signals conflict, gets the one-tap direction question.
_PENSION_PAID = _rx(
    r"\b(?:pensi\w* (?:facultativ\w*|privat\w*|ocupational\w*|paneuropean\w*)"
    r"|pilon\w*(?: (?:3|iii|trei|_))?|pillar (?:3|iii|three|_)|pepp|fond\w* de pensii"
    r"|contributi\w* (?:la |pentru |de )?(?:fondul de )?pensi\w*"
    r"|(?:voluntary|private|personal|occupational) pension|pension (?:contribution|fund|plan"
    r"|scheme))\b"
)
_PENSION_WORD = re.compile(r"pensi[ea]|pension")
_INTEREST = _rx(
    r"\b(?:dobanda|dobanzi|dobanzile|dobanzii|dobanzilor|(?<!of\x20)(?<!personal\x20)interest"
    r"(?! in\b))\b"
)
_LOAN_CTX = _rx(
    r"\b(?:credit\w*|imprumut\w*|loan|mortgage|ipotec\w*|leasing\w*|rata|ratei|ratele"
    r"|instalment|installment)\b"
)
_LOAN_REPAY = _rx(
    r"\b(?:rata|ratei|ratele|rate la|instalment|installment|repaid|repay\w*|rambursa\w*"
    r"|am restituit|am platit|platit[ae]?|am achitat|achitat[ae]?|paid|payment|plata"
    r"|principal\w*|mortgage payment)\b"
)
_PRINCIPAL = _rx(r"\b(?:principal\w*|capital\w*)\b")
_OWN_MONEY = (
    r"(?:banii mei|bani(?:i)? proprii|bani(?:i)? personali|economiile mele"
    r"|economii(?:le)? personale|buzunarul meu|buzunar|contul (?:meu )?personal"
    r"|(?:my )?own money|(?:my )?own funds|(?:my )?personal money|my savings"
    r"|my (?:own )?pocket|personal funds|my personal account)"
)
_BIZ_ACCOUNT = (
    r"(?:(?:in|pe|la) (?:contul|casa|casieria|cont)(?: (?:bancar|curent))?(?: (?:de|al|a|pentru))?"
    r" (?:firm\w*|pfa|activitat\w*|afacer\w*|business)"
    r"|(?:in|into|to) (?:the |my )?(?:business|company|pfa|work)(?: bank)? account)"
)
# "am pus 2000 lei din banii mei în contul PFA", "aport", "put my own money into the
# business account": the owner's own money, neither income nor an expense.
_OWN_MONEY_IN = _rx(
    rf"\b{_OWN_MONEY}\b.*\b{_BIZ_ACCOUNT}\b|\b{_BIZ_ACCOUNT}\b.*\b{_OWN_MONEY}\b"
    r"|\b(?:am pus|pus|am depus|depus|am bagat|bagat|am adus|am virat|am transferat"
    r"|am alimentat|put|deposited|added|paid in|moved|transferred|topped up)\b.*\b"
    + _BIZ_ACCOUNT
    + r"\b|\baport\w*\b|\bcapital injection\b|\bowner'?s? contribution\b"
)
_MONEY_OBJ = r"(?:(?:\S+ )?(?:\d|[$€£])|(?:niste |some |the |my )?(?:bani\w*|suma|plata|avansul|restul|money|cash|funds))"
# "mi-au pus 300 lei pe card": someone did something with money toward the user. The verb
# is not one the reader knows, so the direction is asked; "mi-a luat / taxat / retras"
# take money from the user and stay on the paying side.
_DATIVE = _rx(
    r"\b(?:mi|ne)[- ]?(?:au|a)(?![a-z]) (?:mai |si |tot |deja |iar )?(?P<v>[a-z]+) " + _MONEY_OBJ
)
_DATIVE_OUT = _ws(
    "luat taxat retras oprit facturat cerut costat tras perceput scazut debitat blocat furat"
    " mancat incasat"
)
_ME_EN = _rx(r"\b(?P<v>[a-z']+) me (?:(?:about|around|another) )?" + _MONEY_OBJ)
_ME_OUT = _ws(
    "cost costs charged charge charges billed fined ran took owes owe owed set for to with"
    " from on at by and of invoiced"
)
_ARRIVED = _rx(
    r"\b(?:au|a|s[- ]?au|s[- ]?a) (?:mai )?(?:venit|ajuns|aparut|sosit|picat|cazut|creditat"
    r"|virat|transferat|depus) (?:in cont |pe card )?" + _MONEY_OBJ
    + r"|\b(?:landed|arrived|came in|came through|showed up|credited|incoming)\b"
    r"|\bhit my (?:account|card|bank)\b"
)
_FROM_ROLE = _rx(
    r"\b(?:de la|din partea|from) (?:(?:un|o|the|a|an|my|our|niste|some) )?(?:client\w*"
    r"|customer\w*|firma|firmei|firme|compani\w*|company|beneficiar\w*|partener\w*"
    r"|angajator\w*|employer|cumparator\w*|buyer|pacient\w*|patient\w*|elev\w*|student\w*"
    r"|cursant\w*|chirias\w*|tenant\w*)\b"
)
_FROM_NAME = re.compile(
    r"(?<![\w])(?i:de la|din partea|from)\s+(?:(?i:dl|dna|domnul|doamna|mr|mrs|ms)\.?\s+)?"
    r"(?P<name>[A-ZĂÂÎȘȚ][\w&'’.-]*(?:\s+[A-ZĂÂÎȘȚ][\w&'’.-]*)?)"
)
# A verb of taking whose object is the money itself: "am luat 500 lei de la ...".
_TAKE_MONEY = _rx(
    r"\b(?:am luat|luat|am ridicat|am strans|took|got|picked up|collected) " + _MONEY_OBJ
)
_MY_SHARE = _rx(
    r"\b(?:partea mea|cota mea|contributia mea|jumatatea mea|my share|my part|my half|my cut"
    r"|my portion|am dat eu|am platit eu|eu am dat|eu am platit|din care eu|mie mi[- ]a revenit"
    r"|i paid|i covered|i chipped in|i put in)\b"
)
# A phone number is never an amount: "+40 722 123 456", "0722 123 456", "069 123 456".
_PHONE = re.compile(
    r"(?<![\w.,])(?:\+\d{1,3}[ .-]?\(?\d{2,3}\)?|\(?0\d{2,3}\)?)(?:[ .-]?\d{2,4}){2,3}"
    r"(?![\d.,]*\d)(?!\s?(?:" + _CUR_ALT + r")\b)"
)
# "fără factură", "n-am bon", "no receipt": the word names a document that does not exist.
_NO_DOC = _rx(
    r"\b(?:fara|n[- ]?am|nu am|nu are|lipsa|no|without(?: an?)?|lost the|am pierdut)"
    r" (?:niciun |nicio |vreun |vreo |primit |any )?(?:factur\w*|bon\w*|contract\w*"
    r"|chitant\w*|receipt|invoice|document\w*|paperwork)\b"
)
_PILLAR_NO = _rx(r"\b(?:pilon(?:ul)?|pillar) ([1-3])\b")
_FEE_WORD = _rx(r"\b(?:comision\w*|fees?|charged me|taxa de|commission)\b")
_DIRECTION_WHY = frozenset({"direction", "direction_interest", "direction_loan", "direction_own"})


def _known_expense_word(whole: str) -> bool:
    """True when the rule data knows a word of the message as something one pays for."""
    try:
        from app.pfa import classifier
        from app.pfa.rules import available_years

        return bool(classifier._best_matches(whole, max(available_years())))
    except Exception:  # noqa: BLE001 - the reader must work without the rule data
        return False


def _from_someone(work: str, disp: str) -> bool:
    """ "de la clientul X", "from Maria": money that comes from another person or firm."""
    if _FROM_ROLE.search(work):
        return True
    for m in _FROM_NAME.finditer(disp):
        first = normalize(m.group("name")).split()[0].strip(".,'")
        whole_name = normalize(m.group("name")).strip(".,'")
        if first in _NOT_NAME or first in _BRANDS or whole_name in _BRANDS:
            continue
        if HOLDER_RE.match(first) or HOLDER_RE.match(whole_name):
            continue
        return True
    return False


def _toward_user(work: str) -> bool:
    """Wording that says someone moved money toward the user, with a verb not known."""
    m = _DATIVE.search(work)
    if m and m.group("v") not in _DATIVE_OUT:
        return True
    m = _ME_EN.search(work)
    if m and m.group("v") not in _ME_OUT:
        return True
    return bool(_ARRIVED.search(work))


_NEG_RE = _rx(
    r"\b(?:inca nu|nu|n|not|never|didn'?t|haven'?t|hasn'?t|did not|have not|has not|fara sa)[- ]"
    r"(?:mi[- ]|ne[- ]|i[- ]|yet |inca |been )?(?:am |a |au |s[- ]?a |been )?"
    r"(?:platit|incasat|cumparat|primit|achitat|virat|paid|pay|received|receive|bought|buy"
    r"|collected)\w{0,2}\b"
)
_PLAN_RE = _rx(
    r"\b(?:budget|buget\w*|limita|limit|goal|target|obiectiv|economi\w+|savings?|saved"
    r"|pus deoparte|put aside|set aside|reducere|reduceri|discount|oferta|promotie|promo"
    r"|on sale|ar costa|o sa coste|va costa|would cost|will cost|costs?|costa"
    r"|trebuie sa|trebuia sa|ar trebui|am de (?:platit|incasat|primit|dat|recuperat|luat)"
    r"|de platit|de incasat|de plata|need to|have to|should|vreau sa|as vrea|want to|wanna"
    r"|plan to|planning|thinking of|ma gandesc|o sa|voi \w+|urmeaza|will|going to|gonna|maine"
    r"|tomorrow|next week|saptamana viitoare|luna viitoare|next month|remind\w*|aminteste\w*"
    r"|reminder|soldul|balance|mai am|ramas|remaining|datorez|owe|owes|imi datoreaza|pretul"
    r"|pret|price|prices|s-a scumpit|s-au scumpit|s-a ieftinit|cursul|curs valutar"
    r"|exchange rate|inflati\w+|worth|valoreaza|sterge|delete|arata|show|raport|report|export"
    r"|seteaza|cat am|how much|cati bani|ce am cheltuit|what did i|due|scadent\w*|proforma"
    r"|estimare|estimate|deviz|quote|astept|waiting for|neplatit\w*|neincasat\w*|unpaid"
    r"|overdue|restant\w*|daca|if)\b"
)
_PAST_RE = _rx(
    r"\b(?:am (?:platit|cheltuit|dat|cumparat|luat|achitat|incasat|primit|comandat|alimentat)"
    r"|i(?:'ve| have)? (?:paid|spent|bought|received|got)|m[- ]?a costat|a costat|cost me"
    r"|spent|paid|bought|purchased|(?<!de\x20)incasat[ae]?|incasare"
    r"|mi[- ]?a(?:u)? (?:platit|virat|achitat|dat|trimis)|got paid|received)\b"
)
_QUESTION_RE = _rx(
    r"\?\s*$|^(?:cat|cate|cati|care|unde|cand|ce|cum|de ce|how|what|when|where|why|who|which"
    r"|is|are|do|does|did|can|could|should|pot|poti|se poate|este|oare)\b"
)
_COMMAND_RE = _rx(
    r"^(?:/|(?:help|ajutor|start|stop|export\w*|raport\w*|report|sterge|delete|undo|anuleaza"
    r"|arata|show|lista|list|rezumat|summary|situatia|setari|settings|meniu|menu)\b)"
)
_HAVE_RE = _rx(
    r"^(?:eu |i |we |noi )?(?:mai )?(?:am|avem|have|i've got|sunt|is|are|it's|e|este)"
    r" (?:doar |numai |inca |vreo |cam |only |about |around |de )?(?=\d)"
)
_SELF_RE = _rx(
    r"^(?:azi |ieri |today |yesterday )?(?:m[- ]?am|ne[- ]?am|am|i|we|i've|sunt|suntem|i'm|im"
    r"|it's|its|e|este|ai|a fost|it was)\b"
)
_THINGS = _ws(
    """benzina motorina combustibil carburant plin fuel petrol diesel gas parcare parking taxi
    uber bolt tren train avion bilet bilete ticket tickets flight zbor cazare hotel booking
    rovinieta vigneta metrou autobuz bus hartie toner cartus birotica papetarie consumabile
    laptop monitor tastatura mouse telefon phone imprimanta printer casti headphones cablu
    incarcator charger hosting gazduire domeniu domain abonament subscription licenta license
    software soft curent electricitate electricity gaz gaze internet chirie rent utilitati
    utilities intretinere apa water contabil contabila contabilitate accountant accounting
    avocat lawyer notar notary curs course carte carti book books training conferinta
    conference impozit taxe tax taxes cas cass comision comisioane fee fees asigurare insurance
    rca casco reclama ads advertising publicitate marketing mancare food pranz lunch cina dinner
    cafea coffee restaurant pizza apa suc cumparaturi groceries supermarket piata farmacie
    pharmacy medicamente doctor dentist haine clothes cadou gift protocol service reparatie
    repair revizie itp anvelope spalatorie curatenie cleaning mobila furniture birou office
    desk scaun chair coworking posta post curier courier colet timbre transport livrare
    delivery ambalaje echipament equipment scule tools materiale materials servicii services
    design logo site website traducere translation tipar print flyere pliante bannere netflix
    spotify adobe microsoft google zoom slack notion figma canva github chatgpt openai
    dropbox aws"""
)

_SPLIT_HARD = re.compile(
    r"\s*(?:[;\n]|,(?!\d)|(?<!\bnr)(?<!\bno)(?<!fact)(?<!\bfct)(?<!\binv)(?<!\bser)(?<!\bstr)"
    r"(?<!r\.l)(?<!s\.a)(?<!\bdl)\.\s+(?=[a-z]))\s*"
)
_SPLIT_SOFT = re.compile(r"\s+(?:\+|si|and|plus|&|apoi|then|iar)\s+(?!tva\b|vat\b)")
_TOTAL_RE = _rx(r"\b(?:in total|totalul|total|suma totala|altogether|in all)\b")
_EACH_RE = _rx(
    r"\b(?:fiecare|each|apiece|a cate|per buc\w*|pe buc\w*|bucata|per piece|per unit|per item)\b"
    r"|/ ?buc\b"
)
_PARTIAL_RE = _rx(
    r"\bdin (?:cei|cele|totalul|factura|suma|total)\b|\bdin (?:\w+ )?(?:de )?\d|\b(?:adica"
    r"|echivalent\w*|inseamna|aprox\w*|circa|about|roughly|equivalent|restul|rest de|out of"
    r"|of the)\b|[=~]"
)

# ---------------------------------------------------------------- amounts
_AMT_RE = re.compile(
    r"(?:(?P<pre>[$€£]|\b(?:ron|lei|eur|euro|usd|mdl|gbp))\s?)?"
    r"(?<![\w.,/:-])(?P<num>\d{1,3}(?:[ .,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"(?![.,]?\d)(?P<k>\s?k\b)?"
    r"(?:\s?(?:de\s)?(?P<suf>(?:" + _CUR_ALT + r")(?![a-z])|[$€£]))?"
)
_SPACED = re.compile(r"\d{1,3}(?: \d{3})+")
_UNIT_RE = re.compile(
    r"\s?(?:%|x\b|kg|g|gr|grame|l|litri|litru|ml|km|buc|bucati|ore|ora|h|min|minute|zile|zi"
    r"|luni|ani|an|persoane|pers|people|days|hours|months|years|weeks|saptamani|pm|am\b(?! )"
    r"|:\d|cm|m\b|mb|gb|tb|nopti|nights|rate|grade|degrees|pagini|pages|ori|times|puncte"
    r"|points|inch|inci|mp|kw|kwh|w\b)(?![a-z])"
)
_NOT_AMOUNT_BEFORE = re.compile(
    r"(?:\bx|\bnr\.?|#|\bstr\.?|\bstrada|\bbloc|\bap\.?|\betaj\w*|\bpilon(?:ul)?|\bpillar"
    r"|\bcamera|\blocul|\broom|\banul|\byear|\bin|\bversiunea|\bv\.?|\biphone|\bwindows"
    r"|\bgalaxy|\boffice)\s?$"
)
_CLOCK_BEFORE = re.compile(r"(?:\bora|\bat|\bla|\bpe la|\bpe|\bon the|\bpana la)\s?$")
_QTY_X = re.compile(r"(?<![\w.,])(\d{1,3})\s*(?:buc\w*\.?\s*)?[x*]\s*(?=[\d$€£])")
_X_QTY = re.compile(r"\s*[x*]\s*(\d{1,3})\b(?![.,]\d)(?!\s*(?:" + _CUR_ALT + r")\b)")
_EACH_QTY = re.compile(r"(?<![\w.,])(\d{1,3})\s+(?!(?:" + _CUR_ALT + r")\b)[a-z]")
_PAY_VERB_BEFORE = re.compile(
    r"(?:platit|achitat|dat|cheltuit|incasat|primit|paid|spent|received|costat)\s+$"
)
_DE_BEFORE = re.compile(r"(?<![a-z])(?:de|cu|of|for)\s+$")
_DM = re.compile(r"(\d{1,2})\.(\d{2})")
_PREP_AFTER = _ws(
    "la at pe pentru for on in de cu din from with total si and prin by to catre tva vat"
)
_MDL_AFTER = re.compile(r"\s?(?:moldovenesti|mold\w*|md\b|mdl)")
_CENT = Decimal("0.01")


def _to_dec(raw: str) -> Decimal | None:
    raw = raw.replace(" ", "")
    seps = [c for c in raw if c in ".,"]
    if seps:
        last = max(raw.rfind("."), raw.rfind(","))
        tail = raw[last + 1:]
        if len(tail) == 3 and len(set(seps)) == 1:
            raw = raw.replace(".", "").replace(",", "")
        else:
            raw = raw[:last].replace(".", "").replace(",", "") + "." + tail
    try:
        v = Decimal(raw).quantize(_CENT)
    except InvalidOperation:
        return None
    return v if 0 < v < Decimal(10000000) else None


@dataclass
class _Amt:
    val: Decimal
    cur: str | None
    start: int
    end: int
    weak: bool
    dm: tuple[int, int] | None = None
    desc: str | None = None


def _find_amounts(work: str, lei: str) -> list[_Amt]:
    """Amounts in ``work``; ``lei`` is the currency the bare word "lei" stands for."""
    out: list[_Amt] = []
    for m in _AMT_RE.finditer(work):
        num = m.group("num")
        tok = m.group("suf") or m.group("pre")
        if " " in num and tok is None and not _SPACED.fullmatch(num):
            continue
        val = _to_dec(num)
        if val is None:
            continue
        if m.group("k"):
            val *= 1000
        after = work[m.end():]
        cur = None
        if tok:
            cur = _CUR_SYM.get(tok) or _CUR_WORDS[tok]
            if cur == "LEI":
                if _MDL_AFTER.match(after):
                    cur = "MDL"
                else:
                    cur = lei
        elif not m.group("k"):
            if _UNIT_RE.match(after) or re.match(r"[a-z]", after):
                continue
            if _NOT_AMOUNT_BEFORE.search(work[:m.start()]):
                continue
            if num.isdigit() and int(num) <= 31 and _CLOCK_BEFORE.search(work[:m.start()]):
                continue  # "ne vedem la 5", "platita pe 5"
        nxt = re.match(r"\s*([a-z]+)?", after).group(1)
        weak = cur is None and nxt is not None and nxt not in _PREP_AFTER
        if weak and (m.group("k") or (val >= 10 and _PAY_VERB_BEFORE.search(work[:m.start()]))):
            weak = False  # "5k laptop", "am platit 200 benzina"
        dm = None
        dmm = _DM.fullmatch(num) if cur is None else None
        if dmm and 1 <= int(dmm[1]) <= 31 and 1 <= int(dmm[2]) <= 12:
            dm = (int(dmm[1]), int(dmm[2]))
        out.append(_Amt(val, cur, m.start(), m.end(), weak, dm))
    return out


# ---------------------------------------------------------------- counterparty
_CAP = r"(?:[A-ZĂÂÎȘȚ][\w&'’.-]*|\d+[A-Z][\w-]*)"
_SUFFIX = r"(?:S\.?R\.?L\.?|S\.?A\.?|P\.?F\.?A\.?|I\.I\.|II|SNC|LTD|Ltd|GmbH|LLC|Inc\.?|SRL-D)"
_CP_PREP = re.compile(
    r"(?<![\w])(?P<prep>(?i:de la firma|de la|la firma|la|către|catre|lui|from|to|at|by"
    r"|clientului|clientul|client|furnizorului|furnizorul|furnizor|firma|customer|supplier"
    r"|vendor))\s+(?P<name>" + _CAP + r"(?:\s+" + _CAP + r"){0,3})"
)
_CP_LEAD = re.compile(
    r"^\s*(?P<name>" + _CAP + r"(?:\s+" + _CAP + r"){0,3})\s+(?=(?i:mi-a|mi a|ne-a|a platit"
    r"|a plătit|a platit|a achitat|a virat|paid|has paid|sent|a trimis|a incasat))"
)
_CP_SUFFIX = re.compile(
    r"((?:[a-z0-9&'-]+ ){0,3}[a-z0-9&'-]+) (s\.r\.l\.?|srl|p\.f\.a\.?|pfa|snc|ltd|gmbh|llc)"
    r"(?![a-z])"
)
_CP_STOP = _ws(
    """la de din catre lui from to at by client clientul clientului furnizor furnizorul firma
    customer supplier vendor am platit achitat cumparat incasat primit paid bought received
    lei ron eur euro usd si and cu pe pentru for factura bon chitanta invoice a mi-a"""
)
_NOT_NAME = _ws(
    """azi ieri astazi today yesterday tva vat cui cif op ron eur usd lei mdl gbp iban pos
    bucuresti cluj cluj-napoca iasi timisoara brasov constanta sibiu oradea craiova ploiesti
    galati arad pitesti chisinau viena londra paris berlin roma madrid budapesta sofia
    bucharest vienna london rome i am the a an my nr no in pe la cash card numerar revolut
    paypal client clientul customer furnizor furnizorul supplier firma invoice factura"""
) | set(_MONTHS) | set(_WD)
_BRANDS = {}
for _disp, _aliases in (
    ("Lidl", "lidl"), ("Kaufland", "kaufland"), ("Carrefour", "carrefour"), ("Auchan", "auchan"),
    ("Mega Image", "mega image|megaimage"), ("Profi", "profi"), ("Penny", "penny"),
    ("Selgros", "selgros"), ("Metro", "metro"), ("OMV", "omv"), ("Petrom", "petrom"),
    ("Rompetrol", "rompetrol"), ("MOL", "mol"), ("Lukoil", "lukoil"), ("Socar", "socar"),
    ("eMAG", "emag"), ("Altex", "altex"), ("Flanco", "flanco"), ("Media Galaxy", "media galaxy"),
    ("Dedeman", "dedeman"), ("Hornbach", "hornbach"), ("Leroy Merlin", "leroy merlin"),
    ("IKEA", "ikea"), ("Jysk", "jysk"), ("Decathlon", "decathlon"), ("PC Garage", "pc garage"),
    ("Cel.ro", "cel.ro"), ("evoMAG", "evomag"), ("Amazon", "amazon"), ("Digi", "digi|rcs-rds"),
    ("Orange", "orange"), ("Vodafone", "vodafone"), ("Telekom", "telekom"), ("Enel", "enel"),
    ("E.ON", "e.on|eon"), ("Engie", "engie"), ("Hidroelectrica", "hidroelectrica"),
    ("Electrica", "electrica"), ("PPC", "ppc"), ("Apa Nova", "apa nova"), ("Uber", "uber"),
    ("Bolt", "bolt"), ("CFR", "cfr"), ("Wizz Air", "wizz air|wizzair|wizz"),
    ("Ryanair", "ryanair"), ("Tarom", "tarom"), ("Booking", "booking.com|booking"),
    ("Airbnb", "airbnb"), ("Glovo", "glovo"), ("Tazz", "tazz"), ("Starbucks", "starbucks"),
    ("McDonald's", "mcdonald's|mcdonalds"), ("KFC", "kfc"), ("Netflix", "netflix"),
    ("Spotify", "spotify"), ("Google", "google"), ("Microsoft", "microsoft"),
    ("Adobe", "adobe"), ("Apple", "apple"), ("GitHub", "github"), ("OpenAI", "openai"),
    ("Zoom", "zoom"), ("Slack", "slack"), ("Notion", "notion"), ("Figma", "figma"),
    ("Canva", "canva"), ("Dropbox", "dropbox"), ("Hetzner", "hetzner"),
    ("DigitalOcean", "digitalocean|digital ocean"), ("GoDaddy", "godaddy"),
    ("Namecheap", "namecheap"), ("Upwork", "upwork"), ("Fiverr", "fiverr"),
    ("Posta Romana", "posta romana"), ("Fan Courier", "fan courier|fancourier"),
    ("Sameday", "sameday"), ("Cargus", "cargus"), ("DPD", "dpd"), ("Catena", "catena"),
    ("Sensiblu", "sensiblu"), ("Regina Maria", "regina maria"), ("MedLife", "medlife"),
    ("Banca Transilvania", "banca transilvania"), ("ING", "ing"), ("BCR", "bcr"),
    ("BRD", "brd"), ("Raiffeisen", "raiffeisen"), ("Revolut", "revolut business"),
    ("ANAF", "anaf"), ("Trezorerie", "trezorerie|trezoreria"),
):
    for _a in _aliases.split("|"):
        _BRANDS[_a] = _disp
_BRAND_NAMES = frozenset(_BRANDS.values())
_BRAND_AMBIGUOUS = _ws("mol metro orange apple bolt profi penny zoom slack notion ing")
_BRAND_RE = re.compile(
    r"(?<![a-z0-9])(?:(?P<prep>de la|la|din|at|from|pe|to) )?(?P<b>"
    + "|".join(re.escape(a) for a in sorted(_BRANDS, key=len, reverse=True))
    + r")(?![a-z0-9])"
)


def _counterparty(buf: _Buf) -> tuple[str | None, bool]:
    disp, work = buf.disp, buf.work
    for rx in (_CP_PREP, _CP_LEAD):
        for m in rx.finditer(disp):
            a, b = m.span("name")
            words = disp[a:b].split()
            while words and normalize(words[-1]).strip(".,'") in _NOT_NAME:
                words.pop()
            if not words or normalize(words[0]).strip(".,'") in _NOT_NAME:
                continue
            name = " ".join(words).rstrip(".,;:")
            b = a + len(" ".join(words))
            b = a + len(disp[a:b].rstrip(".,;:"))
            suf = re.match(r"\s+(" + _SUFFIX + r"|srl|pfa|s\.r\.l\.?)(?![\w])", disp[b:])
            if suf:
                name += " " + suf.group(1).upper().rstrip(".")
                b += suf.end()
            start = m.start() if rx is _CP_PREP else a
            buf.blank(start, b)
            return name, rx is _CP_LEAD
    m = _CP_SUFFIX.search(work)
    if m:
        toks = m.group(1).split()
        keep: list[str] = []
        for tok in reversed(toks):
            if tok in _CP_STOP or tok[0].isdigit():
                break
            keep.insert(0, tok)
        if keep:
            a = m.end(1) - len(" ".join(keep))
            raw = disp[a:m.end(1)]
            name = raw.title() if raw == raw.lower() else raw
            name += " " + m.group(2).replace(".", "").upper()
            prep = re.search(r"(?:de la|la|catre|lui|from|to|at|by|firma|clientul|client)\s+$",
                             work[:a])
            buf.blank(prep.start() if prep else a, m.end())
            return name, False
    for m in _BRAND_RE.finditer(work):
        alias = m.group("b")
        a, b = m.span("b")
        if alias in _BRAND_AMBIGUOUS and not m.group("prep") and not disp[a].isupper():
            continue
        if m.group("prep"):
            buf.blank(m.start(), m.end())
        return _BRANDS[alias], False
    return None, False


# ---------------------------------------------------------------- one piece of a message
@dataclass
class _Piece:
    hard: int
    items: list[_Amt] = field(default_factory=list)
    total: bool = False
    when: date | None = None
    doc_type: str | None = None
    doc_number: str | None = None
    doc_bare: Decimal | None = None
    payment: str | None = None
    party: str | None = None
    tax_id: str | None = None
    vat: Decimal | None = None
    vat_extra: bool = False
    cues: set[str] = field(default_factory=set)
    desc: str = ""
    ambiguous: bool = False
    each: bool = False
    partial: bool = False
    dm_only: _Amt | None = None
    has_things: bool = False
    late: list[tuple[int, int]] = field(default_factory=list)
    work: str = ""  # the piece as typed (normalized), before anything was blanked
    offset: int = 0  # where the piece starts in the whole message
    no_doc: bool = False  # "fără factură": a missing document was named


_DESC_DROP = _ws(
    """am i i've ive we a ai the un o niste some my meu mea mele mei our si and tocmai just
    suma amount in valoare valoarea banii bani money mi ne s au fost was were is it este e
    that this asta acest aceasta ca for pentru me got have had mie imi vreo cam about
    around aproximativ circa of"""
)
_DESC_EDGE = _ws(
    """pe la pentru de din cu in for on at of to from prin catre by with si and plus the a an
    un o ca care - : . , ; ( ) / + & ! pt lui"""
)
_DESC_TOK = re.compile(r"[^\s,;:()!]+")


def _clean_desc(disp: str) -> str:
    toks = _DESC_TOK.findall(disp)
    norm = [normalize(t).strip(".") for t in toks]
    keep = [
        (t, n) for t, n in zip(toks, norm, strict=True)
        if n and n not in ("am", "i", "i've", "we") and not re.fullmatch(r"[a-z]{1,2}-", n)
    ]
    while keep and keep[0][1] in _DESC_EDGE | _DESC_DROP:
        keep.pop(0)
    while keep and keep[-1][1] in _DESC_EDGE | _DESC_DROP:
        keep.pop()
    return " ".join(t for t, _ in keep).strip(" .-")


def _doc_type(word: str) -> str:
    for prefix, kind in _DOC_TYPES:
        if word.startswith(prefix):
            return kind
    return "other"


def _extract_doc(buf: _Buf, piece: _Piece) -> None:
    for m in list(_DOC_RE.finditer(buf.work)):
        kind = _doc_type(m.group("w"))
        num = m.group("num")
        marked = bool(m.group("nr") or m.group("sm"))
        use_num = False
        if num and m.group("sp") and not marked:
            a, b = m.span("sp")
            if not buf.disp[a:b].strip().isupper():
                num = None  # "factura de 300": not a series prefix
        if num:
            after = buf.work[m.end():]
            bare = num.isdigit() and not marked
            if not marked and _LOOKS_DATE.fullmatch(num):
                pass
            elif bare and _DOC_NUM_IS_AMOUNT.match(after):
                pass  # "factura 250 lei": the number is the amount
            else:
                use_num = True
                if bare and len(num) >= 3 and not after.strip() and kind != "chitanta":
                    piece.doc_bare = _to_dec(num)  # "factura 250": could be the amount
        if piece.doc_type is None:
            piece.doc_type = kind
        if use_num and piece.doc_number is None:
            piece.doc_type = kind
            a, b = m.span("num")
            number = buf.disp[a:b].upper()
            if m.group("series"):
                sa, sb = m.span("series")
                number = buf.disp[sa:sb].upper() + " " + number
            piece.doc_number = number
            buf.blank(m.start(), m.end())
        else:
            end = m.start("ref") if m.group("ref") is not None else m.end()
            piece.late.append((m.start(), end))
    if piece.doc_number is None:
        m = _DOC_NR_LATER.search(buf.work)
        if m:
            a, b = m.span("num")
            number = buf.disp[a:b].upper()
            if m.group("series"):
                sa, sb = m.span("series")
                number = buf.disp[sa:sb].upper() + " " + number
            piece.doc_number = number
            buf.blank(*m.span("mark"))


def _analyse(work: str, disp: str, hard: int, today: date, lei: str) -> _Piece:
    buf = _Buf(work, disp)
    piece = _Piece(hard=hard)
    for name, rx in _CUE_RX.items():
        if rx.search(work):
            piece.cues.add(name)
    if "bill" in piece.cues:
        piece.cues.discard("received")
    piece.work = work
    if _PENSION_PAID.search(work):
        # A contribution to a pension fund is money paid, whatever the word "pensie" says.
        if all(_PENSION_WORD.fullmatch(m.group(0)) for m in _CUE_RX["pure"].finditer(work)):
            piece.cues.discard("pure")
        piece.cues.add("expense")
    if "internal" in piece.cues and _FEE_WORD.search(work):
        piece.cues.discard("internal")  # the fee for a withdrawal is an ordinary expense
    if _INTEREST.search(work):
        piece.cues.add("interest")
    if _OWN_MONEY_IN.search(work):
        piece.cues.add("own_in")
    if _NO_DOC.search(buf.work):
        piece.no_doc = True
        buf.scan(_NO_DOC, lambda m: True)

    m = _TAX_ID.search(buf.work)
    if m:
        piece.tax_id = ("RO" if m.group(1) else "") + m.group(2)
        buf.blank(m.start(), m.end())
    buf.scan(_PERCENT, lambda m: True)
    if _VAT_EXTRA.search(buf.work):
        piece.vat_extra = True
    for rx in (_VAT_BEFORE, _VAT_AFTER):
        m = rx.search(buf.work)
        if m and piece.vat is None:
            piece.vat = _to_dec(m.group(1))
            buf.blank(m.start(), m.end())
    buf.scan(_VAT_EXTRA, lambda m: True)
    buf.scan(re.compile(r"(?:\+|\bplus)\s*$"), lambda m: True)
    buf.scan(_VAT_LEFT, lambda m: True)

    _extract_doc(buf, piece)
    # "pus în funcțiune 01.03.2026": the day a fixed asset was put into use is not the day
    # of the payment; the classifier reads it from the raw text.
    m = _IN_USE_DATE.search(buf.work)
    if m:
        buf.blank(*m.span("day"))
    piece.when = _extract_date(buf, today)

    m = _OP_NUM.search(buf.work)
    if m:
        piece.payment = "bank"
        if piece.doc_number is None:
            piece.doc_number = "OP " + m.group(1)
            piece.doc_type = piece.doc_type or "other"
        buf.blank(m.start(), m.end())
    m = _PAY_CASH.search(buf.work)
    if m:
        piece.payment = "cash"
        buf.blank(m.start(), m.end())
    elif piece.payment is None:
        m = _PAY_BANK.search(_NOT_CARD.sub(lambda x: "_" * len(x.group(0)), buf.work))
        if m:
            piece.payment = "bank"
            keep = _PAY_KEEP.fullmatch(m.group(0)) and (
                _PAY_KEEP_BEFORE.search(buf.work[:m.start()])
                or _PAY_KEEP_AFTER.match(buf.work[m.end():])
            )
            if not keep:
                buf.blank(m.start(), m.end())
        elif _PAY_TRANSFER_VERB.search(buf.work):
            piece.payment = "bank"  # the verb stays in the text: it is also the cue

    piece.party, lead = _counterparty(buf)
    if lead and "expense" in piece.cues:
        piece.cues.discard("expense")
        piece.cues.add("income")
    verbs = _Buf(buf.work, buf.work)
    for name in ("bill", "income", "received", "issued", "expense"):
        verbs.scan(_CUE_RX[name], lambda m: True)

    qty_pos, qty = None, 1
    m = _QTY_X.search(buf.work)
    if m and int(m.group(1)) >= 1:
        qty_pos, qty = m.start(), int(m.group(1))
        buf.blank(m.start(), m.end())
    piece.total = bool(_TOTAL_RE.search(buf.work))
    piece.each = bool(_EACH_RE.search(buf.work))
    ams = _find_amounts(buf.work, lei)
    for a, b in piece.late:
        buf.blank(a, b)
    if qty_pos is not None:
        for a in ams:
            if a.start >= qty_pos:
                a.val = (a.val * qty).quantize(_CENT)
                break
    for a in ams:
        m = _X_QTY.match(buf.work, a.end)
        if m and a.cur and int(m.group(1)) >= 1:
            a.val = (a.val * int(m.group(1))).quantize(_CENT)
            buf.blank(m.start(), m.end())

    # "benzina 200 lei 10.06": with another amount present, 10.06 is a date.
    others = [a for a in ams if a.dm is None]
    for a in ams:
        if a.dm and others:
            if piece.when is None:
                piece.when = _past_md(today, a.dm[1], a.dm[0])
            buf.blank(a.start, a.end)
    if others:
        ams = others
    elif len(ams) == 1 and ams[0].dm:
        piece.dm_only = ams[0]

    with_cur = [a for a in ams if a.cur]
    if not ams:
        chosen: list[_Amt] = []
    elif piece.total:
        chosen = [ams[-1]]
    elif len(with_cur) >= 2:
        chosen = with_cur
        if _PARTIAL_RE.search(buf.work[with_cur[0].end:with_cur[-1].end]):
            piece.partial = True
            chosen = with_cur[:1]
    elif with_cur:
        chosen = with_cur
    else:
        strong = [a for a in ams if not a.weak]
        if len(strong) == 1:
            chosen = strong
        elif not strong:
            chosen = ams[:1]
            piece.ambiguous = len(ams) > 1
        else:
            chosen = strong[-1:]
            piece.ambiguous = True

    share = _MY_SHARE.search(work)
    if share and len(ams) >= 2:
        # A total and the user's own share: only the share was paid by the user.
        later = [a for a in ams if a.start >= share.end()]
        pick = later[0] if later else [a for a in ams if a.start < share.start()][-1]
        chosen, piece.partial, piece.ambiguous = [pick], False, False
    elif len(ams) >= 2 and with_cur and _INTEREST.search(work) and _LOAN_CTX.search(work):
        # "rată 1200 lei din care dobândă 300 lei": both amounts are kept and split later.
        both = [a for a in ams if a.cur or not a.weak][:2]
        if len(both) == 2:
            chosen, piece.partial, piece.ambiguous = both, False, False

    if piece.each and len(chosen) == 1:
        q = _EACH_QTY.search(buf.work[:chosen[0].start])
        if q and int(q.group(1)) >= 1:
            chosen[0].val = (chosen[0].val * int(q.group(1))).quantize(_CENT)
    if len(chosen) > 1:
        lead = buf.disp[:chosen[0].start].strip(" :-")
        for k, a in enumerate(chosen):
            if lead:
                a.desc = buf.disp[(chosen[k - 1].end if k else 0):a.start]
            else:
                nxt = chosen[k + 1].start if k + 1 < len(chosen) else len(buf.disp)
                a.desc = buf.disp[a.end:nxt]
    for i, ch in enumerate(verbs.work):
        if ch == " " and buf.work[i] != " ":
            buf.blank(i, i + 1)  # pay verbs leave the description, but only now
    for a in ams:
        if a in chosen or a.cur:
            lead_in = _DE_BEFORE.search(buf.work[:a.start])
            buf.blank(lead_in.start() if lead_in else a.start, a.end)
    buf.scan(_TOTAL_RE, lambda m: True)
    for a in chosen:
        if a.desc is not None:
            a.desc = _clean_desc(a.desc)
    piece.items = chosen
    piece.desc = _clean_desc(buf.disp)
    piece.has_things = any(
        w in _THINGS or w.rstrip("aeiu") in _THINGS or w[:-2] in _THINGS
        for w in re.findall(r"[a-z]{3,}", work)
    )
    return piece


def is_own_account_move(text: str) -> bool:
    """A withdrawal, deposit, exchange or transfer between the user's own accounts: money
    whose source and destination are both the user's own (the rule is in ``own_moves``)."""
    whole = normalize(text or "")
    return any(
        (bool(_CUE_RX["internal"].search(line)) and not _FEE_WORD.search(line))
        or is_own_move(line)
        for line in whole.splitlines()
        if line.strip()
    )


def _never_file_an_own_move(text: str, result: ReadResult) -> ReadResult:
    """A movement between the user's own accounts is not an expense and not income: it is
    never returned as entries to file, only with the question already asked for an ATM
    withdrawal. Applies to every user, whatever the country."""
    if not result.entries or not is_own_account_move(text):
        return result
    if result.question_ro == _Q["direction_own"][0]:
        return result  # the owner's own money put into the business: its own question
    return _unsure("internal", result.entries)


# ---------------------------------------------------------------- questions
_Q = {
    "nonbiz": (
        (
            "Pare un venit care nu ține de activitatea ta (salariu, cadou, restituire, "
            "împrumut). Îl trec totuși ca încasare din activitate?"
        ),
        (
            "This looks like money that is not business income (salary, gift, refund, loan). "
            "Should I still file it as business income?"
        ),
    ),
    "internal": (
        (
            "Pare o mișcare între conturile tale (retragere, depunere, schimb valutar), nu o "
            "cheltuială sau o încasare. O trec totuși în registru?"
        ),
        (
            "This looks like money moved between your own accounts (withdrawal, deposit, "
            "exchange), not an expense or income. Should I still record it?"
        ),
    ),
    "received": (
        "De la cine ai primit banii și pentru ce? Îi trec ca încasare din activitate?",
        "Who paid you and what for? Should I file it as business income?",
    ),
    "issued": (
        "Factura a fost deja încasată? În registru trec doar sumele încasate efectiv.",
        "Has the invoice been paid yet? I only record money actually received.",
    ),
    "bill": (
        "Ai plătit deja factura? În registru trec doar plățile făcute.",
        "Have you already paid this bill? I only record payments actually made.",
    ),
    "vat_extra": (
        "Care este suma totală plătită, cu TVA inclus?",
        "What is the total amount paid, VAT included?",
    ),
    "vat_big": (
        "TVA-ul pare mai mare decât suma. Care este totalul și cât este TVA?",
        "The VAT looks larger than the amount. What is the total and how much is VAT?",
    ),
    "ambiguous": (
        "Nu sunt sigur care este suma. Cât ai plătit sau încasat în total?",
        "I am not sure which number is the amount. How much was paid or received in total?",
    ),
    "each": (
        "Prețul este pe bucată? Care este suma totală?",
        "Is that the price per item? What is the total amount?",
    ),
    "partial": (
        "Văd mai multe sume. Care dintre ele a fost plătită sau încasată efectiv?",
        "I see several amounts. Which one was actually paid or received?",
    ),
    "what": (
        "Ce reprezintă suma: o cheltuială sau o încasare, și pentru ce?",
        "What is this amount: an expense or an income, and what for?",
    ),
    "doc_or_amount": (
        "Numărul este suma sau numărul documentului? Care este suma?",
        "Is that number the amount or the document number? What is the amount?",
    ),
    "date_or_amount": (
        "Numărul este o sumă sau o dată? Scrie suma cu „lei”, te rog.",
        "Is that number an amount or a date? Please write the amount with the currency.",
    ),
    "no_amount": (
        "Care este suma?",
        "What is the amount?",
    ),
    "confirm": (
        "Vrei să înregistrez această sumă?",
        "Do you want me to record this amount?",
    ),
    "total_mismatch": (
        "Totalul nu se potrivește cu suma pozițiilor. Care sunt sumele corecte?",
        "The total does not match the sum of the items. What are the right amounts?",
    ),
    "direction": (
        "Nu sunt sigur dacă banii au intrat sau au ieșit. Ce este suma aceasta?",
        "I am not sure whether this money came in or went out. What is this amount?",
    ),
    "direction_interest": (
        (
            "Dobândă: primită sau plătită? Dobânda primită de la bancă pentru contul "
            "activității intră în venitul brut (Norme metodologice, Titlul IV, pct. 7 alin. "
            "(1)); cea de la un cont personal nu ține de activitate; dobânda plătită la un "
            "credit bancar pentru activitate este cheltuială. Ce este suma aceasta?"
        ),
        (
            "Interest: received or paid? Interest received from the bank on the business "
            "account is gross income (Norms, Title IV, pct. 7 (1)); interest on a personal "
            "account is not part of the business; interest paid on a bank loan taken for the "
            "business is an expense. What is this amount?"
        ),
    ),
    "direction_loan": (
        (
            "Împrumut sau credit: banii primiți ca împrumut nu sunt venit, iar suma "
            "împrumutată dată înapoi nu este cheltuială (Cod fiscal art. 68 alin. (3) lit. b), "
            "alin. (7) lit. g)). Ce este suma aceasta?"
        ),
        (
            "A loan: money received as a loan is not income and the principal paid back is "
            "not an expense (Fiscal Code art. 68 (3) b), (7) g)). What is this amount?"
        ),
    ),
    "direction_own": (
        (
            "Par bani proprii puși în activitate (aport): nu sunt nici venit, nici cheltuială "
            "(Cod fiscal art. 68 alin. (3) lit. a)). Ce este suma aceasta?"
        ),
        (
            "This looks like your own money put into the business: neither income nor an "
            "expense (Fiscal Code art. 68 (3) a)). What is this amount?"
        ),
    ),
}
_NOT = ReadResult(status="not_an_entry")


def _unsure(key: str, entries: tuple[Entry, ...] = ()) -> ReadResult:
    ro, en = _Q[key]
    ask = "direction" if key in _DIRECTION_WHY else None
    return ReadResult(status="unsure", entries=entries, question_ro=ro, question_en=en, ask=ask)


def _decide(cues: set[str]) -> tuple[str, str | None]:
    inc, rec, exp = "income" in cues, "received" in cues, "expense" in cues
    guess = "income" if inc or rec else "expense"
    if "own_in" in cues:
        return "income", "direction_own"
    if "interest" in cues:
        if "loan_ctx" in cues and not (inc or rec):
            return "expense", None  # interest paid on a loan
        return guess, "direction_interest"
    if "internal" in cues:
        return guess, "internal"
    if "loan" in cues:
        if "repay" in cues and not (inc or rec):
            return "expense", None  # an instalment paid: the rules say how it is filed
        return guess, "direction_loan"
    if "pure" in cues and (inc or rec or not exp):
        return "income", "nonbiz"
    if "soft" in cues and (inc or rec):
        return "income", "nonbiz"
    if inc:
        return "income", None
    if "bill" in cues and not exp:
        return "expense", "bill"
    if rec:
        return "income", (None if "biz" in cues else "received")
    if "issued" in cues:
        return "income", "issued"
    return "expense", None


@dataclass
class _Cluster:
    head: _Piece
    item: _Amt
    extra: list[_Piece] = field(default_factory=list)

    def first(self, name: str):
        for p in [self.head, *self.extra]:
            value = getattr(p, name)
            if value:
                return value
        return None

    def cues(self) -> set[str]:
        out = set(self.head.cues)
        for p in self.extra:
            out |= p.cues
        return out


def read_message(
    text: str, today: date, default_currency: str = "RON", lei_means: str | None = None
) -> ReadResult:
    """Turn one chat message into entries, or say why not.

    ``default_currency`` is used when the message names no currency. ``lei_means`` says
    which currency the bare word "lei"/"leu" stands for with this user: "RON" for Romania,
    "MDL" for Moldova. Left out, it follows ``default_currency`` when that is RON or MDL
    and is RON otherwise. Explicit words ("ron", "mdl", "lei moldovenești") always win.
    """
    lei = _resolve_lei(default_currency, lei_means)
    if lei == "MDL":
        # Moldovan usage (bani written "b", Payoneer/MAIB transfers, "lei românești", a few
        # Russian-influenced words) is a thin layer over this reader; Romania never uses it.
        from app.pfa.md import words

        result = words.read(text, today, default_currency, _read_message)
    else:
        result = _read_message(text, today, default_currency, lei)
    return _never_file_an_own_move(text, result)


def _resolve_lei(default_currency: str, lei_means: str | None) -> str:
    wanted = (lei_means or "").strip().upper()
    if wanted in ("RON", "MDL"):
        return wanted
    return default_currency if default_currency in ("RON", "MDL") else "RON"


def _read_message(text: str, today: date, default_currency: str, lei: str) -> ReadResult:
    raw = (text or "").strip()
    if not raw:
        return _NOT
    whole = normalize(raw)
    if _COMMAND_RE.match(whole) and not _PAST_RE.search(whole):
        return _NOT
    question = bool(_QUESTION_RE.search(whole))
    past = bool(_PAST_RE.search(whole))
    if _NEG_RE.search(whole):
        return _NOT
    plan_words = [m.group(0) for m in _PLAN_RE.finditer(whole)]
    if _OWN_MONEY_IN.search(whole):
        # "din economiile mele în contul PFA": the savings are the source, not a plan.
        plan_words = [w for w in plan_words if not re.fullmatch(r"economi\w+|savings?", w)]
    plan = bool(plan_words) and not past

    buf = _Buf(whole, raw)
    had_phone = bool(_PHONE.search(buf.work))
    buf.scan(_PHONE, lambda m: True)
    for m in _PILLAR_NO.finditer(buf.work):
        # "pilon 3" names the pension pillar: the digit is never an amount or part of one.
        buf.work = buf.work[:m.start(1)] + "_" + buf.work[m.end(1):]
    _number_words(buf)

    # Split into pieces: hard separators always, "si/and" only between two amounts.
    pieces: list[_Piece] = []
    pos = 0
    bounds: list[tuple[int, int, int]] = []
    for hard, m in enumerate([*_SPLIT_HARD.finditer(buf.work), None]):
        end = m.start() if m else len(buf.work)
        sub = pos
        chunks: list[tuple[int, int]] = []
        for s in _SPLIT_SOFT.finditer(buf.work, pos, end):
            chunks.append((sub, s.start()))
            sub = s.end()
        chunks.append((sub, end))
        merged: list[tuple[int, int]] = []
        for a, b in chunks:
            has_digit = any(c.isdigit() for c in buf.work[a:b])
            if merged and not (has_digit and merged[-1][2]):
                merged[-1] = (merged[-1][0], b, merged[-1][2] or has_digit)
            else:
                merged.append((a, b, has_digit))
        bounds.extend((a, b, hard) for a, b, _ in merged)
        pos = m.end() if m else end
    for a, b, h in bounds:
        if buf.work[a:b].strip():
            pieces.append(_analyse(buf.work[a:b], buf.disp[a:b], h, today, lei))
            pieces[-1].offset = a

    if not pieces:
        return _NOT

    # A lone "10.06" beside real amounts is a date, not an entry.
    real = [p for p in pieces if p.items and not p.dm_only]
    if real:
        for p in pieces:
            if p.dm_only and not p.desc:
                p.when = p.when or _past_md(today, p.dm_only.dm[1], p.dm_only.dm[0])
                p.items = []
                p.dm_only = None
    # Drop weak numbers ("2 tonere") when the message has a proper amount elsewhere.
    def is_weak(p: _Piece) -> bool:
        return len(p.items) == 1 and p.items[0].weak and p.items[0].cur is None

    if any(p.items and not is_weak(p) for p in pieces):
        for p in pieces:
            if is_weak(p):
                p.items = []

    # A bare year ("impozit pe cladiri 2026, 340 lei") is the year paid for, not a second
    # amount, when another piece of the message has an amount with its currency.
    def is_year(p: _Piece) -> bool:
        if len(p.items) != 1 or p.items[0].cur is not None:
            return False
        return any(p.items[0].val == Decimal(today.year + d) for d in (-1, 0, 1))

    if any(a.cur for p in pieces for a in p.items):
        for p in pieces:
            if is_year(p):
                p.items = []

    # A total and "my share" in different pieces: one expense, of the share.
    share = _MY_SHARE.search(buf.work)
    priced = [(p.offset + a.start, p, a) for p in pieces for a in p.items]
    if share and len(priced) >= 2:
        later = [x for x in priced if x[0] >= share.end()]
        _, keep_piece, keep_item = min(later) if later else max(priced)
        for p in pieces:
            p.items = [keep_item] if p is keep_piece else []
            p.total = False

    # Totals: "hartie 50, toner 200, total 250" -> two entries, the total is a check.
    totals = [p for p in pieces if p.items and p.total]
    normal = [p for p in pieces if p.items and not p.total]
    mismatch = False
    if totals and len(normal) >= 2:
        if sum(a.val for p in normal for a in p.items) != totals[-1].items[0].val:
            mismatch = True
        for p in totals:
            p.items = []
    elif totals and normal:
        for p in normal:
            p.items = []

    clusters: list[_Cluster] = []
    owner: dict[int, list[_Cluster]] = {}
    for idx, p in enumerate(pieces):
        for a in p.items:
            c = _Cluster(head=p, item=a)
            clusters.append(c)
            owner.setdefault(idx, []).append(c)
    all_cues: set[str] = set()
    for p in pieces:
        all_cues |= p.cues

    if not clusters:
        if question or plan:
            return _NOT
        bare = next((p for p in pieces if p.doc_bare), None)
        if bare is not None:
            kind, _ = _decide(all_cues)
            guess = Entry(
                kind=kind, amount=bare.doc_bare, currency=default_currency, date=bare.when,
                description=bare.desc, doc_type=bare.doc_type, confidence=Decimal("0.300"),
                raw=raw,
            )
            return _unsure("doc_or_amount", (guess,))
        if had_phone:
            return _NOT  # a phone number is not an amount: nothing to ask about
        if all_cues & {"income", "received", "expense", "bill"} and not _no_money_word(whole):
            return _unsure("no_amount")
        return _NOT
    if plan:
        return _NOT

    # Attach pieces without an amount to the nearest entry.
    item_idx = sorted(owner)
    for idx, p in enumerate(pieces):
        if idx in owner:
            continue
        same = [i for i in item_idx if pieces[i].hard == p.hard]
        after = [i for i in same if i > idx]
        before = [i for i in item_idx if i < idx]
        if after:
            target = owner[after[0]][0]
        elif same:
            target = owner[same[-1]][-1]
        elif before:
            target = owner[before[-1]][-1]
        else:
            target = owner[item_idx[0]][0]
        target.extra.append(p)

    any_cur = next((c.item.cur for c in clusters if c.item.cur), None)
    single = len(clusters) == 1
    entries: list[Entry] = []
    problem: str | None = "total_mismatch" if mismatch else None
    prev_kind: tuple[str, str | None] | None = None
    prev_date: date | None = None
    first_date = next((c.first("when") for c in clusters if c.first("when")), None)
    payments = {p.payment for p in pieces if p.payment}
    context: set[str] = set()
    if _LOAN_CTX.search(buf.work):
        context.add("loan_ctx")
    if _LOAN_REPAY.search(buf.work):
        context.add("repay")
    split = _split_loan_instalment(clusters, buf.work, context, all_cues)
    known_word = _known_expense_word(whole)
    from_someone = _from_someone(buf.work, buf.disp)

    for c in clusters:
        cues = c.cues() | context
        if cues & {
            "income", "received", "issued", "expense", "bill", "pure", "loan", "internal",
            "interest", "own_in",
        }:
            kind, why = _decide(cues)
            prev_kind = (kind, why)
        elif prev_kind:
            kind, why = prev_kind
        else:
            kind, why = _decide(cues)
        head = c.head
        item = c.item
        when = c.first("when") or prev_date or first_date
        prev_date = when
        payment = c.first("payment") or (next(iter(payments)) if len(payments) == 1 else None)
        party = c.first("party")
        doc_type = c.first("doc_type")
        doc_number = c.first("doc_number")
        vat = c.first("vat")
        has_cur = item.cur is not None

        if item.desc is not None:
            desc = item.desc
        else:
            parts = [p.desc for p in sorted([head, *c.extra], key=pieces.index) if p.desc]
            desc = ", ".join(dict.fromkeys(parts))
        n_words = len(re.findall(r"[^\W\d_]{2,}", desc))

        if why is None:
            if any(p.vat_extra for p in [head, *c.extra]):
                why = "vat_extra"
                if vat is not None:  # "1000 lei + TVA 210": best guess is the sum
                    item.val += vat
            elif vat is not None and vat >= item.val:
                why, vat = "vat_big", None
            elif head.partial:
                why = "partial"
            elif head.ambiguous:
                why = "ambiguous"
            elif head.each:
                why = "each"
            elif head.dm_only:
                why = "date_or_amount"
            elif item.weak and not has_cur and (
                cues & {"income", "received", "issued", "expense"} or head.has_things
            ):
                why = "ambiguous"  # "am platit 3 facturi": 3 is a count, not an amount
        if why is None and single and not has_cur:
            evidence = bool(
                cues & {"income", "received", "issued", "expense"} or doc_type or payment or party
            )
            if not evidence:
                if _HAVE_RE.search(whole):
                    return _NOT
                if n_words == 0:
                    why = "what"
                elif _SELF_RE.search(whole) or (
                    (item.weak or n_words > 4) and not head.has_things
                ):
                    return _NOT
        elif why is None and single and has_cur:
            if _HAVE_RE.search(whole) and not cues & {"income", "received", "expense"}:
                return _NOT
            if n_words == 0 and not (cues or doc_type or party):
                why = "what"

        if split:
            kind, why = "expense", None
        elif why is None and kind == "expense":
            why = _direction_problem(c, cues, buf.work, from_someone, known_word)

        if not desc:
            if kind == "income":
                bits = ["Încasare"]
                if doc_type and doc_number:
                    bits.append(f"{_DOC_LABEL.get(doc_type, '')} {doc_number}".strip())
                if party:
                    bits.append(party)
                desc = " ".join(bits)
            elif party:
                desc = party
            elif doc_type in _DOC_LABEL:
                desc = f"{_DOC_LABEL[doc_type].capitalize()} {doc_number or ''}".strip()
        if why and problem is None:
            problem = why
        if why:
            confidence = Decimal("0.400")
        elif has_cur and (cues or doc_type or party):
            confidence = Decimal("0.900")
        elif has_cur or cues:
            confidence = Decimal("0.800")
        else:
            confidence = Decimal("0.600")
        entries.append(
            Entry(
                kind=kind,
                amount=item.val,
                currency=item.cur or any_cur or default_currency,
                date=when,
                description=desc,
                counterparty=party,
                counterparty_tax_id=c.first("tax_id"),
                payment=payment,
                doc_type=doc_type,
                doc_number=doc_number,
                vat_amount=vat,
                confidence=confidence,
                raw=raw,
            )
        )

    if question:
        return _unsure("confirm", tuple(entries)) if past else _NOT
    if problem:
        return _unsure(problem, tuple(entries))
    return ReadResult(status="entries", entries=tuple(entries))


_INCOME_NOUN = _rx(
    r"\b(?:avans\w*|advance|acont\w*|arvuna|onorari\w*|transa|milestone|retainer|royalt\w*"
    r"|drepturi de autor|tips?|bacsis|proiect\w*|project|prestar\w*|prestat\w*|lucrare\w*"
    r"|colaborare|freelance\w*|gig)\b"
)


# "am trimis 1200 lei către Acme SRL", "transferred 300 EUR to the supplier": the user sent
# money to someone else.
_SENT_OUT = _rx(
    r"\b(?:am trimis|am virat|am transferat|am expediat|i sent|sent|i transferred|transferred"
    r"|i wired|wired)\b.*\b(?:catre|lui|doamnei|domnului|to|pe cardul lui)\b"
)
_CLAUSE = _rx(
    r"\b(?:am|ai|a|au|ati|m[- ]?am|s[- ]?a|s[- ]?au|mi[- ]?a|mi[- ]?au|ne[- ]?a|ne[- ]?au|i[- ]?am"
    r"|l[- ]?am|le[- ]?am|ti[- ]?am|v[- ]?am|mi[- ]?am|ne[- ]?am) (?:mai |si |tot |deja |iar )?"
    r"[a-z]{2,}(?:at|ut|it|as|us|is|pt|rt|nt|s)\b"
    r"|\b(?:i|we|he|she|they|client|customer|someone|somebody)(?:'ve| have| has| had|'d)?"
    r" (?!am\b)[a-z]{3,}"
    r"|\b[a-z]{3,}ed (?:me|him|her|them|us|my|the|an?|\d)"
)


def _direction_problem(
    cluster: _Cluster, cues: set[str], work: str, from_someone: bool, known_word: bool
) -> str | None:
    """Why an amount read as a payment may not be one; None when the paying context is clear."""
    loan_paid = "loan_ctx" in cues and ("interest" in cues or "repay" in cues)
    if "expense" in cues or "bill" in cues or loan_paid or _SENT_OUT.search(work):
        # "am luat 500 lei de la client": a verb of taking money, from someone else.
        return "direction" if from_someone and _TAKE_MONEY.search(work) else None
    if from_someone or _toward_user(work) or _INCOME_NOUN.search(work):
        return "direction"
    parts = [cluster.head, *cluster.extra]
    paying = known_word or any(
        p.has_things or p.no_doc or p.doc_type == "bon" or p.party in _BRAND_NAMES for p in parts
    )
    # A bare "thing + amount" ("pâine 6", "tuns 60 lei") is the everyday way to note a
    # purchase and stays a payment; a sentence built on a verb the reader does not know
    # ("mi-au decontat ...", "they zelled ...") is not guessed.
    return None if paying or not _CLAUSE.search(work) else "direction"


def _split_loan_instalment(
    clusters: list[_Cluster], work: str, context: set[str], all_cues: set[str]
) -> bool:
    """ "rată credit 1200 lei din care dobândă 300 lei": two payments, the principal (not an
    expense, Cod fiscal art. 68 alin. (7) lit. g)) and the interest (an expense, Norme pct. 7
    alin. (5) lit. e)). Returns True when the two amounts were recognised and split."""
    if len(clusters) != 2 or "loan_ctx" not in context or not _INTEREST.search(work):
        return False
    if all_cues & {"income", "received"}:
        return False

    def is_interest(c: _Cluster) -> bool:
        items = sorted(c.head.items, key=lambda a: a.start)
        before_items = [a for a in items if a.end <= c.item.start]
        after_items = [a for a in items if a.start >= c.item.end]
        start = before_items[-1].end if before_items else 0
        end = after_items[0].start if after_items else len(c.head.work)
        if _INTEREST.search(c.head.work[start:c.item.start]):
            return True
        return bool(
            re.match(
                r"\W*(?:de |in |as |ca |e |este |is |of |reprezinta )?(?:dobanda|dobanzi|interest)",
                c.head.work[c.item.end:end],
            )
        )

    marks = [is_interest(c) for c in clusters]
    if marks.count(True) != 1:
        return False
    interest, other = clusters[marks.index(True)], clusters[marks.index(False)]
    principal = other.item.val if _PRINCIPAL.search(work) else other.item.val - interest.item.val
    if principal <= 0:
        return False
    other.item.val = principal
    other.item.desc = "Rată credit, principal (fără dobândă)"
    interest.item.desc = "Dobândă credit (din rată)"
    return True


def _no_money_word(whole: str) -> bool:
    """True for chatter such as "am primit vestea" with no money word at all."""
    return not re.search(
        r"\b(?:lei|ron|bani|euro|eur|factur\w*|bon\w*|chitant\w*|plat\w*|incas\w*|cumpar\w*"
        r"|paid|bought|spent|invoice|receipt|money|payment|chiri\w*|achit\w*|cheltui\w*)\b",
        whole,
    )
