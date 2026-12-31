"""The /registru text: short, in Romanian or English, with the main figures."""

from datetime import date
from decimal import Decimal

from app.pfa.register import build_fiscal_register, estimate_taxes
from app.pfa.summary import year_summary_text
from app.pfa.types import Profile, Record

D = Decimal
PROFILE = Profile(tax_year=2026)


def books(income: str, spent: str, extra: list[Record] | None = None):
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
    register = build_fiscal_register(records, PROFILE)
    return register, estimate_taxes(register, PROFILE)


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
    ro = year_summary_text(*books("10000", "15000"), "ro")
    assert "Pierdere netă anuală: 5.000,00 lei" in ro
    assert "opțională sub plafon" in ro
    assert "include 2.430,00 lei până la baza minimă" in ro
    en = year_summary_text(*books("10000", "15000"), "en-GB")
    assert "Net annual loss: 5,000.00 lei" in en
    assert "optional below the threshold" in en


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
        assert len(text) < 900
        assert str(len(taxes.flags)) in text
    assert "De verificat" in year_summary_text(register, taxes, "ro")
    assert "To check" in year_summary_text(register, taxes, "en")


def test_unknown_language_falls_back_to_romanian():
    assert "Venit brut" in year_summary_text(*books("1000", "100"), "fr")
