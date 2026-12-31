"""Onboarding: a few questions, each answered with one tap on an inline keyboard.

The first question ("România / Moldova") is asked only when more than one country is
registered in the core; with one country it is skipped. The questions after it are the
ones the chosen country lists in ``Country.onboarding``, plus the ones it lists for the
chosen regime in ``Country.onboarding_by_regime`` (asked right after the regime).

A country with ``regime_help_ro`` answers "Nu știu" with a short description of its
regimes and asks again; "continue without a regime" then stores the regime "unknown".
"""

from datetime import date
from typing import Any

from app.models.pfa_user import PfaUser
from app.services.pfa import employees, profile
from app.services.pfa.core import PfaCore
from app.services.pfa.texts import t

STATE_COUNTRY = "country"
STATE_REGIME = "regime"
STATE_VAT = "vat"
STATE_INSURANCE = "insurance"
STATE_SALARY = profile.STATE_SALARY  # asked after "Angajat" at the insurance question
STATE_EMPLOYEE = "employee"  # asked for some regimes only; stores has_other_insurance
STATE_PENSIONER = "pensioner"  # asked for some regimes only; stores pensioner
STATE_INSURED = "insured"  # already medically insured; stores has_other_insurance
# A personal exemption already used at a workplace; stores exemption_used_at_work.
STATE_EXEMPTION = "exemption"
# How many employees worked this month under an employment contract; stores ``employees``.
# Answered with a tap (0 to 5) or by typing the number.
STATE_EMPLOYEES = employees.STATE_EMPLOYEES
STATE_DONE = "done"

REGIME_UNKNOWN = "unknown"
REGIME_SKIP = "skip"  # the "continue without a regime" button under the regime help


def _keyboard(*buttons: tuple[str, str]) -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": text, "callback_data": data}] for text, data in buttons]}


def _yes_no(lang: str, prefix: str) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": t(lang, "btn_yes"), "callback_data": f"{prefix}:1"},
                {"text": t(lang, "btn_no"), "callback_data": f"{prefix}:0"},
            ]
        ]
    }


def first_state(core: PfaCore) -> str:
    """Where a brand-new user starts."""
    if len(core.countries) > 1:
        return STATE_COUNTRY
    steps = core.country(core.default_country).onboarding
    return steps[0] if steps else STATE_DONE


def _country_steps(country: Any, regime: str) -> list[str]:
    """The country's questions, with the chosen regime's own questions after the regime."""
    order = list(country.onboarding)
    extra = list((country.onboarding_by_regime or {}).get(regime, ()))
    if extra and STATE_REGIME in order:
        position = order.index(STATE_REGIME) + 1
        order[position:position] = extra
    return order


def steps(user: PfaUser, core: PfaCore) -> list[str]:
    """Every question this user is asked, in order."""
    asked = [STATE_COUNTRY] if len(core.countries) > 1 else []
    if user.onboarding_state == STATE_COUNTRY:
        # The country is not chosen yet: the rest depends on it.
        return asked + list(core.country(core.default_country).onboarding)
    if user.onboarding_state == STATE_REGIME:
        # The regime is not chosen yet: its own questions are not known.
        return asked + list(core.country(user.country).onboarding)
    return asked + _country_steps(core.country(user.country), user.regime)


def _total_known(user: PfaUser, core: PfaCore) -> bool:
    """Whether the number of questions this user will be asked is already certain."""
    if user.onboarding_state == STATE_COUNTRY:
        countries = list(core.countries.values())
        return len({len(c.onboarding) for c in countries}) == 1 and not any(
            c.onboarding_by_regime for c in countries
        )
    if user.onboarding_state == STATE_REGIME:
        return not core.country(user.country).onboarding_by_regime
    return True


def is_first_question(user: PfaUser, core: PfaCore) -> bool:
    return user.onboarding_state == first_state(core)


def question(user: PfaUser, core: PfaCore) -> tuple[str, dict[str, Any]] | None:
    """The question the user still has to answer, or None when onboarding is finished."""
    lang, state = user.language, user.onboarding_state
    if state == STATE_DONE:
        return None
    order = steps(user, core)
    number = ""
    if state in order:
        # The total is shown only once it is certain: it can depend on the country and,
        # for some countries, on the regime, and a total that later changes misleads.
        total = f"/{len(order)}" if _total_known(user, core) else ""
        number = f"{order.index(state) + 1}{total} · "
    if state == STATE_COUNTRY:
        buttons = [
            (c.name_en if lang == "en" else c.name_ro, f"ob:country:{c.code}")
            for c in core.countries.values()
        ]
        return number + t(lang, "q_country"), _keyboard(*buttons)
    country = core.country(user.country)
    if state == STATE_REGIME:
        asked = country.regime_question_en if lang == "en" else country.regime_question_ro
        buttons = [
            (r.label_en if lang == "en" else r.label_ro, f"ob:regime:{r.key}")
            for r in country.regimes
        ]
        buttons.append((t(lang, "btn_unknown"), f"ob:regime:{REGIME_UNKNOWN}"))
        return number + (asked or t(lang, "q_regime")), _keyboard(*buttons)
    if state == STATE_VAT:
        return number + t(lang, "q_vat"), _yes_no(lang, "ob:vat")
    if state == STATE_INSURANCE:
        # Nu / Angajat / Pensionar (the facts the contribution rules read).
        text, markup = profile.insurance_question(lang)
        return number + text, markup
    if state == STATE_SALARY:
        floor = core.salary_floor(user.country)
        if floor is not None:
            return profile.salary_question(lang, floor)
    if state == STATE_EMPLOYEE:
        return number + t(lang, "q_employee"), _yes_no(lang, "ob:employee")
    if state == STATE_PENSIONER:
        return number + t(lang, "q_pensioner"), _yes_no(lang, "ob:pensioner")
    if state == STATE_INSURED:
        return number + t(lang, "q_insured"), _yes_no(lang, "ob:insured")
    if state == STATE_EXEMPTION:
        return number + t(lang, "q_exemption"), _yes_no(lang, "ob:exemption")
    if state == STATE_EMPLOYEES:
        text, markup = employees.question(lang)
        return number + text, markup
    return None


def regime_help(
    user: PfaUser, core: PfaCore, step: str, value: str
) -> tuple[str, dict[str, Any]] | None:
    """The answer to "Nu știu" for a country that describes its regimes: the description,
    then the same regimes again and a button to continue without one. None otherwise."""
    if step != STATE_REGIME or user.onboarding_state != STATE_REGIME or value != REGIME_UNKNOWN:
        return None
    country = core.country(user.country)
    lang = user.language
    text = country.regime_help_en if lang == "en" else country.regime_help_ro
    if not text:
        return None
    buttons = [
        (r.label_en if lang == "en" else r.label_ro, f"ob:regime:{r.key}") for r in country.regimes
    ]
    buttons.append((t(lang, "btn_regime_skip"), f"ob:regime:{REGIME_SKIP}"))
    return text, _keyboard(*buttons)


def _next_state(user: PfaUser, core: PfaCore, after: str) -> str:
    order = _country_steps(core.country(user.country), user.regime)
    if after == STATE_COUNTRY:
        return order[0] if order else STATE_DONE
    position = order.index(after) + 1
    return order[position] if position < len(order) else STATE_DONE


def apply_answer(
    user: PfaUser, core: PfaCore, step: str, value: str, today: date | None = None
) -> bool:
    """Store one tapped answer. False when the tap does not match the current question.
    ``today`` dates an answer that holds "from this month on" (the number of employees)."""
    if step != user.onboarding_state:
        return False
    if step == STATE_COUNTRY:
        if value not in core.countries:
            return False
        user.country = value
    elif step == STATE_REGIME:
        country = core.country(user.country)
        if value == REGIME_SKIP and country.regime_help_ro:
            value = REGIME_UNKNOWN
        if value != REGIME_UNKNOWN and country.regime(value) is None:
            return False
        user.regime = value
        # An answer given for another regime is not carried over: it is asked again
        # where the new regime needs it.
        user.exemption_used_at_work = None
    elif step == STATE_VAT and value in ("0", "1"):
        user.vat_payer = value == "1"
    elif step == STATE_INSURANCE and profile.apply_insurance(user, value):
        if value == profile.INSURANCE_EMPLOYEE and core.salary_floor(user.country) is not None:
            # One more tap for an employee: does the salary reach the waiver level?
            user.onboarding_state = STATE_SALARY
            return True
    elif step == STATE_SALARY and profile.apply_salary(user, value):
        step = STATE_INSURANCE  # the salary question belongs to the insurance step
    elif step in (STATE_INSURANCE, STATE_EMPLOYEE, STATE_INSURED) and value in ("0", "1"):
        user.has_other_insurance = value == "1"
    elif step == STATE_EXEMPTION and value in ("0", "1"):
        user.exemption_used_at_work = value == "1"
    elif step == STATE_PENSIONER and value in ("0", "1"):
        user.pensioner = value == "1"
    elif step == STATE_EMPLOYEES and employees.parse_count(value) is not None:
        day = today or date.today()
        month = f"{day.year:04d}-{day.month:02d}"
        employees.store(user, employees.parse_count(value), month, only=False)
    else:
        return False
    user.onboarding_state = _next_state(user, core, step)
    return True


def done_text(user: PfaUser, core: PfaCore, trial_days: int) -> str:
    lang = user.language
    country = core.country(user.country)
    income_first = user.regime in country.income_first
    own = (getattr(country, "first_entry_by_regime", None) or {}).get(user.regime)
    if own:
        # The regime has its own first message (a company records invoices issued).
        lines = [own[1 if lang == "en" else 0].format(days=trial_days)]
    else:
        key = "onboarding_done_income" if income_first else "onboarding_done"
        lines = [t(lang, key, days=trial_days)]
    regime = country.regime(user.regime)
    if regime is not None:
        note = regime.note_en if lang == "en" else regime.note_ro
        if note:
            lines.append(note)
    elif user.regime == REGIME_UNKNOWN:
        described = core.country(user.country).regime_help_ro
        lines.append(t(lang, "note_unknown_described" if described else "note_unknown"))
    lines.append(t(lang, "name_hint"))
    return "\n\n".join(lines)
