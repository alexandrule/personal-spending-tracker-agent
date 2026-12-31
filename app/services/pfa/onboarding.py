"""Onboarding: a few questions, each answered with one tap on an inline keyboard.

The first question ("România / Moldova") is asked only when more than one country is
registered in the core; with one country it is skipped. The questions after it are the
ones the chosen country lists in ``Country.onboarding``.
"""

from typing import Any

from app.models.pfa_user import PfaUser
from app.services.pfa.core import PfaCore
from app.services.pfa.texts import t

STATE_COUNTRY = "country"
STATE_REGIME = "regime"
STATE_VAT = "vat"
STATE_INSURANCE = "insurance"
STATE_DONE = "done"

REGIME_UNKNOWN = "unknown"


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


def steps(user: PfaUser, core: PfaCore) -> list[str]:
    """Every question this user is asked, in order."""
    asked = [STATE_COUNTRY] if len(core.countries) > 1 else []
    if user.onboarding_state == STATE_COUNTRY:
        # The country is not chosen yet: the rest depends on it.
        return asked + list(core.country(core.default_country).onboarding)
    return asked + list(core.country(user.country).onboarding)


def is_first_question(user: PfaUser, core: PfaCore) -> bool:
    return user.onboarding_state == first_state(core)


def question(user: PfaUser, core: PfaCore) -> tuple[str, dict[str, Any]] | None:
    """The question the user still has to answer, or None when onboarding is finished."""
    lang, state = user.language, user.onboarding_state
    if state == STATE_DONE:
        return None
    order = steps(user, core)
    number = f"{order.index(state) + 1}/{len(order)} · " if state in order else ""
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
        return number + t(lang, "q_insurance"), _yes_no(lang, "ob:insurance")
    return None


def _next_state(user: PfaUser, core: PfaCore, after: str) -> str:
    order = list(core.country(user.country).onboarding)
    if after == STATE_COUNTRY:
        return order[0] if order else STATE_DONE
    position = order.index(after) + 1
    return order[position] if position < len(order) else STATE_DONE


def apply_answer(user: PfaUser, core: PfaCore, step: str, value: str) -> bool:
    """Store one tapped answer. False when the tap does not match the current question."""
    if step != user.onboarding_state:
        return False
    if step == STATE_COUNTRY:
        if value not in core.countries:
            return False
        user.country = value
    elif step == STATE_REGIME:
        country = core.country(user.country)
        if value != REGIME_UNKNOWN and country.regime(value) is None:
            return False
        user.regime = value
    elif step == STATE_VAT and value in ("0", "1"):
        user.vat_payer = value == "1"
    elif step == STATE_INSURANCE and value in ("0", "1"):
        user.has_other_insurance = value == "1"
    else:
        return False
    user.onboarding_state = _next_state(user, core, step)
    return True


def done_text(user: PfaUser, core: PfaCore, trial_days: int) -> str:
    lang = user.language
    lines = [t(lang, "onboarding_done", days=trial_days)]
    regime = core.country(user.country).regime(user.regime)
    if regime is not None:
        note = regime.note_en if lang == "en" else regime.note_ro
        if note:
            lines.append(note)
    elif user.regime == REGIME_UNKNOWN:
        lines.append(t(lang, "note_unknown"))
    lines.append(t(lang, "name_hint"))
    return "\n\n".join(lines)
