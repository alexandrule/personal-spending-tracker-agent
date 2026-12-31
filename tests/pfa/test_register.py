"""Registrul-jurnal and Registrul de evidență fiscală, with figures worked out by hand."""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa.register import (
    build_fiscal_register,
    build_journal,
    depreciation_for_year,
    fx_day,
)
from app.pfa.rules import load_rules
from app.pfa.types import Profile, Record

D = Decimal
PROFILE = Profile(tax_year=2026)
VAT_PAYER = Profile(tax_year=2026, vat_payer=True)


def income(rid: str, amount: str, day: date = date(2026, 1, 10), **kwargs) -> Record:
    kwargs.setdefault("payment", "bank")
    return Record(
        id=rid,
        kind="income",
        date=day,
        amount=D(amount),
        doc_type="factura",
        doc_number=f"F{rid}",
        description="Servicii",
        **kwargs,
    )


def expense(rid: str, amount: str, category: str, day: date = date(2026, 3, 5), **kwargs) -> Record:
    kwargs.setdefault("payment", "bank")
    kwargs.setdefault("doc_type", "factura")
    kwargs.setdefault("doc_number", f"D{rid}")
    kwargs.setdefault("description", category)
    return Record(
        id=rid, kind="expense", date=day, amount=D(amount), category=category, **kwargs
    )


def capped(rid: str, amount: str, category: str, cap_key: str, **kwargs) -> Record:
    return expense(rid, amount, category, deductibility="limited", cap_key=cap_key, **kwargs)


# --------------------------------------------------------------------------- journal


def test_journal_columns_order_numbering_and_totals():
    records = [
        expense(
            "b",
            "250.50",
            "combustibil",
            date(2026, 3, 2),
            payment="cash",
            doc_type="bon",
            doc_number="0012",
            description="benzină",
        ),
        income("a", "5000", date(2026, 1, 15), counterparty="Client SRL"),
        income("c", "300", date(2026, 3, 2), payment="cash"),
        expense("d", "1200", "contabilitate", date(2026, 2, 1)),
        income("old", "999", date(2025, 12, 31)),
    ]
    journal = build_journal(records, 2026)
    # OMFP 170/2015, anexa 3, Registrul-jurnal de încasări și plăți (cod 14-1-1/b).
    assert journal.columns == (
        "Nr. crt.",
        "Data operațiunii de încasare/plată",
        "Documentul (fel, număr)",
        "Explicații",
        "Încasări – Numerar",
        "Încasări – Bancă",
        "Plăți – Numerar",
        "Plăți – Bancă",
    )
    assert journal.code == "14-1-1/b"
    assert [row.record_id for row in journal.rows] == ["a", "d", "b", "c"]  # date, then input order
    assert [row.number for row in journal.rows] == [1, 2, 3, 4]
    first = journal.rows[0]
    assert first.as_cells() == (
        1,
        date(2026, 1, 15),
        "Factură Fa",
        "Servicii – Client SRL",
        D("0"),
        D("5000"),
        D("0"),
        D("0"),
    )
    fuel = journal.rows[2]
    assert fuel.document == "Bon fiscal 0012"
    assert (fuel.payments_cash, fuel.payments_bank) == (D("250.50"), D("0"))
    assert journal.totals.receipts_cash == D("300")
    assert journal.totals.receipts_bank == D("5000")
    assert journal.totals.payments_cash == D("250.50")
    assert journal.totals.payments_bank == D("1200")
    assert journal.totals.receipts == D("5300")
    assert [m.month for m in journal.monthly_totals] == [1, 2, 3]
    assert journal.monthly_totals[2].totals.payments_cash == D("250.50")
    assert journal.column_numbers == ("0", "1", "2", "3", "4", "5", "6", "7")
    assert journal.page_label == "Nr. pagină"
    months = journal.rows_by_month()
    assert [month for month, _, _ in months] == [1, 2, 3]
    assert [row.record_id for row in months[2][1]] == ["b", "c"]
    assert months[2][2].receipts_cash == D("300")
    assert journal.month_totals(3).payments_cash == D("250.50")


def test_journal_row_without_a_document_says_so():
    """OMFP 170/2015: each operation is recorded on the basis of a supporting document; a
    record with none is marked, not printed with a made-up label."""
    records = [
        Record("x", "expense", date(2026, 4, 1), D("50"), "cash", None, None, "papetărie"),
        Record("y", "expense", date(2026, 4, 2), D("60"), "cash", "other", None, "diverse"),
    ]
    journal = build_journal(records, 2026)
    assert [row.document for row in journal.rows] == ["Document nespecificat"] * 2
    assert journal.missing_documents == 2


def test_journal_notes_the_foreign_currency_amount_and_keeps_gross_amounts():
    record = expense(
        "x",
        "455.00",
        "software",
        description="GitHub",
        vat_amount=D("79"),
        original_amount=D("100"),
        original_currency="USD",
        fx_rate=D("4.55"),
    )
    row = build_journal([record], 2026).rows[0]
    assert row.explanation == "GitHub (100,00 USD, curs BNR 4,5500)"
    assert row.payments_bank == D("455.00")  # what was paid, VAT included


def test_journal_of_an_empty_year():
    journal = build_journal([], 2026)
    assert journal.rows == ()
    assert journal.totals.receipts == 0 and journal.totals.payments == 0


# --------------------------------------------------------------------------- fiscal register


def test_register_lines_can_be_explained():
    register = build_fiscal_register(
        [income("1", "10000"), expense("2", "1000", "contabilitate")], PROFILE
    )
    assert register.header_line == "Sursa de venit/categorie de venit"
    assert register.columns[1].startswith("Elemente de calcul pentru stabilirea venitului net")
    for line in register.lines:
        assert line.label and line.label_en
        assert line.legal_ref
        assert line.how and line.how_en
        assert isinstance(line.amount, Decimal)
    keys = [line.key for line in register.official_lines]
    assert keys == [
        "income_activity",
        "gross_income",
        "full:contabilitate",
        "deductible_full",
        "deductible_limited",
        "depreciation",
        "total_deductible",
        "net_income",
    ]
    assert register.line("non_deductible").official is False
    assert (register.gross_income, register.total_deductible, register.net_income) == (
        D("10000"),
        D("1000"),
        D("9000"),
    )


def test_protocol_cap_worked_example():
    # Base = 100,000 − 20,000 = 80,000; cap = 2% = 1,600; spent 2,000 → 400 not deductible.
    register = build_fiscal_register(
        [
            income("1", "100000"),
            expense("2", "20000", "contabilitate"),
            capped("3", "2000", "protocol", "protocol"),
        ],
        PROFILE,
    )
    cap = register.cap("protocol")
    assert (cap.base, cap.cap, cap.eligible, cap.deductible, cap.excess) == (
        D("80000"),
        D("1600"),
        D("2000"),
        D("1600"),
        D("400"),
    )
    assert "art. 68 alin. (5) lit. b)" in cap.legal_ref
    assert "80.000,00" in cap.how_ro and "1.600,00" in cap.how_ro
    assert register.deductible_limited == D("1600")
    assert register.total_deductible == D("21600")
    assert register.non_deductible == D("400")
    assert register.line("excess:protocol").amount == D("400")
    assert register.net_income == D("78400")


@pytest.mark.parametrize(
    ("spent", "deductible", "excess"),
    [("1599.99", "1599.99", "0"), ("1600", "1600", "0"), ("1600.01", "1600", "0.01")],
)
def test_protocol_cap_edges(spent, deductible, excess):
    register = build_fiscal_register(
        [
            income("1", "100000"),
            expense("2", "20000", "contabilitate"),
            capped("3", spent, "protocol", "protocol"),
        ],
        PROFILE,
    )
    cap = register.cap("protocol")
    assert (cap.deductible, cap.excess) == (D(deductible), D(excess))


def test_protocol_base_excludes_protocol_but_includes_other_limited_and_depreciation():
    # Other deductible: accountant 10,000 + fuel 50% of 2,000 = 1,000 + laptop 6,000 over 24
    # months from June (7 × 250 = 1,750) = 12,750. Base 87,250 → cap 1,745.
    register = build_fiscal_register(
        [
            income("1", "100000"),
            expense("2", "10000", "contabilitate"),
            expense("3", "2000", "combustibil", deductibility="limited", share=D("0.5")),
            expense("4", "6000", "echipamente_it", date(2026, 5, 15), deductibility="depreciation"),
            capped("5", "3000", "protocol", "protocol"),
        ],
        PROFILE,
    )
    cap = register.cap("protocol")
    assert (cap.base, cap.cap, cap.excess) == (D("87250"), D("1745"), D("1255"))
    assert register.total_deductible == D("14495")
    assert register.net_income == D("85505")
    assert register.non_deductible == D("2255")  # 1,000 fuel + 1,255 protocol


def test_protocol_base_cannot_be_negative():
    register = build_fiscal_register(
        [
            income("1", "1000"),
            expense("2", "5000", "contabilitate"),
            capped("3", "300", "protocol", "protocol"),
        ],
        PROFILE,
    )
    cap = register.cap("protocol")
    assert (cap.base, cap.cap, cap.deductible, cap.excess) == (D("0"), D("0"), D("0"), D("300"))


@pytest.mark.parametrize(
    ("category", "cap_key", "limit"),
    [
        ("sanatate_voluntara", "sanatate", "2000"),  # 400 euro × 5
        ("pensie_facultativa", "pensie_facultativa", "2000"),  # 400 euro × 5
        ("pensie_ocupationala", "pensie_ocupationala", "2000"),  # 400 euro × 5
        ("pepp", "pepp", "2000"),  # 400 euro × 5, payments from 1 March 2026
        ("etf", "etf", "2000"),  # 400 euro × 5
        ("abonament_sportiv", "abonament_sportiv", "500"),  # 100 euro × 5
        ("cotizatii_profesionale", "cotizatii_profesionale", "20000"),  # 4,000 euro × 5
    ],
)
def test_euro_caps_edges(category, cap_key, limit):
    """Cod fiscal art. 68 alin. (5) lit. g), g¹), g²), h), l), s), t); the euro amounts are
    converted at the annual average BNR rate (Norme, Titlul IV, pct. 7 alin. (6))."""
    limit_d = D(limit)
    for spent in (limit_d - D("0.01"), limit_d, limit_d + D("0.01")):
        register = build_fiscal_register(
            [income("1", "100000"), capped("2", str(spent), category, cap_key)],
            PROFILE,
            eur_rate=D("5"),
        )
        cap = register.cap(cap_key)
        assert cap.cap == limit_d
        assert cap.deductible == min(spent, limit_d)
        assert cap.excess == max(spent - limit_d, D("0"))
        assert cap.pending == D("0")
        assert register.net_income == D("100000") - min(spent, limit_d)
        assert not register.flags  # the conversion rule is confirmed: nothing to check


def test_euro_cap_without_a_rate_is_shown_as_not_yet_computable():
    """The annual average rate for 2026 is not published: the cap cannot be computed. The
    amount is neither deducted nor counted as non-deductible: it waits, and says so."""
    register = build_fiscal_register(
        [income("1", "100000"), capped("2", "1500", "sanatate_voluntara", "sanatate")], PROFILE
    )
    cap = register.cap("sanatate")
    assert (cap.cap, cap.deductible, cap.excess, cap.pending) == (
        None,
        D("0"),
        D("0"),
        D("1500"),
    )
    assert cap.needs_review
    assert "nu se poate calcula" in cap.how_ro and "cannot be computed" in cap.how_en
    assert register.pending_caps == D("1500")
    assert register.non_deductible == D("0")
    assert register.line("pending:sanatate").amount == D("1500")
    flag = next(flag for flag in register.flags if flag.code == "eur_rate_missing")
    assert "nu se pot calcula" in flag.text_ro and "cannot be computed" in flag.text_en
    assert "pct. 7 alin. (6)" in flag.legal_ref
    assert register.net_income == D("100000")


def test_the_owner_can_supply_the_annual_average_rate_by_configuration(monkeypatch):
    records = [income("1", "100000"), capped("2", "2500", "sanatate_voluntara", "sanatate")]
    monkeypatch.setenv("PFA_EUR_AVERAGE_RATE_2026", "5,0")
    assert load_rules(2026).annual_eur_rate() == D("5.0")
    cap = build_fiscal_register(records, PROFILE).cap("sanatate")
    assert (cap.cap, cap.deductible, cap.excess, cap.pending) == (
        D("2000"),
        D("2000"),
        D("500"),
        D("0"),
    )
    # A value that is not a positive number is ignored, never used as zero.
    monkeypatch.setenv("PFA_EUR_AVERAGE_RATE_2026", "abc")
    assert load_rules(2026).annual_eur_rate() is None
    assert build_fiscal_register(records, PROFILE).cap("sanatate").pending == D("2500")


@pytest.mark.parametrize(
    ("spent", "deductible", "excess"),
    [("4999.99", "4999.99", "0"), ("5000", "5000", "0"), ("5000.01", "5000", "0.01")],
)
def test_mandatory_professional_contribution_is_capped_at_5_percent_of_gross(
    spent, deductible, excess
):
    register = build_fiscal_register(
        [
            income("1", "100000"),
            capped("2", spent, "contributie_profesionala", "contributie_profesionala"),
        ],
        PROFILE,
    )
    cap = register.cap("contributie_profesionala")
    assert (cap.cap, cap.deductible, cap.excess) == (D("5000"), D(deductible), D(excess))


def test_social_expenses_are_capped_at_5_percent_of_salaries():
    register = build_fiscal_register(
        [
            income("1", "100000"),
            expense("2", "10000", "salarii"),
            capped("3", "800", "cheltuieli_sociale", "cheltuieli_sociale"),
        ],
        PROFILE,
    )
    cap = register.cap("cheltuieli_sociale")
    assert (cap.cap, cap.deductible, cap.excess) == (D("500"), D("500"), D("300"))
    assert register.net_income == D("89500")


def test_pepp_is_capped_from_1_march_2026_and_sponsorship_is_not_deducted():
    """Cod fiscal art. 68 alin. (5) lit. g²) (PEPP, 400 euro, payments from 1 March 2026:
    OUG 8/2026 art. 10 alin. (10)); art. 68 alin. (7) lit. k³) (sponsorship, mecenat)."""
    register = build_fiscal_register(
        [
            income("1", "100000"),
            capped("2", "1000", "pepp", "pepp", day=date(2026, 2, 28)),
            capped("5", "2500", "pepp", "pepp", day=date(2026, 3, 1)),
            capped("3", "2000", "sponsorizare", "sponsorizare"),
            capped("4", "50", "ceva", "plafon_inexistent"),
        ],
        PROFILE,
        eur_rate=D("5"),
    )
    pepp = register.cap("pepp")
    assert (pepp.eligible, pepp.cap, pepp.deductible, pepp.excess) == (
        D("2500"),
        D("2000"),
        D("2000"),
        D("500"),
    )
    assert "g²" in pepp.legal_ref
    sponsorship = register.cap("sponsorizare")
    assert (sponsorship.deductible, sponsorship.excess) == (D("0"), D("2000"))
    assert "art. 68 alin. (7) lit. k³)" in sponsorship.legal_ref
    assert not sponsorship.needs_review
    assert register.total_deductible == D("2000")
    assert register.non_deductible == D("1000") + D("500") + D("2000") + D("50")
    codes = [flag.code for flag in register.flags]
    assert codes == ["cap_unknown:plafon_inexistent", "cap_too_early:pepp"]


def test_private_scholarships_are_deductible_within_5_percent_of_the_base():
    """Cod fiscal art. 68 alin. (5) lit. a): private scholarships within 5% of the base of
    alin. (6): total income − deductible expenses other than scholarships and protocol."""
    register = build_fiscal_register(
        [
            income("1", "100000"),
            expense("2", "10000", "contabilitate"),
            capped("3", "6000", "burse_private", "burse_private"),
            capped("4", "3000", "protocol", "protocol"),
        ],
        PROFILE,
    )
    grants = register.cap("burse_private")
    # Base = 100,000 − 10,000 = 90,000 (neither the scholarships nor the protocol reduce it).
    assert (grants.base, grants.cap, grants.deductible, grants.excess) == (
        D("90000"),
        D("4500"),
        D("4500"),
        D("1500"),
    )
    assert "art. 68 alin. (5) lit. a)" in grants.legal_ref
    protocol = register.cap("protocol")
    assert (protocol.base, protocol.cap, protocol.deductible) == (
        D("90000"),
        D("1800"),
        D("1800"),
    )
    assert "alin. (6)" in protocol.legal_ref
    assert register.net_income == D("100000") - D("10000") - D("4500") - D("1800")


def test_fuel_half_and_personal_spending():
    register = build_fiscal_register(
        [
            income("1", "10000"),
            expense("2", "400", "combustibil", deductibility="limited", share=D("0.5")),
            expense("3", "300", "alimente", deductibility="none", share=D("0")),
            expense("4", "150", "amenzi", deductibility="none", share=D("0")),
        ],
        PROFILE,
    )
    assert register.line("limited:combustibil").amount == D("200")
    assert "art. 68 alin. (7) lit. k)" in register.line("limited:combustibil").legal_ref
    assert register.line("non_deductible:combustibil").amount == D("200")
    assert register.line("non_deductible:alimente").amount == D("300")
    assert register.total_deductible == D("200")
    assert register.non_deductible == D("650")
    assert register.net_income == D("9800")


def test_loss_year():
    register = build_fiscal_register(
        [income("1", "10000"), expense("2", "15000", "contabilitate")], PROFILE
    )
    assert register.is_loss
    assert register.net_income == D("-5000")
    assert register.net_loss == D("5000")
    line = register.lines[-1]
    assert (line.key, line.label_ro, line.amount) == ("net_loss", "Pierdere netă anuală", D("5000"))


def test_only_the_tax_year_counts():
    register = build_fiscal_register(
        [
            income("1", "10000"),
            income("2", "7000", date(2025, 12, 30)),
            expense("3", "500", "contabilitate", date(2027, 1, 2)),
        ],
        PROFILE,
    )
    assert (register.gross_income, register.total_deductible) == (D("10000"), D("0"))


def test_depreciation_starts_the_month_after_and_adds_up_exactly():
    # 6,000 lei over 24 months = 250 a month; bought 15 May 2026 → June 2026 … May 2028.
    put = date(2026, 5, 15)
    assert depreciation_for_year(D("6000"), put, 24, 2025) == (0, D("0"), D("0"))
    assert depreciation_for_year(D("6000"), put, 24, 2026) == (7, D("1750"), D("0"))
    assert depreciation_for_year(D("6000"), put, 24, 2027) == (12, D("3000"), D("0"))
    assert depreciation_for_year(D("6000"), put, 24, 2028) == (5, D("1250"), D("0"))
    assert depreciation_for_year(D("6000"), put, 24, 2029) == (0, D("0"), D("0"))
    # December purchase: nothing in the purchase year.
    assert depreciation_for_year(D("6000"), date(2026, 12, 3), 24, 2026)[0] == 0
    assert depreciation_for_year(D("6000"), date(2026, 12, 3), 24, 2027) == (12, D("3000"), D("0"))
    # Amounts that do not divide evenly still add up to the value.
    total = sum(depreciation_for_year(D("5999.99"), put, 36, year)[1] for year in range(2026, 2031))
    assert total == D("5999.99")


def test_depreciation_in_the_register_mid_year():
    register = build_fiscal_register(
        [
            income("1", "50000"),
            expense(
                "lap",
                "6000",
                "echipamente_it",
                date(2026, 5, 15),
                deductibility="depreciation",
                description="Laptop",
            ),
        ],
        PROFILE,
    )
    asset = register.assets[0]
    assert (asset.life_months, asset.months_in_year, asset.monthly, asset.charge) == (
        24,
        7,
        D("250"),
        D("1750"),
    )
    assert asset.first_month == date(2026, 6, 1)
    assert register.depreciation == D("1750")
    assert register.total_deductible == D("1750")  # the 6,000 purchase itself is not deducted
    assert register.non_deductible == D("0")
    assert register.line("asset_cost").amount == D("6000")
    assert register.line("asset:lap").needs_review
    codes = [flag.code for flag in register.flags]
    assert "depreciation_start" in codes  # start rule is unconfirmed in the notes
    assert "asset_life_default" in codes  # the life is the taxpayer's choice


def test_asset_bought_in_an_earlier_year_keeps_being_depreciated():
    # 3,000 lei bought 10 Nov 2025 (old 2,500 threshold), 24 months from Dec 2025: 125 a month.
    register = build_fiscal_register(
        [
            income("1", "50000"),
            expense(
                "old", "3000", "echipamente_it", date(2025, 11, 10), deductibility="depreciation"
            ),
        ],
        PROFILE,
    )
    assert register.depreciation == D("1500")
    assert register.line("asset_cost") is None  # not paid in 2026


def test_chosen_life_and_business_share_of_an_asset():
    records = [
        income("1", "50000"),
        expense(
            "lap",
            "6000",
            "echipamente_it",
            date(2026, 5, 15),
            deductibility="depreciation",
            share=D("0.5"),
        ),
    ]
    register = build_fiscal_register(records, PROFILE, asset_lives={"lap": 4})
    asset = register.assets[0]
    # 6,000 / 48 = 125 a month × 7 months = 875; half for the business = 437.50.
    assert (asset.life_months, asset.charge, asset.not_deductible) == (
        48,
        D("437.50"),
        D("437.50"),
    )
    assert "asset_life_default" not in [flag.code for flag in register.flags]
    out_of_range = build_fiscal_register(records, PROFILE, asset_lives={"lap": 7})
    assert "asset_life_range:lap" in [flag.code for flag in out_of_range.flags]


def test_car_depreciation_is_capped_at_1500_a_month():
    # 120,000 lei over 4 years = 2,500 a month; bought 20 March → April–December = 9 months.
    register = build_fiscal_register(
        [
            income("1", "200000"),
            expense("car", "120000", "autoturism", date(2026, 3, 20), deductibility="depreciation"),
        ],
        PROFILE,
    )
    asset = register.assets[0]
    assert (asset.months_in_year, asset.charge, asset.not_deductible) == (9, D("13500"), D("9000"))
    assert "art. 28 alin. (14)" in asset.legal_ref
    assert register.line("excess:depreciation").amount == D("9000")
    # A cheaper car stays under the cap: 60,000 / 48 = 1,250 a month.
    cheap = build_fiscal_register(
        [expense("car", "60000", "autoturism", date(2026, 3, 20), deductibility="depreciation")],
        PROFILE,
    )
    assert cheap.assets[0].charge == D("11250")


def test_unknown_asset_class_is_flagged_not_guessed():
    register = build_fiscal_register(
        [expense("m", "9000", "utilaj_necunoscut", deductibility="depreciation")], PROFILE
    )
    assert register.depreciation == D("0")
    assert "asset_life_missing:m" in [flag.code for flag in register.flags]


def test_expensed_item_at_the_threshold_is_flagged():
    register = build_fiscal_register(
        [income("1", "50000"), expense("lap", "5000", "echipamente_it")], PROFILE
    )
    assert "possible_fixed_asset" in [flag.code for flag in register.flags]
    below = build_fiscal_register(
        [income("1", "50000"), expense("lap", "4999.99", "echipamente_it")], PROFILE
    )
    assert "possible_fixed_asset" not in [flag.code for flag in below.flags]


def test_vat_payer_is_net_of_vat_and_non_payer_is_gross():
    records = [
        income("1", "12100", vat_amount=D("2100")),
        expense("2", "1210", "software", vat_amount=D("210")),
    ]
    payer = build_fiscal_register(records, VAT_PAYER)
    assert (payer.gross_income, payer.total_deductible, payer.net_income) == (
        D("10000"),
        D("1000"),
        D("9000"),
    )
    assert payer.vat_payer
    non_payer = build_fiscal_register(records, PROFILE)
    assert (non_payer.gross_income, non_payer.total_deductible, non_payer.net_income) == (
        D("12100"),
        D("1210"),
        D("10890"),
    )
    # The journal shows what was actually received and paid in both cases.
    assert build_journal(records, 2026).totals.receipts_bank == D("12100")


def test_vat_payer_with_unknown_vat_is_flagged():
    register = build_fiscal_register(
        [income("1", "12100"), expense("2", "1210", "software")], VAT_PAYER
    )
    assert register.gross_income == D("12100")
    flag = next(flag for flag in register.flags if flag.code == "vat_unknown")
    assert "2 înregistrări" in flag.text_ro


def test_flagged_rules_are_listed_with_the_deductible_amount_that_depends_on_them():
    register = build_fiscal_register(
        [
            income("1", "10000"),
            expense("2", "100", "contabilitate"),
            expense("3", "100", "software"),
            expense("4", "700", "alte_cheltuieli"),
            expense("6", "300", "alte_cheltuieli", day=date(2026, 5, 1)),
        ],
        PROFILE,
    )
    # Confirmed categories (art. 68 alin. (4); Norme pct. 7 alin. (5)) are not listed.
    assert not register.line("full:contabilitate").needs_review
    assert not register.line("full:software").needs_review
    assert [(item.key, item.amount) for item in register.review_amounts] == [
        ("full:alte_cheltuieli", D("1000"))
    ]
    item = register.review_amounts[0]
    assert item.label_ro == "Alte cheltuieli pentru activitate"
    assert "art. 68 alin. (4)" in item.legal_ref and item.why_ro and item.why_en
    flag = next(flag for flag in register.flags if flag.code == "unconfirmed_categories")
    assert "Alte cheltuieli pentru activitate" in flag.text_ro
    assert "Servicii de contabilitate" not in flag.text_ro


def test_review_amounts_include_assets_with_an_assumed_life():
    register = build_fiscal_register(
        [
            income("1", "100000"),
            expense("5", "6500", "echipamente_it", deductibility="depreciation"),
            expense(
                "6",
                "7200",
                "echipamente_it",
                deductibility="depreciation",
                useful_life_years=3,
                put_into_use=date(2026, 3, 20),
            ),
        ],
        PROFILE,
    )
    keys = {item.key: item for item in register.review_amounts}
    assert keys["asset:5"].amount > 0 and "presupusă" in keys["asset:5"].why_ro
    codes = [flag.code for flag in register.flags]
    assert "asset_life_default" in codes and "depreciation_start" in codes
    # With a stated life and commissioning date only the unverified catalogue remains.
    stated = build_fiscal_register(
        [
            income("1", "100000"),
            expense(
                "6",
                "7200",
                "echipamente_it",
                deductibility="depreciation",
                useful_life_years=3,
                put_into_use=date(2026, 3, 20),
            ),
        ],
        PROFILE,
    )
    codes = [flag.code for flag in stated.flags]
    assert "asset_life_default" not in codes and "depreciation_start" not in codes
    # 7,200 / 36 months = 200 a month, from April (the month after commissioning): 9 months.
    assert stated.depreciation == D("1800")


def test_foreign_currency_uses_the_rate_of_the_day_before_the_operation():
    """OMFP 170/2015 cap. II pct. 18: the BNR rate of the last banking day before the
    operation (the rate lookup returns the rate published on or before the day it is given)."""
    assert fx_day(date(2026, 3, 9)) == date(2026, 3, 8)
    assert fx_day(date(2026, 1, 1)) == date(2025, 12, 31)
    rules = load_rules(2026)
    assert rules.fx_rate_day == "previous_banking_day"
    assert "pct. 18" in rules.fx_info.legal_ref and rules.fx_info.confirmed


def test_registers_are_kept_5_years_from_1_july_of_the_following_year():
    """OMFP 170/2015 cap. IV pct. 1¹ (added by OMF 1447/2023 art. II)."""
    rules = load_rules(2026)
    assert rules.retention_years == 5
    assert rules.retention_until() == date(2032, 7, 1)
    assert rules.retention_until(2024) == date(2030, 7, 1)
    assert "1447/2023" in rules.retention.legal_ref and rules.retention.confirmed
    assert "5 ani" in build_journal([], 2026).note_ro


def test_rounding_to_bani_half_up():
    register = build_fiscal_register(
        [
            income("1", "1000"),
            expense("2", "33.33", "combustibil", deductibility="limited", share=D("0.5")),
        ],
        PROFILE,
    )
    # 33.33 × 0.5 = 16.665 → 16.67 deductible; the rest, 16.665 → 16.67 (each rounded half up).
    assert register.line("limited:combustibil").amount == D("16.67")


# ------------------------------------------------- round 2 of the scoring findings


def test_owner_withdrawal_and_personal_payment_are_in_the_journal_but_never_deducted():
    """OMFP 170/2015 cap. V: the journal records every payment made from the activity's
    cash or bank account, also those that are not expenses; OMFP 3254/2017 art. 5 alin. (4):
    they do not enter the fiscal register; Cod fiscal art. 68 alin. (7) lit. a)."""
    records = [
        income("1", "10000"),
        expense("2", "500", "in_afara_cheltuielilor", deductibility="none", payment="cash"),
        expense("3", "80", "alimente", deductibility="none"),
        expense("4", "300", "software", deductibility="full"),
    ]
    journal = build_journal(records, 2026)
    paid = {row.record_id: (row.payments_cash, row.payments_bank) for row in journal.rows}
    assert paid["2"] == (D("500.00"), D("0"))
    assert paid["3"] == (D("0"), D("80.00"))
    fiscal = build_fiscal_register(records, PROFILE)
    assert fiscal.total_deductible == D("300.00")
    assert fiscal.non_deductible == D("580.00")
    assert fiscal.net_income == D("9700.00")


def test_mandatory_professional_contribution_is_capped_at_five_percent_of_gross_income():
    """Cod fiscal art. 68 alin. (5) lit. q): 5% of gross income, a different limit from the
    4,000 euro of lit. p) for voluntary association dues."""
    records = [
        income("1", "10000"),
        capped("2", "800", "contributie_profesionala", "contributie_profesionala"),
    ]
    fiscal = build_fiscal_register(records, PROFILE)
    cap = next(c for c in fiscal.caps if c.key == "contributie_profesionala")
    assert cap.cap == D("500.00")  # 5% × 10,000
    assert (cap.deductible, cap.excess) == (D("500.00"), D("300.00"))
    assert "art. 68 alin. (5) lit. q)" in cap.legal_ref


def test_vat_payer_expense_enters_net_of_the_vat_taken_out_of_the_amount():
    """OMFP 3254/2017 art. 5 alin. (6): deducted VAT is not an expense. 121 lei "cu TVA"
    at the standard rate (Cod fiscal art. 291 alin. (1)) is an expense of 100 lei."""
    invoiced = income("1", "12100", vat_amount=D("2100.00"))
    records = [
        invoiced,
        expense("2", "121", "software", deductibility="full", vat_amount=D("21.00")),
    ]
    fiscal = build_fiscal_register(records, VAT_PAYER)
    assert fiscal.gross_income == D("10000.00")
    assert fiscal.total_deductible == D("100.00")
    assert not [flag for flag in fiscal.flags if flag.code == "vat_unknown"]
    # Without the VAT the amount stays whole and the register says so.
    unknown = [invoiced, expense("2", "121", "software", deductibility="full")]
    flags = build_fiscal_register(unknown, VAT_PAYER).flags
    assert [flag for flag in flags if flag.code == "vat_unknown"]
