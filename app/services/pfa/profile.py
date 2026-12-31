"""The tax facts a user states about themselves: employee or pensioner, VAT, carried losses.

Asked once at sign-up (the "insurance" step: "Ești și angajat sau pensionar?" with the
answers Nu / Angajat / Pensionar, then, for an employee, whether the gross salary reaches
the level from which the health-contribution top-up is waived) and changed later with
/profil. The answers are stored on ``PfaUser`` and reach the tax rules through ``Profile``:

- ``has_other_insurance``: employee or pensioner;
- ``pensioner``: pensioner (Romania: no CAS, Cod fiscal art. 150 alin. (1));
- ``salary_at_least_6_min_wages``: True / False for an employee, None when not asked
  (Romania: no CASS top-up from 6 minimum wages a year, art. 174 alin. (7) lit. a));
- ``carried_losses``: fiscal losses of earlier years still available.

The lei amount in the salary question comes from the country's rules through
``PfaCore.salary_floor``; a country without such a level is not asked the second question.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from app.models.pfa_user import PfaUser
from app.services.pfa.texts import fmt_number

STATE_SALARY = "salary"  # onboarding sub-step after the answer "Angajat"

INSURANCE_NONE = "none"
INSURANCE_EMPLOYEE = "emp"
INSURANCE_PENSIONER = "pen"
INSURANCE_VALUES = (INSURANCE_NONE, INSURANCE_EMPLOYEE, INSURANCE_PENSIONER)

TEXTS: dict[str, dict[str, str]] = {
    "q_insurance": {
        "ro": "Ești și angajat sau pensionar?",
        "en": "Are you also an employee or a pensioner?",
    },
    "btn_none": {"ro": "Nu", "en": "No"},
    "btn_employee": {"ro": "Angajat", "en": "Employee"},
    "btn_pensioner": {"ro": "Pensionar", "en": "Pensioner"},
    "q_salary": {
        "ro": "Salariul tău brut pe tot anul este de cel puțin {amount} lei (6 salarii minime "
        "brute)? Dacă da, nu mai plătești diferența de CASS până la baza minimă.",
        "en": "Is your gross salary for the whole year at least {amount} lei (6 minimum gross "
        "wages)? If so, you do not pay the CASS top-up to the minimum base.",
    },
    "btn_salary_yes": {"ro": "Da, cel puțin {amount} lei", "en": "Yes, at least {amount} lei"},
    "btn_salary_no": {"ro": "Nu, mai puțin", "en": "No, less"},
    "profile_title": {"ro": "Profilul tău fiscal", "en": "Your tax profile"},
    "line_vat": {"ro": "Plătitor de TVA: {value}", "en": "Registered for VAT: {value}"},
    "line_status": {"ro": "Angajat sau pensionar: {value}", "en": "Employee or pensioner: {value}"},
    "line_losses": {
        "ro": "Pierderi fiscale reportate din anii anteriori: {value}",
        "en": "Fiscal losses carried forward from earlier years: {value}",
    },
    "status_none": {"ro": "nu", "en": "no"},
    "status_pensioner": {"ro": "pensionar", "en": "pensioner"},
    "status_employee": {"ro": "angajat", "en": "employee"},
    "status_employee_high": {
        "ro": "angajat, salariu brut de cel puțin {amount} lei pe an",
        "en": "employee, gross salary of at least {amount} lei a year",
    },
    "status_employee_low": {
        "ro": "angajat, salariu brut sub {amount} lei pe an",
        "en": "employee, gross salary below {amount} lei a year",
    },
    "status_employee_unknown": {
        "ro": "angajat (nu ai spus nivelul salariului)",
        "en": "employee (salary level not stated)",
    },
    "yes": {"ro": "da", "en": "yes"},
    "no": {"ro": "nu", "en": "no"},
    "change_hint": {
        "ro": "Schimbă răspunsurile cu butoanele de mai jos. Pierderile reportate: "
        "/profil pierderi 1234,50",
        "en": "Change the answers with the buttons below. Carried losses: /profil losses 1234.50",
    },
    "btn_vat_yes": {"ro": "TVA: sunt plătitor", "en": "VAT: registered"},
    "btn_vat_no": {"ro": "TVA: nu sunt plătitor", "en": "VAT: not registered"},
    "saved": {"ro": "Am actualizat profilul.", "en": "Profile updated."},
    "losses_usage": {
        "ro": "Scrie suma pierderilor reportate, de exemplu: /profil pierderi 1234,50 "
        "(0 dacă nu ai).",
        "en": "Send the amount of carried losses, for example: /profil losses 1234.50 (0 if none).",
    },
}

LOSS_WORDS = ("pierderi", "pierdere", "losses", "loss")
MAX_LOSSES = Decimal("999999999999.99")  # what the column holds


def _t(lang: str, key: str, **values: object) -> str:
    entry = TEXTS[key]
    text = entry.get(lang) or entry["ro"]
    return text.format(**values) if values else text


def _amount(floor: Decimal, lang: str) -> str:
    return fmt_number(floor, lang, 0)


def _row(*buttons: tuple[str, str]) -> list[dict[str, str]]:
    return [{"text": text, "callback_data": data} for text, data in buttons]


def insurance_question(lang: str, prefix: str = "ob:insurance") -> tuple[str, dict[str, Any]]:
    """ "Ești și angajat sau pensionar?" with Nu / Angajat / Pensionar."""
    markup = {
        "inline_keyboard": [
            _row(
                (_t(lang, "btn_none"), f"{prefix}:{INSURANCE_NONE}"),
                (_t(lang, "btn_employee"), f"{prefix}:{INSURANCE_EMPLOYEE}"),
                (_t(lang, "btn_pensioner"), f"{prefix}:{INSURANCE_PENSIONER}"),
            )
        ]
    }
    return _t(lang, "q_insurance"), markup


def salary_question(
    lang: str, floor: Decimal, prefix: str = "ob:salary"
) -> tuple[str, dict[str, Any]]:
    """For an employee: is the yearly gross salary at least ``floor`` lei?"""
    amount = _amount(floor, lang)
    markup = {
        "inline_keyboard": [
            _row((_t(lang, "btn_salary_yes", amount=amount), f"{prefix}:1")),
            _row((_t(lang, "btn_salary_no"), f"{prefix}:0")),
        ]
    }
    return _t(lang, "q_salary", amount=amount), markup


def apply_insurance(user: PfaUser, value: str) -> bool:
    """Store Nu / Angajat / Pensionar. False when the value is not one of them."""
    if value not in INSURANCE_VALUES:
        return False
    user.has_other_insurance = value != INSURANCE_NONE
    user.pensioner = value == INSURANCE_PENSIONER
    # The salary level only matters for an employee and must be asked again.
    user.salary_at_least_6_min_wages = None
    return True


def apply_salary(user: PfaUser, value: str) -> bool:
    if value not in ("0", "1"):
        return False
    user.has_other_insurance = True
    user.pensioner = False
    user.salary_at_least_6_min_wages = value == "1"
    return True


def is_employee(user: PfaUser) -> bool:
    return bool(user.has_other_insurance) and not user.pensioner


def status_text(user: PfaUser, lang: str, floor: Decimal | None) -> str:
    if user.pensioner:
        return _t(lang, "status_pensioner")
    if not user.has_other_insurance:
        return _t(lang, "status_none")
    if floor is None:
        return _t(lang, "status_employee")
    amount = _amount(floor, lang)
    if user.salary_at_least_6_min_wages is None:
        return _t(lang, "status_employee_unknown")
    key = "status_employee_high" if user.salary_at_least_6_min_wages else "status_employee_low"
    return _t(lang, key, amount=amount)


def profile_view(
    user: PfaUser, lang: str, floor: Decimal | None, money: str, asks_vat: bool = True
) -> tuple[str, dict[str, Any]]:
    """/profil: the current answers and the buttons that change them."""
    lines = [_t(lang, "profile_title")]
    rows: list[list[dict[str, str]]] = []
    if asks_vat:
        lines.append(_t(lang, "line_vat", value=_t(lang, "yes" if user.vat_payer else "no")))
        rows.append(
            _row((_t(lang, "btn_vat_yes"), "pf:vat:1"), (_t(lang, "btn_vat_no"), "pf:vat:0"))
        )
    lines.append(_t(lang, "line_status", value=status_text(user, lang, floor)))
    lines.append(_t(lang, "line_losses", value=money))
    lines.append("")
    lines.append(_t(lang, "change_hint"))
    rows.extend(insurance_question(lang, "pf:ins")[1]["inline_keyboard"])
    return "\n".join(lines), {"inline_keyboard": rows}


def apply_callback(user: PfaUser, key: str, value: str) -> str | None:
    """A tap on a /profil button. Returns "saved", "ask_salary" or None when not understood."""
    if key == "vat" and value in ("0", "1"):
        user.vat_payer = value == "1"
        return "saved"
    if key == "ins" and apply_insurance(user, value):
        return "ask_salary" if value == INSURANCE_EMPLOYEE else "saved"
    if key == "sal" and apply_salary(user, value):
        return "saved"
    return None


def parse_losses(argument: str) -> Decimal | None:
    """ "pierderi 1234,50" -> Decimal("1234.50"); None when it is not such a command."""
    words = (argument or "").split()
    if len(words) != 2 or words[0].lower() not in LOSS_WORDS:
        return None
    text = words[1].replace("\u00a0", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0 or value > MAX_LOSSES:
        return None
    return value.quantize(Decimal("0.01"))


def saved_text(lang: str) -> str:
    return _t(lang, "saved")


def losses_usage(lang: str) -> str:
    return _t(lang, "losses_usage")
