"""The short year summary the bot sends for /registru (Romanian or English).

Besides the totals it lists, per rule still marked "de verificat", how much deductible
expense depends on that rule, so the user or an accountant can check a short list.
"""

from app.pfa.register import FiscalRegister, TaxEstimate
from app.pfa.rules_money import fmt_date_long, fmt_money

MAX_LENGTH = 2400  # the text is always shorter than this
MAX_REVIEW_LINES = 5  # flagged rules listed with their amounts; the rest are in the export


def year_summary_text(register: FiscalRegister, taxes: TaxEstimate, lang: str = "ro") -> str:
    """Income, deductible expenses, net result and the tax estimate, in a few lines."""
    english = (lang or "ro").lower().startswith("en")
    code = "en" if english else "ro"

    def lei(value) -> str:
        return f"{fmt_money(value, code)} lei"

    flags = len(taxes.flags)
    review = register.review_amounts
    pending = register.pending_caps
    held = register.held_back
    if english:
        lines = [
            f"Books {register.year} — an estimate, check before filing",
            f"Gross income: {lei(register.gross_income)}",
            f"Deductible expenses: {lei(register.total_deductible)}",
            f"Non-deductible expenses: {lei(register.non_deductible)}",
        ]
        if register.is_loss:
            lines.append(f"Net annual loss: {lei(register.net_loss)}")
        else:
            lines.append(f"Net annual income: {lei(register.net_income)}")
        if pending > 0:
            lines.append(
                f"Not deducted yet, cap in euro not computable (the annual average BNR rate "
                f"is not published): {lei(pending)}"
            )
        cas = f"CAS (pension): {lei(taxes.cas)}"
        if taxes.cas_exempt:
            cas += " (not owed: pensioner)"
        elif taxes.cas_optional:
            cas += " (optional below the threshold)"
        cass = f"CASS (health): {lei(taxes.cass)}"
        if taxes.cass_not_owed:
            cass += " (not owed in a loss or zero-income year; insurance is optional)"
        elif taxes.cass_difference > 0:
            cass += f" (includes {lei(taxes.cass_difference)} up to the minimum base)"
        elif taxes.cass_difference_waived:
            cass += " (no top-up to the minimum base: salary or pension)"
        lines += [
            cas,
            cass,
            f"Income tax: {lei(taxes.income_tax)}",
            f"Estimated total to pay: {lei(taxes.total)}",
        ]
        if taxes.deadline is not None:
            lines.append(f"D212 return due: {fmt_date_long(taxes.deadline, 'en')}")
        if review:
            lines.append("Deductions that depend on rules still to be checked:")
            for item in review[:MAX_REVIEW_LINES]:
                lines.append(f"• {item.label_en}: {lei(item.amount)} ({item.legal_ref})")
            if len(review) > MAX_REVIEW_LINES:
                rest = sum((item.amount for item in review[MAX_REVIEW_LINES:]), 0)
                lines.append(
                    f"• {len(review) - MAX_REVIEW_LINES} more: {lei(rest)} (see the export)"
                )
        if held:
            lines.append("To check (de verificat) — deduction held back, nothing deducted yet:")
            for item in held[:MAX_REVIEW_LINES]:
                what = (item.description or "?")[:40]
                lines.append(f"• no. {item.record_id} · {what}: {lei(item.amount)}")
            if len(held) > MAX_REVIEW_LINES:
                rest = sum((item.amount for item in held[MAX_REVIEW_LINES:]), 0)
                lines.append(f"• {len(held) - MAX_REVIEW_LINES} more: {lei(rest)}")
        if flags:
            lines.append(f"To check (de verificat): {flags} points, listed in the export.")
    else:
        lines = [
            f"Registre {register.year} — estimare, de verificat înainte de depunere",
            f"Venit brut: {lei(register.gross_income)}",
            f"Cheltuieli deductibile: {lei(register.total_deductible)}",
            f"Cheltuieli nedeductibile: {lei(register.non_deductible)}",
        ]
        if register.is_loss:
            lines.append(f"Pierdere netă anuală: {lei(register.net_loss)}")
        else:
            lines.append(f"Venit net anual: {lei(register.net_income)}")
        if pending > 0:
            lines.append(
                f"Nededus încă, plafon în euro necalculabil (cursul mediu anual BNR nu este "
                f"publicat): {lei(pending)}"
            )
        cas = f"CAS (pensie): {lei(taxes.cas)}"
        if taxes.cas_exempt:
            cas += " (nu se datorează: pensionar)"
        elif taxes.cas_optional:
            cas += " (opțională sub plafon)"
        cass = f"CASS (sănătate): {lei(taxes.cass)}"
        if taxes.cass_not_owed:
            cass += " (nu se datorează în an cu pierdere sau venit zero; asigurarea e opțională)"
        elif taxes.cass_difference > 0:
            cass += f" (include {lei(taxes.cass_difference)} până la baza minimă)"
        elif taxes.cass_difference_waived:
            cass += " (fără diferența până la baza minimă: salariu sau pensie)"
        lines += [
            cas,
            cass,
            f"Impozit pe venit: {lei(taxes.income_tax)}",
            f"Total estimat de plată: {lei(taxes.total)}",
        ]
        if taxes.deadline is not None:
            lines.append(f"Termen Declarația unică (D212): {fmt_date_long(taxes.deadline)}")
        if review:
            lines.append("Deduceri care depind de reguli încă de verificat:")
            for item in review[:MAX_REVIEW_LINES]:
                lines.append(f"• {item.label_ro}: {lei(item.amount)} ({item.legal_ref})")
            if len(review) > MAX_REVIEW_LINES:
                rest = sum((item.amount for item in review[MAX_REVIEW_LINES:]), 0)
                lines.append(
                    f"• încă {len(review) - MAX_REVIEW_LINES}: {lei(rest)} (vezi exportul)"
                )
        if held:
            lines.append("De verificat — deducere reținută, nimic dedus deocamdată:")
            for item in held[:MAX_REVIEW_LINES]:
                what = (item.description or "?")[:40]
                lines.append(f"• nr. {item.record_id} · {what}: {lei(item.amount)}")
            if len(held) > MAX_REVIEW_LINES:
                rest = sum((item.amount for item in held[MAX_REVIEW_LINES:]), 0)
                lines.append(f"• încă {len(held) - MAX_REVIEW_LINES}: {lei(rest)}")
        if flags:
            lines.append(f"De verificat: {flags} puncte, detaliate în export.")
    text = "\n".join(lines)
    if len(text) >= MAX_LENGTH:  # cannot happen with real amounts; kept as a hard limit
        text = text[: MAX_LENGTH - 2].rstrip() + "…"
    return text
