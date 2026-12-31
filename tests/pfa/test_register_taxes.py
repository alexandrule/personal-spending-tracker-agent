"""CAS, CASS and income tax on 2026 income, worked out by hand from the legal notes.

Minimum wage 4,050 lei: CAS thresholds 48,600 and 97,200 (CAS 12,150 / 24,300);
CASS floor 24,300 (2,430) and cap 291,600 (29,160); income tax 10%.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa.register import build_fiscal_register, estimate_taxes
from app.pfa.types import Profile, Record

D = Decimal
PROFILE = Profile(tax_year=2026)
INSURED = Profile(tax_year=2026, has_other_insurance=True)


def register_with_net(net: str, profile: Profile = PROFILE):
    """A register whose net income is exactly ``net`` (a loss when negative)."""
    amount = D(net)
    records = []
    if amount > 0:
        records.append(
            Record("i", "income", date(2026, 2, 1), amount, "bank", "factura", "F1", "Servicii")
        )
    elif amount < 0:
        records.append(
            Record(
                "e",
                "expense",
                date(2026, 2, 1),
                -amount,
                "bank",
                "factura",
                "D1",
                "Hosting",
                category="software",
            )
        )
    register = build_fiscal_register(records, profile)
    assert register.net_income == amount
    return register


def estimate(net: str, profile: Profile = PROFILE, **kwargs):
    return estimate_taxes(register_with_net(net, profile), profile, **kwargs)


@pytest.mark.parametrize(
    ("net", "cas"),
    [
        ("48599.99", "0"),  # just below 12 wages: optional
        ("48600", "12150"),  # at 12 wages
        ("48600.01", "12150"),
        ("97199.99", "12150"),  # just below 24 wages
        ("97200", "24300"),  # at 24 wages
        ("97200.01", "24300"),
        ("500000", "24300"),
    ],
)
def test_cas_threshold_edges(net, cas):
    taxes = estimate(net)
    assert taxes.cas == D(cas)
    assert taxes.cas_optional == (D(cas) == 0)


@pytest.mark.parametrize(
    ("net", "on_income", "difference", "total"),
    [
        ("24299", "2429.90", "0.10", "2430"),  # just below 6 wages: topped up to 2,430
        ("24300", "2430", "0", "2430"),  # at 6 wages
        ("24301", "2430.10", "0", "2430.10"),
        ("10000", "1000", "1430", "2430"),
        ("291599", "29159.90", "0", "29159.90"),  # just below 72 wages
        ("291600", "29160", "0", "29160"),  # at 72 wages
        ("291601", "29160", "0", "29160"),  # capped
        ("1000000", "29160", "0", "29160"),
    ],
)
def test_cass_floor_and_cap_edges(net, on_income, difference, total):
    taxes = estimate(net)
    assert taxes.cass_on_income == D(on_income)
    assert taxes.cass_difference == D(difference)
    assert taxes.cass == D(total)


def test_full_worked_example_between_the_cas_thresholds():
    # Net 78,400: CAS 12,150; CASS 7,840; taxable 78,400 − 12,150 − 7,840 = 58,410; tax 5,841.
    taxes = estimate("78400")
    assert taxes.net_income == D("78400")
    assert (taxes.cas_base, taxes.cas) == (D("48600"), D("12150"))
    assert taxes.cass == D("7840")
    assert taxes.taxable_income == D("58410")
    assert taxes.income_tax == D("5841")
    assert taxes.total == D("25831")
    assert taxes.deadline == date(2027, 5, 25)


def test_worked_example_above_24_wages():
    # Net 150,000: CAS 24,300; CASS 15,000; taxable 110,700; tax 11,070; total 50,370.
    taxes = estimate("150000")
    assert (taxes.cas, taxes.cass, taxes.taxable_income, taxes.income_tax, taxes.total) == (
        D("24300"),
        D("15000"),
        D("110700"),
        D("11070"),
        D("50370"),
    )


def test_worked_example_above_the_cass_cap():
    # Net 400,000: CAS 24,300; CASS 29,160; taxable 346,540; tax 34,654.
    taxes = estimate("400000")
    assert (taxes.cas, taxes.cass, taxes.taxable_income, taxes.income_tax) == (
        D("24300"),
        D("29160"),
        D("346540"),
        D("34654"),
    )


def test_the_cass_difference_is_not_deducted_from_taxable_income():
    # Net 10,000: CASS 1,000 on income + 1,430 difference. Taxable = 10,000 − 0 − 1,000 = 9,000.
    taxes = estimate("10000")
    assert taxes.cas == D("0") and taxes.cas_optional
    assert (taxes.cass_on_income, taxes.cass_difference) == (D("1000"), D("1430"))
    assert taxes.taxable_income == D("9000")
    assert taxes.income_tax == D("900")
    assert taxes.total == D("3330")
    assert "cass_difference" in [flag.code for flag in taxes.flags]  # C1 rule: shown to check


def test_person_with_other_insurance_does_not_get_the_cass_top_up_and_is_told_to_check():
    taxes = estimate("10000", INSURED)
    assert (taxes.cass_on_income, taxes.cass_difference, taxes.cass) == (
        D("1000"),
        D("0"),
        D("1000"),
    )
    assert taxes.income_tax == D("900")
    assert taxes.total == D("1900")
    flag = next(flag for flag in taxes.flags if flag.code == "other_insurance")
    assert "1.430,00" in flag.text_ro and "De verificat" in flag.text_ro
    assert "checked" in flag.text_en
    # Above the floor nothing changes, but the unconfirmed CAS position is still flagged.
    high = estimate("78400", INSURED)
    assert (high.cas, high.cass, high.income_tax) == (D("12150"), D("7840"), D("5841"))
    assert "other_insurance" in [flag.code for flag in high.flags]


def test_loss_year():
    taxes = estimate("-5000")
    assert taxes.net_income == D("-5000")
    assert (taxes.cas, taxes.cass_on_income, taxes.taxable_income, taxes.income_tax) == (
        D("0"),
        D("0"),
        D("0"),
        D("0"),
    )
    assert taxes.cass_difference == D("2430")
    assert taxes.total == D("2430")
    codes = [flag.code for flag in taxes.flags]
    assert "cass_loss_year" in codes  # the notes do not spell out the loss case
    assert taxes.steps[0].label_ro == "Pierdere netă anuală"
    insured = estimate("-5000", INSURED)
    assert insured.total == D("0")


def test_zero_income_year():
    taxes = estimate("0")
    assert (taxes.cas, taxes.income_tax, taxes.cass) == (D("0"), D("0"), D("2430"))


def test_taxable_income_never_goes_below_zero():
    # At exactly 48,600: CAS 12,150 + CASS 4,860 → taxable 31,590.
    assert estimate("48600").taxable_income == D("31590")
    # Losses carried forward (unconfirmed rule): at most 70% of net income, flagged.
    taxes = estimate("60000", carried_losses=D("100000"))
    assert taxes.carried_losses_used == D("42000")
    assert taxes.taxable_income == D("0")  # 60,000 − 42,000 − 12,150 − 6,000 < 0
    assert taxes.income_tax == D("0")
    assert "carried_losses" in [flag.code for flag in taxes.flags]
    small = estimate("60000", carried_losses=D("1000"))
    assert small.carried_losses_used == D("1000")
    assert small.taxable_income == D("40850")


def test_steps_explain_the_arithmetic_in_order():
    taxes = estimate("78400")
    assert [step.key for step in taxes.steps] == [
        "net_income",
        "cas",
        "cass_on_income",
        "taxable_income",
        "income_tax",
        "total",
    ]
    for step in taxes.steps:
        assert step.label and step.label_en and step.how and step.how_en and step.legal_ref
    cas = taxes.steps[1]
    assert "48.600,00" in cas.how_ro and "25%" in cas.how_ro and "12.150,00" in cas.how_ro
    assert "art. 148" in cas.legal_ref
    taxable = taxes.steps[3]
    assert "78.400,00" in taxable.how_ro and "58.410,00" in taxable.how_ro
    assert (
        sum(step.amount for step in taxes.steps if step.key in ("cas", "income_tax")) + (taxes.cass)
        == taxes.total
    )
    low = estimate("10000")
    assert "cass_difference" in [step.key for step in low.steps]


def test_register_flags_are_carried_into_the_estimate():
    records = [
        Record("i", "income", date(2026, 2, 1), D("100000"), "bank", "factura", "F1", "Servicii"),
        Record(
            "l",
            "expense",
            date(2026, 5, 15),
            D("6000"),
            "bank",
            "factura",
            "D1",
            "Laptop",
            category="echipamente_it",
            deductibility="depreciation",
        ),
        Record(
            "h",
            "expense",
            date(2026, 5, 15),
            D("1500"),
            "bank",
            "factura",
            "D2",
            "Abonament",
            category="sanatate_voluntara",
            deductibility="limited",
            cap_key="sanatate",
        ),
    ]
    register = build_fiscal_register(records, PROFILE)
    taxes = estimate_taxes(register, PROFILE)
    codes = [flag.code for flag in taxes.flags]
    for code in ("depreciation_start", "asset_life_default", "eur_rate_missing"):
        assert code in codes
    assert all(flag.text_ro and flag.text_en for flag in taxes.flags)
    # Net = 100,000 − 1,750 depreciation (health subscription not deducted without a rate).
    assert taxes.net_income == D("98250")
    assert taxes.cas == D("24300")
