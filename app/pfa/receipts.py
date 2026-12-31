"""Receipt reader: the (noisy) OCR text of a Romanian bon fiscal or factură -> one ``Entry``.

It looks for the seller, the seller's CIF/CUI, the date, the TOTAL (not the subtotal, not
the change, not a VAT line, not the cash handed over), the VAT total across rate lines
(any percentage: the rates changed in August 2025), the payment method, the document
number, and whether the buyer's fiscal code is printed. When the total or the date cannot
be read with confidence the result is ``unsure`` with a question; nothing is guessed silently.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from app.pfa.reader import normalize
from app.pfa.types import Entry, ReadResult

_CENT = Decimal("0.01")
_MAX_AGE_DAYS = 6 * 366

_SPACED_WORD = re.compile(r"\b(?:[a-z0-9] ){3,}[a-z0-9]\b")
_PERCENT = re.compile(r"\d{1,2}(?:\s?[.,]\s?\d{1,2})?\s?%")
_MONEY = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[ .,]\d{3})+|\d+)\s?[.,]\s?(\d{2})(?![\d])(?![.,/-]\d)(?!\s?%)"
)
_NOISY_MONEY = re.compile(
    r"(?<![\w.,])([\doilsb]{1,3}(?:[ .,][\doilsb]{3})+|[\doilsb]{1,7})\s?[.,]\s?([\doilsb]{2})"
    r"(?![\w])(?![.,/-]\d)"
)
_OCR_DIGITS = str.maketrans("oilsb", "01158")
_ONLY_AMOUNT = re.compile(r"\W*\d[\d ., ]*\W*(?:lei|ron)?\W*")

_TOTAL_BEST = re.compile(
    r"total de plata|total plata|total general|total factura|total cu tva|suma de plata"
    r"|total incl|grand total|amount due|total due|valoare totala|total document"
    r"|total de achitat|de achitat"
)
_TOTAL_PLAIN = re.compile(r"(?<![a-z])tota[l1i]?(?![a-z])")
_TOTAL_NOT = re.compile(
    r"sub\s?-?\s?tota|tva|vat|discount|reducere|puncte|articol|nr\.? ?art|buc|baza|taxa|taxe"
    r"|rest|economi|fara|net\b|litri|cantitate|pozitii|produse"
)
_PAY_LINE = re.compile(
    r"^\W*(?:plata |platit |achitat )?(?:cu |prin )?(card|numerar|cash|visa|mastercard|maestro"
    r"|contactless|pos|tichete\w*|voucher\w*|bonuri valorice|transfer|op)\b"
)
_REST_LINE = re.compile(r"^\W*rest\b")
_VAT_TOTAL = re.compile(r"total tva|tva total|valoare tva|din care tva|total vat|vat total")
_VAT_LINE = re.compile(r"(?<![a-z])(?:tva|vat|t\.v\.a)(?![a-z])")
_VAT_NOT = re.compile(r"fara tva|cod tva|tva la incasare|neplatitor|scutit|baza")

_DATE_NUM = re.compile(r"(?<![\d.,])(\d{1,2})\s?([./-])\s?(\d{1,2})\s?\2\s?(\d{4}|\d{2})(?!\d)")
_DATE_ISO = re.compile(r"(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?!\d)")
_MONTHS = {
    "ian": 1, "feb": 2, "mar": 3, "apr": 4, "mai": 5, "iun": 6, "iul": 7, "aug": 8, "sep": 9,
    "oct": 10, "noi": 11, "nov": 11, "dec": 12, "jan": 1, "may": 5, "jun": 6, "jul": 7,
}
_DATE_NAME = re.compile(r"(?<!\d)(\d{1,2})[ .-]+([a-z]{3})[a-z]*\.?[ .-]+(20\d{2})(?!\d)")
_DATE_SKIP = re.compile(r"scaden|due|termen|expir|valabil|nasc|livr|garant")
_DATE_PREFER = re.compile(r"\bdata\b|\bdate\b|emit|\bdin\b|\bora\b")
_DATE_OCR = re.compile(r"(?<=[\d./-])[oO](?=[\d./-])")

_TAX_ID = re.compile(
    r"(?:\bc\.?\s?[i1l]\.?\s?f\.?|\bc\.?\s?u\.?\s?[i1l]\.?(?![a-z])"
    r"|\bcod (?:de )?(?:inregistrare )?"
    r"fiscal\w*|\bcod unic\w*(?: de inregistrare)?|\bcod tva|\bvat (?:id|no|number)|\bc\.f\.)"
    r"(?:/cnp)?\s*(?:al\s+)?(?:client\w*|cumparator\w*|beneficiar\w*|furnizor\w*|vanzator\w*"
    r"|emitent\w*)?\s*[:.=]?\s*(r[o0])?\s?"
    r"(\d{2,10})\b"
)
_BUYER = re.compile(r"client|cumparator|beneficiar|buyer|customer|bill to")
_SELLER = re.compile(r"furnizor|vanzator|supplier|seller|emitent|prestator")
_COMPANY = re.compile(
    r"(?<![a-z])(?:s\.?\s?r\.?\s?l\.?|s\.a\.?|sa|p\.?f\.?a\.?|i\.i\.?|s\.?n\.?c\.?|s\.?c\.?s\.?)"
    r"(?![a-z])"
)
_HEADER_NOT_NAME = re.compile(
    r"^\W*(?:bon|factura|invoice|chitanta|cif|cui|c\.i\.f|c\.u\.i|cod|str\b|strada|bd\b|b-dul"
    r"|bulevard|calea|sos\b|soseaua|tel|telefon|fax|www|http|nr\b|data|ora|jud|judet|mun\b"
    r"|municipiul|sector|loc\b|localitatea|punct de lucru|reg\.? com|j\d|capital|iban|banca"
    r"|email|e-mail|casier|operator|client|cumparator|furnizor|seria|serie|total)"
)
_INVOICE = re.compile(r"(?<![a-z])(?:factura|invoice|fact\.)")
_BON = re.compile(r"bon fiscal|(?<![a-z])bf\b|nr\.? ?bon|casier|cod fiscal al casei|\bz:? ?\d")
_CHITANTA = re.compile(r"(?<![a-z])chitanta")
_NUM_SERIES = re.compile(
    r"(?:seria|serie)\s*[:.]?\s*([a-z]{1,8})\s*[,;]?\s*(?:nr|numar|numarul|no)\b\.?\s*[:.]?\s*"
    r"([a-z0-9/-]*\d[a-z0-9/-]*)"
)
_NUM_INVOICE = re.compile(
    r"(?:nr\.? ?factura|numar factura|factura(?: fiscala)?(?: nr| numar| no| numarul)?|invoice"
    r"(?: no| number| nr)?)\b\.?\s*[:#.]?\s*([a-z]{0,8}[-/ ]?\d[a-z0-9/-]*)"
)
_NUM_BON = re.compile(
    r"(?:bon fiscal nr|nr\.? ?bon(?: fiscal)?|numar bon|bon nr|bon fiscal|(?<![a-z])bf|bon)\b"
    r"\.?\s*[:#.]?\s*(\d{1,12})\b"
)
_NUM_CHITANTA = re.compile(
    r"chitanta\w*(?: nr| numar| no)?\b\.?\s*[:#.]?\s*([a-z]{0,6}[-/ ]?\d[\w/-]*)"
)
_CURRENCY = re.compile(r"\b(eur|euro|usd|gbp)\b|[€$£]")
_CUR_MAP = {"eur": "EUR", "euro": "EUR", "usd": "USD", "gbp": "GBP", "€": "EUR", "$": "USD",
            "£": "GBP"}

_Q_TOTAL = (
    "Nu am putut citi sigur totalul de pe document. Care este suma plătită?",
    "I could not read the total on this document with confidence. What amount was paid?",
)
_Q_DATE = (
    "Nu am putut citi sigur data de pe document. Ce dată are?",
    "I could not read the date on this document with confidence. What is its date?",
)
_Q_BOTH = (
    "Nu am putut citi documentul. Scrie, te rog, suma și data.",
    "I could not read this document. Please type the amount and the date.",
)


def _keys(line: str) -> str:
    """Normalize one line for keyword matching, undoing common OCR slips."""
    n = normalize(line)
    n = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", n)
    n = re.sub(r"(?<=[a-z])1(?=[a-z])", "l", n)
    n = _SPACED_WORD.sub(lambda m: m.group(0).replace(" ", ""), n)
    return re.sub(r"\s+", " ", n).strip()


def _dec(whole: str, cents: str) -> Decimal | None:
    try:
        value = Decimal(re.sub(r"[ .,]", "", whole) + "." + cents)
    except InvalidOperation:
        return None
    return value if 0 <= value < Decimal(10000000) else None


def _money(line: str) -> list[Decimal]:
    clean = _PERCENT.sub(" ", line)
    out = []
    for m in _MONEY.finditer(clean):
        value = _dec(m.group(1), m.group(2))
        if value is not None:
            out.append(value)
    return out


def _noisy_money(line: str) -> list[Decimal]:
    """Amounts in which OCR read letters for digits ("12O,5O")."""
    out = []
    for m in _NOISY_MONEY.finditer(_PERCENT.sub(" ", line)):
        whole, cents = m.group(1), m.group(2)
        if not re.search(r"\d", whole + cents):
            continue
        value = _dec(whole.translate(_OCR_DIGITS), cents.translate(_OCR_DIGITS))
        if value is not None:
            out.append(value)
    return out


def _valid_date(y: int, m: int, d: int, today: date) -> date | None:
    if y < 100:
        y += 2000
    try:
        found = date(y, m, d)
    except ValueError:
        return None
    if found > today + timedelta(days=1) or found < today - timedelta(days=_MAX_AGE_DAYS):
        return None
    return found


def _find_date(lines: list[str], keys: list[str], today: date) -> date | None:
    preferred: list[date] = []
    others: list[date] = []
    for line, key in zip(lines, keys, strict=True):
        if _DATE_SKIP.search(key):
            continue
        text = _DATE_OCR.sub("0", line)
        found: list[date | None] = []
        for m in _DATE_ISO.finditer(text):
            found.append(_valid_date(int(m[1]), int(m[2]), int(m[3]), today))
        for m in _DATE_NUM.finditer(text):
            found.append(_valid_date(int(m[4]), int(m[3]), int(m[1]), today))
        for m in _DATE_NAME.finditer(key):
            month = _MONTHS.get(m[2])
            if month:
                found.append(_valid_date(int(m[3]), month, int(m[1]), today))
        good = [d for d in found if d is not None]
        (preferred if _DATE_PREFER.search(key) else others).extend(good)
    pool = preferred or others
    if not pool:
        return None
    # Two different dates with equal standing (for example issue date and delivery date
    # both unlabeled): take the first, as documents print the issue date first.
    return pool[0]


def _find_ids(keys: list[str]) -> tuple[str | None, str | None]:
    """Return (seller tax id, buyer tax id)."""
    seller = buyer = None
    buyer_zone = 0
    for key in keys:
        is_buyer_line = bool(_BUYER.search(key))
        if _SELLER.search(key) and not is_buyer_line:
            buyer_zone = 0
        elif is_buyer_line:
            buyer_zone = 6
        ids = [("RO" if m.group(1) else "") + m.group(2) for m in _TAX_ID.finditer(key)]
        for pos, tax_id in enumerate(ids):
            second_column = len(ids) > 1 and pos > 0
            if second_column or ((is_buyer_line or buyer_zone > 0) and len(ids) == 1):
                buyer = buyer or tax_id
            elif seller is None:
                seller = tax_id
            elif buyer is None and tax_id != seller and (is_buyer_line or buyer_zone > 0):
                buyer = tax_id
        if buyer_zone:
            buyer_zone -= 1
    return seller, buyer


def _find_seller(lines: list[str], keys: list[str]) -> str | None:
    head = [(line, key) for line, key in zip(lines, keys, strict=True) if key][:10]
    for line, key in head:
        if _COMPANY.search(key) and re.search(r"[a-z]{3}", key):
            name = _tidy_name(line)
            if _COMPANY.search(normalize(name)):
                return name
        if _BUYER.search(key) and not _SELLER.search(key):
            break
    for line, key in head[:4]:
        if _HEADER_NOT_NAME.search(key) or not re.search(r"[a-z]{3}", key):
            continue
        if sum(c.isdigit() for c in key) > len(key) // 3:
            continue
        return _tidy_name(line)
    return None


def _tidy_name(line: str) -> str:
    name = re.sub(
        r"(?i)^\W*(?:furnizor|vanzator|vânzător|supplier|seller|emitent)\s*[:.]?\s*", "", line
    )
    name = re.split(r"(?i)\s{2,}|\b(?:c\.?i\.?f|c\.?u\.?i|cod fiscal|client|cumparator)\b", name)[0]
    name = re.sub(r"\s+", " ", name).strip(" .,:;*#|-_=~'\"")
    return name[:80]


def _find_number(keys: list[str], lines: list[str], doc_type: str) -> str | None:
    for key in keys:
        m = _NUM_SERIES.search(key)
        if m and doc_type != "bon":
            return f"{m.group(1).upper()} {m.group(2).upper()}"
    rx = {"factura": _NUM_INVOICE, "bon": _NUM_BON, "chitanta": _NUM_CHITANTA}[doc_type]
    for key in keys:
        m = rx.search(key)
        if m:
            return re.sub(r"\s+", "", m.group(1)).upper().strip("-/")
    return None


def _total(keys: list[str]) -> tuple[Decimal | None, bool]:
    """Return (total, clean). ``clean`` is False when digits had to be guessed from letters."""
    best: list[tuple[Decimal, bool]] = []
    plain: list[tuple[Decimal, bool]] = []
    for i, key in enumerate(keys):
        is_best = bool(_TOTAL_BEST.search(key))
        if not is_best and not (_TOTAL_PLAIN.search(key) and not _TOTAL_NOT.search(key)):
            continue
        if not is_best and "%" in key:
            continue
        values, clean = _money(key), True
        if not values:
            values, clean = _noisy_money(key), False
        if not values and i + 1 < len(keys) and _ONLY_AMOUNT.fullmatch(keys[i + 1]):
            values, clean = _money(keys[i + 1]), True  # amount printed on the next line
        if values:
            (best if is_best else plain).append((values[-1], clean))
    pool = best or plain
    if not pool:
        return None, False
    amounts = {value for value, _ in pool}
    if len(amounts) > 1:
        # Several different "total" lines of the same standing: keep the largest, not clean.
        return max(amounts), False
    value = pool[0][0]
    return (value if value > 0 else None), all(clean for _, clean in pool)


def _payments(keys: list[str]) -> tuple[dict[str, Decimal], Decimal]:
    paid: dict[str, Decimal] = {}
    rest = Decimal(0)
    for key in keys:
        if _REST_LINE.search(key):
            values = _money(key)
            if values:
                rest = values[-1]
            continue
        m = _PAY_LINE.search(key)
        if not m:
            continue
        values = _money(key)
        method = "cash" if m.group(1) in ("numerar", "cash") else "bank"
        if m.group(1).startswith(("tichete", "voucher", "bonuri")):
            method = "other"
        paid[method] = paid.get(method, Decimal(0)) + (values[-1] if values else Decimal(0))
    return paid, rest


def _vat(keys: list[str]) -> Decimal | None:
    overall: Decimal | None = None
    by_rate = Decimal(0)
    rate_lines = 0
    for key in keys:
        if not _VAT_LINE.search(key) or _VAT_NOT.search(key):
            continue
        values = _money(key)
        if not values:
            continue
        if _PERCENT.search(key):
            by_rate += values[-1]
            rate_lines += 1
        elif _VAT_TOTAL.search(key) or overall is None:
            overall = values[-1]
    if overall is not None:
        return overall
    return by_rate if rate_lines else None


def read_receipt_text(ocr_text: str, today: date) -> ReadResult:
    """Read the OCR text of one receipt or invoice."""
    lines = [ln.strip() for ln in (ocr_text or "").splitlines() if ln.strip()]
    if not lines or not re.search(r"\d", ocr_text):
        return ReadResult(status="unsure", question_ro=_Q_BOTH[0], question_en=_Q_BOTH[1])
    keys = [_keys(ln) for ln in lines]
    joined = "\n".join(keys)

    if _CHITANTA.search(joined) and not _BON.search(joined) and not _INVOICE.search(joined):
        doc_type = "chitanta"
    elif _INVOICE.search("\n".join(keys[:12])) and not re.search(r"bon fiscal", joined):
        doc_type = "factura"
    else:
        doc_type = "bon"

    total, clean = _total(keys)
    paid, rest = _payments(keys)
    paid_sum = sum(paid.values(), Decimal(0)) - rest
    confident = total is not None and clean
    if total is not None and paid_sum > 0:
        if paid_sum == total:
            confident = True  # the payment lines confirm the total
        elif clean and not any(v == total for v in paid.values()):
            confident = False  # payment lines contradict the total
    if total is None and paid_sum > 0:
        total = paid_sum  # best guess only: stays unsure

    when = _find_date(lines, keys, today)
    seller_id, buyer_id = _find_ids(keys)
    seller = _find_seller(lines, keys)
    vat = _vat(keys)
    if vat is not None and total is not None and not (0 < vat <= total * Decimal("0.30")):
        vat = None
    payment = None
    real = {k: v for k, v in paid.items() if k in ("cash", "bank")}
    if real:
        payment = max(real, key=lambda k: real[k])
    elif re.search(r"\b(?:visa|mastercard|maestro|contactless|tranzactie aprobata|pos)\b", joined):
        payment = "bank"
    cur = _CURRENCY.search(joined)
    currency = "RON"
    if cur and not re.search(r"\b(?:lei|ron)\b", joined):
        currency = _CUR_MAP[cur.group(0)]

    label = {"bon": "Bon", "factura": "Factură", "chitanta": "Chitanță"}[doc_type]
    description = f"{label} {seller}" if seller else label
    if doc_type == "bon":
        if buyer_id:
            description += f" (CIF cumpărător pe bon: {buyer_id})"
        else:
            description += " (bon fără CIF-ul cumpărătorului)"

    entries: tuple[Entry, ...] = ()
    if total is not None:
        entries = (
            Entry(
                kind="expense",
                amount=total.quantize(_CENT),
                currency=currency,
                date=when,
                description=description,
                counterparty=seller,
                counterparty_tax_id=seller_id,
                payment=payment,
                doc_type=doc_type,
                doc_number=_find_number(keys, lines, doc_type),
                vat_amount=vat.quantize(_CENT) if vat is not None else None,
                confidence=Decimal("0.850") if confident and when else Decimal("0.400"),
                raw=ocr_text,
                buyer_code_on_receipt=bool(buyer_id) if doc_type == "bon" else None,
            ),
        )
    if confident and when is not None:
        return ReadResult(status="entries", entries=entries)
    question = _Q_BOTH if (total is None and when is None) else (_Q_DATE if confident else _Q_TOTAL)
    return ReadResult(
        status="unsure", entries=entries, question_ro=question[0], question_en=question[1]
    )


_EXPLICIT_RON = re.compile(r"\bron\b|\blei\s+rom[aâ]ne[sșş]ti\b", re.IGNORECASE)


def names_ron_explicitly(ocr_text: str) -> bool:
    """True when the document's own text says RON or "lei românești" (not just "lei").

    Used for users whose bare "lei" is another currency (Moldova): such a receipt stays
    in RON and is converted, instead of being read as local lei.
    """
    return bool(_EXPLICIT_RON.search(ocr_text or ""))


def buyer_code_printed(ocr_text: str) -> bool:
    """True when a buyer fiscal code is printed on the document."""
    keys = [_keys(ln) for ln in (ocr_text or "").splitlines() if ln.strip()]
    return _find_ids(keys)[1] is not None
