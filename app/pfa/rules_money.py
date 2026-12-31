"""Money arithmetic and Romanian number formatting for the PFA tax core.

Rounding policy (the only place it is stated): every stored figure is a ``Decimal``
rounded to two decimals (bani), half up. Intermediate products are computed exactly
and rounded once, when the figure is stored. The legal notes do not say that any
figure is rounded to whole lei, so nothing is.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
ZERO = Decimal("0.00")

_MONTHS_RO = (
    "ianuarie",
    "februarie",
    "martie",
    "aprilie",
    "mai",
    "iunie",
    "iulie",
    "august",
    "septembrie",
    "octombrie",
    "noiembrie",
    "decembrie",
)
_MONTHS_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def to_decimal(value: Decimal | int | str) -> Decimal:
    """Convert without ever passing through binary floats."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        raise TypeError("money must not be a float")
    return Decimal(str(value))


def round_lei(value: Decimal | int | str) -> Decimal:
    """Round to two decimals, half up."""
    return to_decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt_ro(value: Decimal | int | str, decimals: int = 2) -> str:
    """Romanian format: dot for thousands, comma for decimals (1.234,56)."""
    quant = Decimal(1).scaleb(-decimals)
    number = to_decimal(value).quantize(quant, rounding=ROUND_HALF_UP)
    text = f"{number:,.{decimals}f}"
    return text.replace(",", "\u00a0").replace(".", ",").replace("\u00a0", ".")


def fmt_en(value: Decimal | int | str, decimals: int = 2) -> str:
    """English format: comma for thousands, dot for decimals (1,234.56)."""
    quant = Decimal(1).scaleb(-decimals)
    number = to_decimal(value).quantize(quant, rounding=ROUND_HALF_UP)
    return f"{number:,.{decimals}f}"


def fmt_money(value: Decimal | int | str, lang: str = "ro") -> str:
    return fmt_en(value) if lang == "en" else fmt_ro(value)


def fmt_plain_ro(value: Decimal | int | str) -> str:
    """Romanian decimal comma without thousands separators (for CSV cells)."""
    return f"{round_lei(value):.2f}".replace(".", ",")


def fmt_percent(rate: Decimal | str, lang: str = "ro") -> str:
    pct = (to_decimal(rate) * 100).normalize()
    text = f"{pct:f}"
    if lang != "en":
        text = text.replace(".", ",")
    return f"{text}%"


def fmt_date_ro(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def fmt_date_long(value: date, lang: str = "ro") -> str:
    if lang == "en":
        return f"{value.day} {_MONTHS_EN[value.month - 1]} {value.year}"
    return f"{value.day} {_MONTHS_RO[value.month - 1]} {value.year}"


def month_name_ro(month: int) -> str:
    return _MONTHS_RO[month - 1]
