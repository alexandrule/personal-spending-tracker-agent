"""The /registru text: short, in Romanian or English, with the main figures."""

from datetime import date
from decimal import Decimal

from app.pfa.register import build_fiscal_register, estimate_taxes
from app.pfa.summary import MAX_LENGTH, MAX_REVIEW_LINES, year_summary_text
from app.pfa.types import Profile, Record

D = Decimal
PROFILE = Profile(tax_year=2026)


def books(income: str, spent: str, extra: list[Record] | None = None, profile: Profile = PROFILE):
    records = [
        Record("1", "income", date(2026, 1, 10), D(income), "bank", "factura", "F1", "Servicii"),
        Record(
            "2",
            "expense",
            date(2026, 2, 1),
            D(spent),
            "bank",
            "factura",
            "A1",
            "Hosting",
            category="software",
        ),
        *(extra or []),
    ]
    register = build_fiscal_register(records, profile)
    return register, estimate_taxes(register, profile)


def test_romanian_summary_has_the_figures_and_the_estimate_warning():
    text = year_summary_text(*books("100000", "21600"), "ro")
    assert "2026" in text
    assert "estimare, de verificat înainte de depunere" in text
    assert "Venit brut: 100.000,00 lei" in text
    assert "Cheltuieli deductibile: 21.600,00 lei" in text
    assert "Venit net anual: 78.400,00 lei" in text
    assert "CAS (pensie): 12.150,00 lei" in text
    assert "CASS (sănătate): 7.840,00 lei" in text
    assert "Impozit pe venit: 5.841,00 lei" in text
    assert "Total estimat de plată: 25.831,00 lei" in text
    assert "25 mai 2027" in text
    assert len(text) < 900


def test_english_summary():
    text = year_summary_text(*books("100000", "21600"), "en")
    assert "Gross income: 100,000.00 lei" in text
    assert "Net annual income: 78,400.00 lei" in text
    assert "Income tax: 5,841.00 lei" in text
    assert "Estimated total to pay: 25,831.00 lei" in text
    assert "check before filing" in text
    assert "25 May 2027" in text
    assert len(text) < 900


def test_loss_year_and_cass_top_up_wording():
    """Cod fiscal art. 174 alin. (2): no CASS in a loss year; art. 174 alin. (6): the
    difference up to the minimum base when the net income is below 6 minimum wages."""
    ro = year_summary_text(*books("10000", "15000"), "ro")
    assert "Pierdere netă anuală: 5.000,00 lei" in ro
    assert "opțională sub plafon" in ro
    assert "CASS (sănătate): 0,00 lei (nu se datorează în an cu pierdere" in ro
    assert "Total estimat de plată: 0,00 lei" in ro
    en = year_summary_text(*books("10000", "15000"), "en-GB")
    assert "Net annual loss: 5,000.00 lei" in en
    assert "optional below the threshold" in en
    assert "not owed in a loss or zero-income year" in en
    low = year_summary_text(*books("11000", "1000"), "ro")
    assert "include 1.430,00 lei până la baza minimă" in low


def test_pensioner_and_employee_wording():
    """Cod fiscal art. 150 alin. (1) (no CAS for pensioners); art. 174 alin. (7) (no top-up
    with a pension or with a salary of at least 6 minimum wages)."""
    pensioner = Profile(tax_year=2026, has_other_insurance=True, pensioner=True)
    ro = year_summary_text(*books("61000", "1000", profile=pensioner), "ro")
    assert "CAS (pensie): 0,00 lei (nu se datorează: pensionar)" in ro
    en = year_summary_text(*books("61000", "1000", profile=pensioner), "en")
    assert "CAS (pension): 0.00 lei (not owed: pensioner)" in en
    employee = Profile(tax_year=2026, has_other_insurance=True, salary_at_least_6_min_wages=True)
    ro = year_summary_text(*books("11000", "1000", profile=employee), "ro")
    assert "CASS (sănătate): 1.000,00 lei (fără diferența până la baza minimă" in ro


def test_flagged_rules_are_listed_with_their_amounts_and_no_internal_tags():
    extra = [
        Record(
            "o1",
            "expense",
            date(2026, 3, 1),
            D("700"),
            "bank",
            "factura",
            "O1",
            "Diverse",
            category="alte_cheltuieli",
        ),
        Record(
            "h1",
            "expense",
            date(2026, 3, 2),
            D("1500"),
            "bank",
            "factura",
            "H1",
            "Abonament medical",
            category="sanatate_voluntara",
            deductibility="limited",
            cap_key="sanatate",
        ),
    ]
    register, taxes = books("100000", "21600", extra)
    ro = year_summary_text(register, taxes, "ro")
    assert "Deduceri care depind de reguli încă de verificat:" in ro
    assert "• Alte cheltuieli pentru activitate: 700,00 lei (Cod fiscal art. 68 alin. (4)" in ro
    # The euro cap cannot be computed without the annual average rate: shown, not deducted.
    assert "plafon în euro necalculabil" in ro and "1.500,00 lei" in ro
    en = year_summary_text(register, taxes, "en")
    assert "Deductions that depend on rules still to be checked:" in en
    assert "• Other business expenses: 700.00 lei" in en
    assert "cap in euro not computable" in en
    for text in (ro, en):
        for tag in ("[C1]", "[C2]", "[UNCONFIRMED]", "[CONFIRMED]", "C1", "C2", "UNCONFIRMED"):
            assert tag not in text
    # Nothing flagged: no list.
    plain = year_summary_text(*books("100000", "21600"), "ro")
    assert "Deduceri care depind" not in plain


def test_flags_are_counted_not_listed_so_the_text_stays_short():
    extra = [
        Record(
            f"x{n}",
            "expense",
            date(2026, 3, n + 1),
            D("123456789.12"),
            "bank",
            "factura",
            f"D{n}",
            "Abonament",
            category="sanatate_voluntara",
            deductibility="limited",
            cap_key="sanatate",
        )
        for n in range(5)
    ] + [
        Record(
            "lap",
            "expense",
            date(2026, 4, 1),
            D("9000"),
            "bank",
            "factura",
            "L1",
            "Laptop",
            category="echipamente_it",
            deductibility="depreciation",
        ),
        Record(
            "acc",
            "expense",
            date(2026, 4, 2),
            D("900"),
            "bank",
            "factura",
            "C1",
            "Contabil",
            category="contabilitate",
        ),
    ]
    register, taxes = books("987654321987.55", "1234567.89", extra)
    assert len(taxes.flags) >= 4
    for lang in ("ro", "en"):
        text = year_summary_text(register, taxes, lang)
        assert len(text) < MAX_LENGTH < 4096  # one Telegram message
        assert str(len(taxes.flags)) in text
        assert text.count("\n• ") <= MAX_REVIEW_LINES + 1
    assert "De verificat" in year_summary_text(register, taxes, "ro")
    assert "To check" in year_summary_text(register, taxes, "en")


def test_unknown_language_falls_back_to_romanian():
    assert "Venit brut" in year_summary_text(*books("1000", "100"), "fr")
