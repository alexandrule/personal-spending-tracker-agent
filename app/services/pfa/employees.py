"""The number of employees a user states for a regime whose tax has a minimum per employee.

Asked once at sign-up ("employees" step: how many employees worked at least one day this
month under an employment contract) and changed later with ``/angajati``:

- ``/angajati 2``          two employees from the current month on;
- ``/angajati 2026-03 2``  two employees in March 2026 only.

Stored on ``PfaUser.employees`` as ``{"2026-03": 2, "=2026-05": 3}`` (a key starting with
"=" holds for that month only) and passed to the tax rules as ``Profile.headcount``.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.models.pfa_user import PfaUser

STATE_EMPLOYEES = "employees"
MAX_EMPLOYEES = 9999
BUTTONS = (0, 1, 2, 3, 4, 5)

TEXTS: dict[str, dict[str, str]] = {
    "question": {
        "ro": "Câți angajați au lucrat cel puțin o zi luna aceasta cu contract individual de "
        "muncă? Te numeri și tu, dacă ești angajat al societății. (Minimul impozitului unic "
        "se calculează pe angajat, lună de lună.) Alege sau scrie numărul.",
        "en": "How many employees worked at least one day this month under an employment "
        "contract? Count yourself if the company employs you. (The minimum single tax is "
        "computed per employee, month by month.) Tap or type the number.",
    },
    "set_from": {
        "ro": "Am notat: {n} {word} începând cu luna {month}. Minimul lunar se calculează "
        "cu acest număr: /registru",
        "en": "Noted: {n} {word} from month {month} on. The monthly minimum is computed with "
        "this number: /registru",
    },
    "set_only": {
        "ro": "Am notat: {n} {word} în luna {month} (doar în această lună). /registru",
        "en": "Noted: {n} {word} in month {month} (that month only). /registru",
    },
    "usage": {
        "ro": "Scrie numărul de angajați care au lucrat cel puțin o zi în lună cu contract de "
        "muncă: /angajati 2 (din luna aceasta încolo) sau /angajati 2026-03 2 (doar pentru "
        "martie 2026).",
        "en": "Send the number of employees who worked at least one day in the month under an "
        "employment contract: /angajati 2 (from this month on) or /angajati 2026-03 2 (for "
        "March 2026 only).",
    },
    "current": {"ro": "Ce am notat până acum:", "en": "Stated so far:"},
    "none": {"ro": "Nu mi-ai spus încă numărul de angajați.", "en": "No headcount stated yet."},
    "line_from": {"ro": "• din {month}: {n}", "en": "• from {month}: {n}"},
    "line_only": {"ro": "• doar în {month}: {n}", "en": "• in {month} only: {n}"},
}


def _t(lang: str, key: str, **values: object) -> str:
    text = TEXTS[key].get(lang) or TEXTS[key]["ro"]
    return text.format(**values) if values else text


def _word(count: int, lang: str) -> str:
    if lang == "en":
        return "employee" if count == 1 else "employees"
    return "angajat" if count == 1 else "angajați"


def _stamp(key: str) -> str:
    return f"{key[5:7]}.{key[:4]}"


def question(lang: str, prefix: str = "ob:employees") -> tuple[str, dict[str, Any]]:
    row = [{"text": str(n), "callback_data": f"{prefix}:{n}"} for n in BUTTONS]
    return _t(lang, "question"), {"inline_keyboard": [row]}


def parse_count(text: str) -> int | None:
    """A bare whole number of employees, or None."""
    text = (text or "").strip()
    if text.isdigit() and len(text) <= 4 and int(text) <= MAX_EMPLOYEES:
        return int(text)
    return None


def parse_command(argument: str, today: date) -> tuple[int, str, bool] | None:
    """ "2" -> (2, "2026-12", False): from the current month on.
    "2026-03 2" -> (2, "2026-03", True): for that month only. None: not understood."""
    words = (argument or "").split()
    if len(words) == 1:
        count = parse_count(words[0])
        return None if count is None else (count, f"{today.year:04d}-{today.month:02d}", False)
    if len(words) == 2:
        count = parse_count(words[1])
        found = re.fullmatch(r"(20\d\d)[-./](\d{1,2})", words[0])
        if count is not None and found and 1 <= int(found[2]) <= 12:
            return count, f"{int(found[1]):04d}-{int(found[2]):02d}", True
    return None


def store(user: PfaUser, count: int, month: str, only: bool) -> None:
    """Record one statement. "From this month on" replaces a one-month number for the same
    month; other statements are kept."""
    data = dict(user.employees or {})
    if not only:
        data.pop("=" + month, None)
    data[("=" if only else "") + month] = int(count)
    user.employees = data  # a new dict, so the JSON column is seen as changed


def headcount(user: PfaUser) -> tuple[tuple[str, int], ...]:
    """The stored statements as ``Profile.headcount``."""
    data = user.employees or {}
    return tuple(sorted((str(key), int(value)) for key, value in data.items()))


def set_text(lang: str, count: int, month: str, only: bool) -> str:
    key = "set_only" if only else "set_from"
    return _t(lang, key, n=count, word=_word(count, lang), month=_stamp(month))


def view_text(user: PfaUser, lang: str) -> str:
    """/angajati with no argument: what was stated, and how to change it."""
    stated = headcount(user)
    if not stated:
        return f"{_t(lang, 'none')}\n{_t(lang, 'usage')}"
    lines = [_t(lang, "current")]
    for key, count in stated:
        if key.startswith("="):
            lines.append(_t(lang, "line_only", month=_stamp(key[1:]), n=count))
        else:
            lines.append(_t(lang, "line_from", month=_stamp(key), n=count))
    lines.append(_t(lang, "usage"))
    return "\n".join(lines)


def usage(lang: str) -> str:
    return _t(lang, "usage")
