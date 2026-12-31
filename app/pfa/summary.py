"""The short year summary the bot sends for /registru (Romanian or English)."""

from app.pfa.register import FiscalRegister, TaxEstimate
from app.pfa.rules_money import fmt_date_long, fmt_money

MAX_LENGTH = 900  # the text is always shorter than this


def year_summary_text(register: FiscalRegister, taxes: TaxEstimate, lang: str = "ro") -> str:
    """Income, deductible expenses, net result and the tax estimate, in a few lines."""
    english = (lang or "ro").lower().startswith("en")
    code = "en" if english else "ro"

    def lei(value) -> str:
        return f"{fmt_money(value, code)} lei"

    flags = len(taxes.flags)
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
        cas = f"CAS (pension): {lei(taxes.cas)}"
        if taxes.cas_optional:
            cas += " (optional below the threshold)"
        cass = f"CASS (health): {lei(taxes.cass)}"
        if taxes.cass_difference > 0:
            cass += f" (includes {lei(taxes.cass_difference)} up to the minimum base)"
        lines += [
            cas,
            cass,
            f"Income tax: {lei(taxes.income_tax)}",
            f"Estimated total to pay: {lei(taxes.total)}",
        ]
        if taxes.deadline is not None:
            lines.append(f"D212 return due: {fmt_date_long(taxes.deadline, 'en')}")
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
        cas = f"CAS (pensie): {lei(taxes.cas)}"
        if taxes.cas_optional:
            cas += " (opțională sub plafon)"
        cass = f"CASS (sănătate): {lei(taxes.cass)}"
        if taxes.cass_difference > 0:
            cass += f" (include {lei(taxes.cass_difference)} până la baza minimă)"
        lines += [
            cas,
            cass,
            f"Impozit pe venit: {lei(taxes.income_tax)}",
            f"Total estimat de plată: {lei(taxes.total)}",
        ]
        if taxes.deadline is not None:
            lines.append(f"Termen Declarația unică (D212): {fmt_date_long(taxes.deadline)}")
        if flags:
            lines.append(f"De verificat: {flags} puncte, detaliate în export.")
    text = "\n".join(lines)
    if len(text) >= MAX_LENGTH:  # cannot happen with real amounts; kept as a hard limit
        text = text[: MAX_LENGTH - 2].rstrip() + "…"
    return text
