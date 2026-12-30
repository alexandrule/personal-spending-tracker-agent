"""Onboarding: three questions, each answered with one tap on an inline keyboard."""

from typing import Any

from app.models.pfa_user import PfaUser
from app.services.pfa.texts import t

STATE_REGIME = "regime"
STATE_VAT = "vat"
STATE_INSURANCE = "insurance"
STATE_DONE = "done"

REGIMES = ("sistem_real", "norma", "unknown")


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


def question(user: PfaUser) -> tuple[str, dict[str, Any]] | None:
    """The question the user still has to answer, or None when onboarding is finished."""
    lang = user.language
    if user.onboarding_state == STATE_REGIME:
        return t(lang, "q_regime"), _keyboard(
            (t(lang, "btn_sistem_real"), "ob:regime:sistem_real"),
            (t(lang, "btn_norma"), "ob:regime:norma"),
            (t(lang, "btn_unknown"), "ob:regime:unknown"),
        )
    if user.onboarding_state == STATE_VAT:
        return t(lang, "q_vat"), _yes_no(lang, "ob:vat")
    if user.onboarding_state == STATE_INSURANCE:
        return t(lang, "q_insurance"), _yes_no(lang, "ob:insurance")
    return None


def apply_answer(user: PfaUser, step: str, value: str) -> bool:
    """Store one tapped answer. False when the tap does not match the current question."""
    if step != user.onboarding_state:
        return False
    if step == STATE_REGIME and value in REGIMES:
        user.regime = value
        user.onboarding_state = STATE_VAT
        return True
    if step == STATE_VAT and value in ("0", "1"):
        user.vat_payer = value == "1"
        user.onboarding_state = STATE_INSURANCE
        return True
    if step == STATE_INSURANCE and value in ("0", "1"):
        user.has_other_insurance = value == "1"
        user.onboarding_state = STATE_DONE
        return True
    return False


def done_text(user: PfaUser, trial_days: int) -> str:
    lang = user.language
    lines = [t(lang, "onboarding_done", days=trial_days)]
    if user.regime == "norma":
        lines.append(t(lang, "note_norma"))
    elif user.regime == "unknown":
        lines.append(t(lang, "note_unknown"))
    return "\n\n".join(lines)
