"""The two registers of a PFA taxed on real income, and the tax estimate.

- ``build_journal``: Registrul-jurnal de încasări și plăți (cod 14-1-1/b).
- ``build_fiscal_register``: Registrul de evidență fiscală, with every intermediate
  figure kept so each number can be explained.
- ``estimate_taxes``: CAS, CASS and income tax, as explainable steps.

Every rate, threshold, cap and label comes from the rule data of the tax year
(``app/pfa/rules``). Rounding is defined once, in ``app/pfa/rules_money``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.pfa.rules import Cap, Rules, Sourced, available_years, load_rules
from app.pfa.rules_money import ZERO, fmt_percent, fmt_ro, round_lei
from app.pfa.types import Profile, Record

ONE = Decimal(1)

DOC_LABELS_RO = {
    "factura": "Factură",
    "bon": "Bon fiscal",
    "chitanta": "Chitanță",
    "extras": "Extras de cont",
    "contract": "Contract",
    "other": "Document",
    "": "Document",
}


# --------------------------------------------------------------------------- shared


@dataclass(frozen=True)
class Flag:
    """Something the user or the accountant must check ("de verificat")."""

    code: str
    text_ro: str
    text_en: str
    legal_ref: str = ""

    @property
    def text(self) -> str:
        return self.text_ro


class _Flags:
    def __init__(self) -> None:
        self._items: dict[str, Flag] = {}

    def add(self, code: str, text_ro: str, text_en: str, legal_ref: str = "") -> None:
        self._items.setdefault(code, Flag(code, text_ro, text_en, legal_ref))

    def add_rule(self, code: str, rule: Sourced) -> None:
        self.add(code, rule.note_ro, rule.note_en, rule.legal_ref)

    def extend(self, flags: Sequence[Flag]) -> None:
        for flag in flags:
            self._items.setdefault(flag.code, flag)

    def as_tuple(self) -> tuple[Flag, ...]:
        return tuple(self._items.values())


# --------------------------------------------------------------------------- journal


@dataclass(frozen=True)
class JournalTotals:
    receipts_cash: Decimal = ZERO
    receipts_bank: Decimal = ZERO
    payments_cash: Decimal = ZERO
    payments_bank: Decimal = ZERO

    @property
    def receipts(self) -> Decimal:
        return self.receipts_cash + self.receipts_bank

    @property
    def payments(self) -> Decimal:
        return self.payments_cash + self.payments_bank

    def as_cells(self) -> tuple[Decimal, Decimal, Decimal, Decimal]:
        return (self.receipts_cash, self.receipts_bank, self.payments_cash, self.payments_bank)


@dataclass(frozen=True)
class JournalRow:
    number: int  # Nr. crt.
    date: date  # Data
    document: str  # Documentul (fel, număr)
    explanation: str  # Felul operațiunii (explicații)
    receipts_cash: Decimal  # Încasări – Numerar
    receipts_bank: Decimal  # Încasări – Bancă
    payments_cash: Decimal  # Plăți – Numerar
    payments_bank: Decimal  # Plăți – Bancă
    record_id: str = ""

    @property
    def nr(self) -> int:
        return self.number

    def as_cells(self) -> tuple:
        """The eight official cells, in order."""
        return (
            self.number,
            self.date,
            self.document,
            self.explanation,
            self.receipts_cash,
            self.receipts_bank,
            self.payments_cash,
            self.payments_bank,
        )


@dataclass(frozen=True)
class MonthTotals:
    month: int
    totals: JournalTotals


@dataclass(frozen=True)
class Journal:
    """Registrul-jurnal de încasări și plăți for one year."""

    year: int
    title: str
    code: str
    columns: tuple[str, ...]
    rows: tuple[JournalRow, ...]
    totals: JournalTotals
    monthly_totals: tuple[MonthTotals, ...]
    legal_ref: str = ""
    note_ro: str = ""
    note_en: str = ""


def _layout_rules(year: int) -> Rules:
    """Rules used for form layout only; the layout does not change money."""
    years = available_years()
    return load_rules(year if year in years else max(years))


def _document(record: Record) -> str:
    kind = (record.doc_type or "").strip()
    label = DOC_LABELS_RO.get(kind.lower(), kind)
    number = (record.doc_number or "").strip()
    return f"{label} {number}".strip() if number else label


def _explanation(record: Record) -> str:
    text = (record.description or "").strip()
    if record.counterparty and record.counterparty.strip().lower() not in text.lower():
        text = f"{text} – {record.counterparty.strip()}" if text else record.counterparty.strip()
    currency = (record.original_currency or "").upper()
    if record.original_amount is not None and currency and currency not in ("RON", "LEI"):
        note = f"{fmt_ro(record.original_amount)} {currency}"
        if record.fx_rate is not None:
            note += f", curs BNR {fmt_ro(record.fx_rate, 4)}"
        text = f"{text} ({note})" if text else note
    return text


def _add(totals: JournalTotals, row: JournalRow) -> JournalTotals:
    return JournalTotals(
        totals.receipts_cash + row.receipts_cash,
        totals.receipts_bank + row.receipts_bank,
        totals.payments_cash + row.payments_cash,
        totals.payments_bank + row.payments_bank,
    )


def build_journal(records: Sequence[Record], year: int) -> Journal:
    """All receipts and payments of the year, in date order, with running numbers and totals.

    Amounts are the sums actually received or paid (VAT included), also for items that
    are not income or deductible expenses.
    """
    rules = _layout_rules(year)
    layout = rules.raw["journal"]
    ordered = sorted(
        (item for item in enumerate(records) if item[1].date.year == year),
        key=lambda item: (item[1].date, item[0]),
    )
    rows: list[JournalRow] = []
    totals = JournalTotals()
    by_month: dict[int, JournalTotals] = {}
    for number, (_, record) in enumerate(ordered, start=1):
        amount = round_lei(record.amount)
        income = record.kind == "income"
        cash = record.payment == "cash"
        row = JournalRow(
            number=number,
            date=record.date,
            document=_document(record),
            explanation=_explanation(record),
            receipts_cash=amount if income and cash else ZERO,
            receipts_bank=amount if income and not cash else ZERO,
            payments_cash=amount if not income and cash else ZERO,
            payments_bank=amount if not income and not cash else ZERO,
            record_id=record.id,
        )
        rows.append(row)
        totals = _add(totals, row)
        by_month[record.date.month] = _add(by_month.get(record.date.month, JournalTotals()), row)
    return Journal(
        year=year,
        title=layout["title_ro"],
        code=layout["code"],
        columns=rules.journal_columns,
        rows=tuple(rows),
        totals=totals,
        monthly_totals=tuple(MonthTotals(m, by_month[m]) for m in sorted(by_month)),
        legal_ref=layout["legal_ref"],
        note_ro=layout.get("note_ro", ""),
        note_en=layout.get("note_en", ""),
    )


# --------------------------------------------------------------------------- fiscal register


@dataclass(frozen=True)
class RegisterLine:
    """One figure of the fiscal register, with where it comes from and how it was computed."""

    key: str
    section: str  # income, full, limited, depreciation, total, non_deductible, result
    label_ro: str
    label_en: str
    amount: Decimal
    legal_ref: str
    how_ro: str
    how_en: str
    confidence: str = "C2"
    needs_review: bool = False
    official: bool = True  # False: shown for information, not entered in the register
    is_total: bool = False

    @property
    def label(self) -> str:
        return self.label_ro

    @property
    def how(self) -> str:
        return self.how_ro


@dataclass(frozen=True)
class CapResult:
    """One yearly cap: what was spent, the limit, what is deducted and what is not."""

    key: str
    label_ro: str
    label_en: str
    eligible: Decimal
    cap: Decimal | None  # None: the limit could not be computed
    deductible: Decimal
    excess: Decimal  # non-deductible part
    legal_ref: str
    how_ro: str
    how_en: str
    confidence: str
    needs_review: bool = False
    base: Decimal | None = None


@dataclass(frozen=True)
class AssetCharge:
    """Depreciation of one fixed asset in the register year."""

    record_id: str
    description: str
    put_into_use: date
    entry_value: Decimal
    life_months: int
    first_month: date  # first month with a depreciation charge
    months_in_year: int
    monthly: Decimal
    share: Decimal
    charge: Decimal  # deductible charge of the year
    not_deductible: Decimal  # part over the monthly cap or outside the business share
    legal_ref: str
    how_ro: str
    how_en: str
    needs_review: bool = True


@dataclass(frozen=True)
class FiscalRegister:
    """Registrul de evidență fiscală for one year."""

    year: int
    title: str
    header_line: str
    source_of_income: str
    columns: tuple[str, ...]
    vat_payer: bool
    gross_income: Decimal
    deductible_full: Decimal
    deductible_limited: Decimal
    depreciation: Decimal
    total_deductible: Decimal
    non_deductible: Decimal
    net_income: Decimal  # gross income − deductible expenses; negative in a loss year
    net_loss: Decimal  # the loss as a positive figure, else 0
    lines: tuple[RegisterLine, ...]
    caps: tuple[CapResult, ...]
    assets: tuple[AssetCharge, ...]
    flags: tuple[Flag, ...]
    note_ro: str = ""
    note_en: str = ""

    @property
    def is_loss(self) -> bool:
        return self.net_income < 0

    @property
    def official_lines(self) -> tuple[RegisterLine, ...]:
        return tuple(line for line in self.lines if line.official)

    def line(self, key: str) -> RegisterLine | None:
        return next((item for item in self.lines if item.key == key), None)

    def cap(self, key: str) -> CapResult | None:
        return next((item for item in self.caps if item.key == key), None)


def depreciation_for_year(
    value: Decimal,
    put_into_use: date,
    life_months: int,
    year: int,
    monthly_cap: Decimal | None = None,
) -> tuple[int, Decimal, Decimal]:
    """Straight-line depreciation charged in ``year``.

    Returns (months charged in the year, charge, part over the monthly cap). The first
    charge is in the month after the asset is put into use. Charges are differences of
    the rounded cumulative amount, so the charges of all years add up to ``value`` exactly.
    """
    if life_months <= 0:
        raise ValueError("life_months must be positive")
    start = put_into_use.year * 12 + put_into_use.month  # index of the month after
    before = min(max(year * 12 - start, 0), life_months)
    after = min(max(year * 12 + 12 - start, 0), life_months)
    months = after - before
    if months == 0:
        return 0, ZERO, ZERO
    full = round_lei(value * after / life_months) - round_lei(value * before / life_months)
    if monthly_cap is not None and value / life_months > monthly_cap:
        capped = round_lei(monthly_cap * months)
        return months, capped, full - capped
    return months, full, ZERO


def _label(rules: Rules, key: str) -> tuple[str, str]:
    category = rules.categories.get(key)
    if category is not None:
        return category.label_ro, category.label_en
    return (key or "Alte cheltuieli"), (key or "Other expenses")


def build_fiscal_register(
    records: Sequence[Record],
    profile: Profile,
    *,
    eur_rate: Decimal | None = None,
    asset_lives: Mapping[str, int] | None = None,
) -> FiscalRegister:
    """Net annual income (or loss) of ``profile.tax_year`` from the filed records.

    ``records`` may hold other years too: fixed assets bought earlier keep being
    depreciated. ``eur_rate`` is the lei value of one euro for the caps set in euro
    (it overrides the rate in the rule data); ``asset_lives`` gives the useful life in
    years chosen for an asset, by record id.
    """
    rules = load_rules(profile.tax_year)
    year = rules.tax_year
    flags = _Flags()
    vat_unknown = 0

    def basis(record: Record) -> Decimal:
        nonlocal vat_unknown
        if not profile.vat_payer:
            return record.amount
        if record.vat_amount is None:
            vat_unknown += 1
            return record.amount
        return record.amount - record.vat_amount

    in_year = [r for r in records if r.date.year == year]
    lines: list[RegisterLine] = []
    net_note_ro = " (fără TVA)" if profile.vat_payer else ""
    net_note_en = " (net of VAT)" if profile.vat_payer else ""

    # ---- income
    income_records = [r for r in in_year if r.kind == "income"]
    gross = round_lei(sum((basis(r) for r in income_records), ZERO))
    row = rules.row("income_activity")
    lines.append(
        RegisterLine(
            "income_activity",
            "income",
            row["ro"],
            row["en"],
            gross,
            row["legal_ref"],
            f"Suma încasărilor din {year}{net_note_ro}; înregistrări: {len(income_records)}.",
            f"Sum of the receipts in {year}{net_note_en}; records: {len(income_records)}.",
        )
    )
    row = rules.row("gross_income")
    lines.append(
        RegisterLine(
            "gross_income",
            "total",
            row["ro"],
            row["en"],
            gross,
            row["legal_ref"],
            "Suma veniturilor de mai sus.",
            "Sum of the income lines above.",
            is_total=True,
        )
    )

    # ---- expenses, grouped
    expenses = [r for r in in_year if r.kind == "expense"]
    full_by_cat: dict[str, Decimal] = {}
    share_limited: dict[str, Decimal] = {}
    capped: dict[str, Decimal] = {}
    non_ded: dict[str, Decimal] = {}  # label key -> amount
    unconfirmed_labels: list[str] = []
    asset_cost = ZERO
    threshold = rules.fixed_asset_threshold

    def note_category(key: str) -> None:
        category = rules.categories.get(key)
        review = category is not None and category.needs_review
        if review and category.label_ro not in unconfirmed_labels:
            unconfirmed_labels.append(category.label_ro)

    for record in expenses:
        amount = basis(record)
        share = min(max(record.share, ZERO), ONE)
        category = rules.categories.get(record.category)
        if record.deductibility == "depreciation":
            asset_cost += amount
            continue
        if record.deductibility == "none":
            non_ded[record.category] = non_ded.get(record.category, ZERO) + amount
            continue
        deductible = amount * share
        if deductible < amount:
            non_ded[record.category] = non_ded.get(record.category, ZERO) + amount - deductible
        if record.deductibility == "limited" and record.cap_key:
            capped[record.cap_key] = capped.get(record.cap_key, ZERO) + deductible
        elif record.deductibility == "limited":
            share_limited[record.category] = share_limited.get(record.category, ZERO) + deductible
        else:
            full_by_cat[record.category] = full_by_cat.get(record.category, ZERO) + deductible
        if deductible > 0:
            note_category(record.category)
        if category is not None and category.asset_class and amount >= threshold:
            flags.add(
                "possible_fixed_asset",
                f"Un bun de cel puțin {fmt_ro(threshold)} lei a fost trecut direct pe cheltuieli; "
                "de la acest prag este mijloc fix și se amortizează. De verificat.",
                f"An item of at least {fmt_ro(threshold)} lei was expensed directly; from this "
                "threshold it is a fixed asset and is depreciated. To be checked.",
                rules.fixed_asset_info.legal_ref,
            )

    # ---- fully deductible
    row = rules.row("deductible_full")
    deductible_full = ZERO
    for key in sorted(full_by_cat):
        amount = round_lei(full_by_cat[key])
        deductible_full += amount
        ro, en = _label(rules, key)
        category = rules.categories.get(key)
        lines.append(
            RegisterLine(
                f"full:{key}",
                "full",
                ro,
                en,
                amount,
                category.legal_ref if category else row["legal_ref"],
                f"Suma plăților din categorie{net_note_ro}, partea pentru activitate.",
                f"Sum of the payments in the category{net_note_en}, business share.",
                confidence=category.confidence if category else "UNCONFIRMED",
                needs_review=category.needs_review if category else True,
            )
        )
    lines.append(
        RegisterLine(
            "deductible_full",
            "total",
            row["ro"],
            row["en"],
            deductible_full,
            row["legal_ref"],
            "Suma cheltuielilor deductibile integral, pe naturi.",
            "Sum of the fully deductible expenses, by nature.",
            is_total=True,
        )
    )

    # ---- depreciation (computed before the caps: it is part of the protocol base)
    assets: list[AssetCharge] = []
    depreciation = ZERO
    depreciation_lost = ZERO
    for record in records:
        if record.kind != "expense" or record.deductibility != "depreciation":
            continue
        if (record.put_into_use or record.date).year > year:
            continue
        charge = _asset_charge(record, basis(record), rules, year, asset_lives or {}, flags)
        if charge is None:
            continue
        assets.append(charge)
        depreciation += charge.charge
        depreciation_lost += charge.not_deductible
    if assets:
        flags.add_rule("depreciation_start", rules.depreciation_start)
        if not profile.vat_payer:
            flags.add_rule("asset_value_includes_vat", rules.entry_value_info)

    # ---- limited: by share
    row_limited = rules.row("deductible_limited")
    limited_lines: list[RegisterLine] = []
    deductible_limited = ZERO
    for key in sorted(share_limited):
        amount = round_lei(share_limited[key])
        deductible_limited += amount
        ro, en = _label(rules, key)
        category = rules.categories.get(key)
        limited_lines.append(
            RegisterLine(
                f"limited:{key}",
                "limited",
                ro,
                en,
                amount,
                category.legal_ref if category else row_limited["legal_ref"],
                "Partea pentru activitate din fiecare plată (suma × cota deductibilă); restul "
                "este nedeductibil.",
                "Business share of each payment (amount × deductible share); the rest is not "
                "deductible.",
                confidence=category.confidence if category else "UNCONFIRMED",
                needs_review=category.needs_review if category else True,
            )
        )

    # ---- limited: yearly caps (protocol last, its base depends on the others)
    salary = round_lei(full_by_cat.get("salarii", ZERO))
    rate_eur = eur_rate if eur_rate is not None else rules.eur_rate
    cap_results: list[CapResult] = []
    protocol_like: list[tuple[str, Decimal]] = []
    for key in sorted(capped):
        eligible = round_lei(capped[key])
        cap = rules.caps.get(key)
        if cap is not None and cap.base == "gross_income_minus_other_deductible":
            protocol_like.append((key, eligible))
            continue
        cap_results.append(_cap_result(key, cap, eligible, gross, salary, rate_eur, rules, flags))
    other_deductible = (
        deductible_full
        + deductible_limited
        + depreciation
        + sum((c.deductible for c in cap_results), ZERO)
    )
    for key, eligible in protocol_like:
        cap = rules.caps[key]
        base = max(gross - other_deductible, ZERO)
        limit = round_lei(base * cap.rate)
        deductible = min(eligible, limit)
        cap_results.append(
            CapResult(
                key,
                cap.label_ro,
                cap.label_en,
                eligible,
                limit,
                deductible,
                eligible - deductible,
                cap.legal_ref,
                f"Bază = venit brut {fmt_ro(gross)} − cheltuieli deductibile fără protocol "
                f"{fmt_ro(other_deductible)} = {fmt_ro(base)}; plafon = {fmt_percent(cap.rate)} × "
                f"bază = {fmt_ro(limit)}; cheltuit {fmt_ro(eligible)}; deductibil "
                f"{fmt_ro(deductible)}; nedeductibil {fmt_ro(eligible - deductible)}.",
                f"Base = gross income {fmt_ro(gross)} − deductible expenses other than protocol "
                f"{fmt_ro(other_deductible)} = {fmt_ro(base)}; cap = {fmt_percent(cap.rate)} × "
                f"base = {fmt_ro(limit)}; spent {fmt_ro(eligible)}; deductible "
                f"{fmt_ro(deductible)}; not deductible {fmt_ro(eligible - deductible)}.",
                cap.confidence,
                cap.needs_review,
                base,
            )
        )
    cap_results.sort(key=lambda item: item.key)
    for result in cap_results:
        deductible_limited += result.deductible
        limited_lines.append(
            RegisterLine(
                f"cap:{result.key}",
                "limited",
                result.label_ro,
                result.label_en,
                result.deductible,
                result.legal_ref,
                result.how_ro,
                result.how_en,
                confidence=result.confidence,
                needs_review=result.needs_review,
            )
        )
    lines.extend(limited_lines)
    lines.append(
        RegisterLine(
            "deductible_limited",
            "total",
            row_limited["ro"],
            row_limited["en"],
            deductible_limited,
            row_limited["legal_ref"],
            "Suma cheltuielilor deductibile limitat, după aplicarea limitelor.",
            "Sum of the limited-deductibility expenses, after applying the limits.",
            is_total=True,
        )
    )

    # ---- depreciation lines
    row = rules.row("depreciation")
    for asset in assets:
        lines.append(
            RegisterLine(
                f"asset:{asset.record_id}",
                "depreciation",
                f"Amortizare: {asset.description}",
                f"Depreciation: {asset.description}",
                asset.charge,
                asset.legal_ref,
                asset.how_ro,
                asset.how_en,
                confidence=rules.depreciation_start.confidence,
                needs_review=True,
            )
        )
    lines.append(
        RegisterLine(
            "depreciation",
            "total",
            row["ro"],
            row["en"],
            depreciation,
            row["legal_ref"],
            f"Suma amortizării pe {len(assets)} mijloace fixe.",
            f"Sum of the depreciation of {len(assets)} fixed assets.",
            confidence=rules.depreciation_start.confidence,
            needs_review=bool(assets),
            is_total=True,
        )
    )

    total_deductible = deductible_full + deductible_limited + depreciation
    row = rules.row("total_deductible")
    lines.append(
        RegisterLine(
            "total_deductible",
            "total",
            row["ro"],
            row["en"],
            total_deductible,
            row["legal_ref"],
            f"Integral {fmt_ro(deductible_full)} + limitat {fmt_ro(deductible_limited)} + "
            f"amortizare {fmt_ro(depreciation)}.",
            f"Full {fmt_ro(deductible_full)} + limited {fmt_ro(deductible_limited)} + "
            f"depreciation {fmt_ro(depreciation)}.",
            is_total=True,
        )
    )

    # ---- non-deductible (information only)
    row = rules.row("non_deductible")
    non_deductible = ZERO
    for key in sorted(non_ded):
        amount = round_lei(non_ded[key])
        non_deductible += amount
        ro, en = _label(rules, key)
        category = rules.categories.get(key)
        lines.append(
            RegisterLine(
                f"non_deductible:{key}",
                "non_deductible",
                ro,
                en,
                amount,
                category.legal_ref if category else row["legal_ref"],
                "Plăți nedeductibile și partea nedeductibilă a plăților mixte din categorie.",
                "Non-deductible payments and the non-deductible part of mixed payments in the "
                "category.",
                confidence=category.confidence if category else "C2",
                official=False,
            )
        )
    for result in cap_results:
        if result.excess > 0:
            non_deductible += result.excess
            lines.append(
                RegisterLine(
                    f"excess:{result.key}",
                    "non_deductible",
                    f"Peste plafon: {result.label_ro}",
                    f"Over the cap: {result.label_en}",
                    result.excess,
                    result.legal_ref,
                    result.how_ro,
                    result.how_en,
                    confidence=result.confidence,
                    needs_review=result.needs_review,
                    official=False,
                )
            )
    if depreciation_lost > 0:
        non_deductible += depreciation_lost
        lines.append(
            RegisterLine(
                "excess:depreciation",
                "non_deductible",
                "Amortizare nedeductibilă (peste plafonul lunar sau partea personală)",
                "Non-deductible depreciation (over the monthly cap or the private share)",
                depreciation_lost,
                rules.car_monthly_cap_info.legal_ref,
                "Amortizarea calculată minus amortizarea dedusă, pe fiecare mijloc fix.",
                "Computed depreciation minus deducted depreciation, per fixed asset.",
                confidence=rules.car_monthly_cap_info.confidence,
                official=False,
            )
        )
    lines.append(
        RegisterLine(
            "non_deductible",
            "total",
            row["ro"],
            row["en"],
            non_deductible,
            row["legal_ref"],
            "Suma cheltuielilor nedeductibile; nu intră în calculul venitului net.",
            "Sum of the non-deductible expenses; not part of the net income computation.",
            official=False,
            is_total=True,
        )
    )
    if asset_cost > 0:
        lines.append(
            RegisterLine(
                "asset_cost",
                "non_deductible",
                f"Cost de achiziție mijloace fixe cumpărate în {year} (se deduce prin amortizare)",
                f"Purchase cost of fixed assets bought in {year} (deducted through depreciation)",
                round_lei(asset_cost),
                "Cod fiscal art. 68 alin. (7) lit. h) (literă neconfirmată)",
                "Suma plăților pentru mijloace fixe; nu este inclusă în totalul nedeductibil.",
                "Sum of the payments for fixed assets; not included in the non-deductible total.",
                confidence="C1",
                official=False,
            )
        )

    # ---- result
    net = gross - total_deductible
    row = rules.row("net_income" if net >= 0 else "net_loss")
    lines.append(
        RegisterLine(
            "net_income" if net >= 0 else "net_loss",
            "result",
            row["ro"],
            row["en"],
            abs(net),
            row["legal_ref"],
            f"Venit brut {fmt_ro(gross)} − cheltuieli deductibile {fmt_ro(total_deductible)}.",
            f"Gross income {fmt_ro(gross)} − deductible expenses {fmt_ro(total_deductible)}.",
            is_total=True,
        )
    )

    # ---- flags
    if unconfirmed_labels:
        names = ", ".join(unconfirmed_labels)
        flags.add(
            "unconfirmed_categories",
            f"Categorii deduse după reguli neconfirmate pe textul oficial: {names}. De verificat.",
            f"Categories deducted under rules not confirmed against the official text: {names}. "
            "To be checked.",
            "Cod fiscal art. 68; Norme metodologice",
        )
    if vat_unknown:
        flags.add(
            "vat_unknown",
            f"{vat_unknown} înregistrări nu au TVA-ul trecut: au fost luate cu suma întreagă, deși "
            "ești plătitor de TVA. De verificat.",
            f"{vat_unknown} records have no VAT amount: they were taken at the full amount "
            "although you are a VAT payer. To be checked.",
            rules.vat["payer_net_of_vat"].legal_ref,
        )
    gross_rule = rules.vat.get("non_payer_gross")
    if not profile.vat_payer and expenses and gross_rule is not None and gross_rule.needs_review:
        flags.add_rule("non_payer_gross", gross_rule)

    layout = rules.raw["fiscal_register"]
    return FiscalRegister(
        year=year,
        title=layout["title_ro"],
        header_line=layout["header_line"],
        source_of_income=layout.get("source_of_income_ro", ""),
        columns=tuple(layout["columns"]),
        vat_payer=profile.vat_payer,
        gross_income=gross,
        deductible_full=deductible_full,
        deductible_limited=deductible_limited,
        depreciation=depreciation,
        total_deductible=total_deductible,
        non_deductible=non_deductible,
        net_income=net,
        net_loss=-net if net < 0 else ZERO,
        lines=tuple(lines),
        caps=tuple(cap_results),
        assets=tuple(assets),
        flags=flags.as_tuple(),
        note_ro=layout.get("note_ro", ""),
        note_en=layout.get("note_en", ""),
    )


def _cap_result(
    key: str,
    cap: Cap | None,
    eligible: Decimal,
    gross: Decimal,
    salary: Decimal,
    eur_rate: Decimal | None,
    rules: Rules,
    flags: _Flags,
) -> CapResult:
    if cap is None:
        flags.add(
            f"cap_unknown:{key}",
            f"Plafonul «{key}» nu există în regulile anului: suma de {fmt_ro(eligible)} lei nu a "
            "fost dedusă. De verificat.",
            f"The cap '{key}' is not in the rules of the year: {fmt_ro(eligible)} lei were not "
            "deducted. To be checked.",
        )
        return CapResult(
            key,
            key,
            key,
            eligible,
            None,
            ZERO,
            eligible,
            "",
            "Plafon necunoscut: nu se deduce nimic.",
            "Unknown cap: nothing is deducted.",
            "UNCONFIRMED",
            True,
        )
    if cap.needs_review:
        flags.add(
            f"cap:{key}",
            f"{cap.label_ro}: {cap.note_ro}",
            f"{cap.label_en}: {cap.note_en}",
            cap.legal_ref,
        )
    if cap.type == "percent":
        base = gross if cap.base == "gross_income" else salary
        base_ro = "venit brut" if cap.base == "gross_income" else "cheltuieli salariale"
        base_en = "gross income" if cap.base == "gross_income" else "salary expenses"
        limit = round_lei(base * cap.rate)
        deductible = min(eligible, limit)
        return CapResult(
            key,
            cap.label_ro,
            cap.label_en,
            eligible,
            limit,
            deductible,
            eligible - deductible,
            cap.legal_ref,
            f"Plafon = {fmt_percent(cap.rate)} × {base_ro} {fmt_ro(base)} = {fmt_ro(limit)}; "
            f"cheltuit {fmt_ro(eligible)}; deductibil {fmt_ro(deductible)}; nedeductibil "
            f"{fmt_ro(eligible - deductible)}.",
            f"Cap = {fmt_percent(cap.rate)} × {base_en} {fmt_ro(base)} = {fmt_ro(limit)}; spent "
            f"{fmt_ro(eligible)}; deductible {fmt_ro(deductible)}; not deductible "
            f"{fmt_ro(eligible - deductible)}.",
            cap.confidence,
            cap.needs_review,
            base,
        )
    if cap.type == "eur_per_year":
        if eur_rate is None:
            flags.add(
                "eur_rate_missing",
                "Lipsește cursul mediu anual BNR al euro: cheltuielile cu plafon în euro nu au "
                "fost deduse. De verificat. " + rules.eur_info.note_ro,
                "The annual average BNR euro rate is missing: expenses capped in euro were not "
                "deducted. To be checked. " + rules.eur_info.note_en,
                rules.eur_info.legal_ref,
            )
            return CapResult(
                key,
                cap.label_ro,
                cap.label_en,
                eligible,
                None,
                ZERO,
                eligible,
                cap.legal_ref,
                f"Plafon = {fmt_ro(cap.amount_eur, 0)} euro × curs mediu anual BNR (lipsă): nu "
                f"se deduce nimic din {fmt_ro(eligible)} până la verificare.",
                f"Cap = {fmt_ro(cap.amount_eur, 0)} euro × annual average BNR rate (missing): "
                f"nothing of {fmt_ro(eligible)} is deducted until checked.",
                cap.confidence,
                True,
            )
        if rules.eur_info.needs_review:
            flags.add_rule("eur_rate_rule", rules.eur_info)
        limit = round_lei(cap.amount_eur * eur_rate)
        deductible = min(eligible, limit)
        return CapResult(
            key,
            cap.label_ro,
            cap.label_en,
            eligible,
            limit,
            deductible,
            eligible - deductible,
            cap.legal_ref,
            f"Plafon = {fmt_ro(cap.amount_eur, 0)} euro × curs {fmt_ro(eur_rate, 4)} = "
            f"{fmt_ro(limit)}; cheltuit {fmt_ro(eligible)}; deductibil {fmt_ro(deductible)}; "
            f"nedeductibil {fmt_ro(eligible - deductible)}.",
            f"Cap = {fmt_ro(cap.amount_eur, 0)} euro × rate {fmt_ro(eur_rate, 4)} = "
            f"{fmt_ro(limit)}; spent {fmt_ro(eligible)}; deductible {fmt_ro(deductible)}; not "
            f"deductible {fmt_ro(eligible - deductible)}.",
            cap.confidence,
            cap.needs_review or rules.eur_info.needs_review,
            eur_rate,
        )
    # "unknown" (limit not found) and "not_deductible"
    return CapResult(
        key,
        cap.label_ro,
        cap.label_en,
        eligible,
        None if cap.type == "unknown" else ZERO,
        ZERO,
        eligible,
        cap.legal_ref,
        f"{cap.note_ro} Nedeductibil: {fmt_ro(eligible)}.",
        f"{cap.note_en} Not deductible: {fmt_ro(eligible)}.",
        cap.confidence,
        cap.needs_review,
    )


def _asset_charge(
    record: Record,
    value: Decimal,
    rules: Rules,
    year: int,
    lives: Mapping[str, int],
    flags: _Flags,
) -> AssetCharge | None:
    category = rules.categories.get(record.category)
    asset = (
        rules.asset_classes.get(category.asset_class) if category and category.asset_class else None
    )
    chosen = lives.get(record.id, record.useful_life_years)
    in_use = record.put_into_use or record.date  # no date given: the purchase date
    name = record.description or (category.label_ro if category else record.category)
    if chosen is None and asset is None:
        flags.add(
            f"asset_life_missing:{record.id}",
            f"Mijlocul fix «{name}» nu are durată de amortizare cunoscută: nu s-a calculat "
            "amortizare. De verificat.",
            f"The fixed asset '{name}' has no known useful life: no depreciation was computed. "
            "To be checked.",
            rules.depreciation_method.legal_ref,
        )
        return None
    years = chosen if chosen is not None else asset.default_life_years
    if asset is not None and not asset.life_years_min <= years <= asset.life_years_max:
        flags.add(
            f"asset_life_range:{record.id}",
            f"Durata de {years} ani pentru «{name}» este în afara intervalului din catalog "
            f"({asset.life_years_min}–{asset.life_years_max} ani). De verificat.",
            f"The life of {years} years for '{name}' is outside the catalogue range "
            f"({asset.life_years_min}–{asset.life_years_max} years). To be checked.",
            asset.legal_ref,
        )
    if chosen is None:
        flags.add(
            "asset_life_default",
            "Durata de amortizare nu a fost aleasă: s-a folosit durata minimă din catalog pentru "
            "fiecare mijloc fix. De verificat. " + rules.depreciation_method.note_ro,
            "No useful life was chosen: the minimum catalogue life was used for each fixed "
            "asset. To be checked. " + rules.depreciation_method.note_en,
            rules.depreciation_method.legal_ref,
        )
    if asset is not None and asset.needs_review:
        flags.add(
            f"asset_class:{asset.key}",
            f"Durata din catalog pentru «{asset.label_ro}» ({asset.life_years_min}–"
            f"{asset.life_years_max} ani) este neconfirmată. De verificat.",
            f"The catalogue life for '{asset.label_en}' ({asset.life_years_min}–"
            f"{asset.life_years_max} years) is unconfirmed. To be checked.",
            asset.legal_ref,
        )
    life_months = years * 12
    monthly_cap = rules.car_monthly_cap if asset is not None and asset.car_cap else None
    months, charge, over_cap = depreciation_for_year(
        value, in_use, life_months, year, monthly_cap
    )
    share = min(max(record.share, ZERO), ONE)
    deductible = round_lei(charge * share)
    lost = over_cap + (charge - deductible)
    first = date(in_use.year + in_use.month // 12, in_use.month % 12 + 1, 1)
    monthly = round_lei(value / life_months)
    ref = f"{rules.depreciation_method.legal_ref}; {rules.depreciation_start.legal_ref}"
    cap_ro = cap_en = ""
    if monthly_cap is not None:
        ref += f"; {rules.car_monthly_cap_info.legal_ref}"
        cap_ro = f" Plafon {fmt_ro(monthly_cap)} lei/lună."
        cap_en = f" Cap {fmt_ro(monthly_cap)} lei a month."
    share_ro = share_en = ""
    if share < ONE:
        share_ro = f" Cota pentru activitate {fmt_percent(share)}."
        share_en = f" Business share {fmt_percent(share, 'en')}."
    how_ro = (
        f"Valoare {fmt_ro(value)} lei ÷ {life_months} luni = {fmt_ro(monthly)} lei/lună; pus în "
        f"funcțiune {in_use:%d.%m.%Y}, amortizare din {first:%m.%Y}; {months} luni în "
        f"{year}.{cap_ro}{share_ro} Dedus: {fmt_ro(deductible)} lei."
    )
    how_en = (
        f"Value {fmt_ro(value)} lei ÷ {life_months} months = {fmt_ro(monthly)} lei a month; put "
        f"into use {in_use:%d.%m.%Y}, depreciation from {first:%m.%Y}; {months} months in "
        f"{year}.{cap_en}{share_en} Deducted: {fmt_ro(deductible)} lei."
    )
    return AssetCharge(
        record_id=record.id,
        description=name,
        put_into_use=in_use,
        entry_value=round_lei(value),
        life_months=life_months,
        first_month=first,
        months_in_year=months,
        monthly=monthly,
        share=share,
        charge=deductible,
        not_deductible=lost,
        legal_ref=ref,
        how_ro=how_ro,
        how_en=how_en,
    )


# --------------------------------------------------------------------------- taxes


@dataclass(frozen=True)
class TaxStep:
    """One line of arithmetic in the tax estimate."""

    key: str
    label_ro: str
    label_en: str
    how_ro: str
    how_en: str
    amount: Decimal
    legal_ref: str
    confidence: str = "C2"

    @property
    def label(self) -> str:
        return self.label_ro

    @property
    def how(self) -> str:
        return self.how_ro


@dataclass(frozen=True)
class TaxEstimate:
    """CAS, CASS and income tax for the year. An estimate: check before filing."""

    year: int
    net_income: Decimal
    cas_base: Decimal
    cas: Decimal
    cas_optional: bool  # below the threshold CAS is optional and not included
    cass_base: Decimal
    cass_on_income: Decimal  # deductible part
    cass_difference: Decimal  # art. 174 alin. (6) top-up, not deductible
    cass: Decimal  # total CASS
    carried_losses_used: Decimal
    taxable_income: Decimal
    income_tax: Decimal
    total: Decimal
    steps: tuple[TaxStep, ...]
    flags: tuple[Flag, ...]
    deadline: date | None = None


def estimate_taxes(
    register: FiscalRegister,
    profile: Profile,
    *,
    carried_losses: Decimal | None = None,
) -> TaxEstimate:
    """CAS, CASS and income tax from the net income of the fiscal register.

    Order (from the rule data): CAS, CASS, then taxable income = net income − losses
    carried forward − CAS due − CASS due except the art. 174 alin. (6) difference.
    """
    rules = load_rules(register.year)
    if carried_losses is None:
        carried_losses = profile.carried_losses  # what the user declared; 0 by default
    flags = _Flags()
    steps: list[TaxStep] = []
    wage = rules.minimum_wage
    th = rules.thresholds
    net = register.net_income
    positive = max(net, ZERO)

    result_row = rules.row("net_income" if net >= 0 else "net_loss")
    steps.append(
        TaxStep(
            "net_income",
            result_row["ro"],
            result_row["en"],
            f"Din registrul de evidență fiscală: venit brut {fmt_ro(register.gross_income)} − "
            f"cheltuieli deductibile {fmt_ro(register.total_deductible)}.",
            f"From the fiscal register: gross income {fmt_ro(register.gross_income)} − deductible "
            f"expenses {fmt_ro(register.total_deductible)}.",
            abs(net),
            result_row["legal_ref"],
        )
    )

    # ---- CAS
    cas_rate = rules.rates["cas"]
    lower, upper = th["cas_lower"], th["cas_upper"]
    wage_ro = f"salariu minim {fmt_ro(wage)}"
    if net >= upper.amount:
        cas_base, cas_optional = upper.amount, False
        why_ro = (
            f"Venit net {fmt_ro(net)} ≥ {upper.wages} × {wage_ro} = {fmt_ro(upper.amount)}: "
            f"baza minimă este {fmt_ro(upper.amount)}"
        )
        why_en = (
            f"Net income {fmt_ro(net)} ≥ {upper.wages} × minimum wage {fmt_ro(wage)} = "
            f"{fmt_ro(upper.amount)}: the minimum base is {fmt_ro(upper.amount)}"
        )
    elif net >= lower.amount:
        cas_base, cas_optional = lower.amount, False
        why_ro = (
            f"Venit net {fmt_ro(net)} între {lower.wages} × {wage_ro} = {fmt_ro(lower.amount)} "
            f"și {fmt_ro(upper.amount)}: baza minimă este {fmt_ro(lower.amount)}"
        )
        why_en = (
            f"Net income {fmt_ro(net)} between {lower.wages} × minimum wage {fmt_ro(wage)} = "
            f"{fmt_ro(lower.amount)} and {fmt_ro(upper.amount)}: the minimum base is "
            f"{fmt_ro(lower.amount)}"
        )
    else:
        cas_base, cas_optional = ZERO, True
        why_ro = (
            f"Venit net {fmt_ro(net)} < {lower.wages} × {wage_ro} = {fmt_ro(lower.amount)}: CAS "
            "nu este obligatorie (opțională, neinclusă)"
        )
        why_en = (
            f"Net income {fmt_ro(net)} < {lower.wages} × minimum wage {fmt_ro(wage)} = "
            f"{fmt_ro(lower.amount)}: CAS is not mandatory (optional, not included)"
        )
    cas = round_lei(cas_base * cas_rate.rate)
    steps.append(
        TaxStep(
            "cas",
            cas_rate.label_ro,
            cas_rate.label_en,
            f"{why_ro}; {fmt_percent(cas_rate.rate)} × {fmt_ro(cas_base)} = {fmt_ro(cas)}."
            + ("" if cas_optional else " Poți alege o bază mai mare."),
            f"{why_en}; {fmt_percent(cas_rate.rate)} × {fmt_ro(cas_base)} = {fmt_ro(cas)}."
            + ("" if cas_optional else " You may choose a higher base."),
            cas,
            cas_rate.legal_ref,
            cas_rate.confidence,
        )
    )

    # ---- CASS
    cass_rate = rules.rates["cass"]
    floor, ceiling = th["cass_floor"], th["cass_cap"]
    cass_base = min(positive, ceiling.amount)
    cass_on_income = round_lei(cass_base * cass_rate.rate)
    if positive >= ceiling.amount:
        base_ro = (
            f"Venit net {fmt_ro(net)} ≥ {ceiling.wages} × {wage_ro} = {fmt_ro(ceiling.amount)}: "
            f"baza se oprește la {fmt_ro(ceiling.amount)}"
        )
        base_en = (
            f"Net income {fmt_ro(net)} ≥ {ceiling.wages} × minimum wage {fmt_ro(wage)} = "
            f"{fmt_ro(ceiling.amount)}: the base stops at {fmt_ro(ceiling.amount)}"
        )
    else:
        base_ro = f"Baza este venitul net realizat, {fmt_ro(cass_base)}"
        base_en = f"The base is the net income, {fmt_ro(cass_base)}"
    steps.append(
        TaxStep(
            "cass_on_income",
            f"{cass_rate.label_ro} la venitul realizat",
            f"{cass_rate.label_en} on the income",
            f"{base_ro}; {fmt_percent(cass_rate.rate)} × {fmt_ro(cass_base)} = "
            f"{fmt_ro(cass_on_income)}.",
            f"{base_en}; {fmt_percent(cass_rate.rate)} × {fmt_ro(cass_base)} = "
            f"{fmt_ro(cass_on_income)}.",
            cass_on_income,
            cass_rate.legal_ref,
            cass_rate.confidence,
        )
    )
    difference_rule = rules.contributions["cass_floor_difference"]
    floor_amount = round_lei(floor.amount * cass_rate.rate)
    cass_difference = ZERO
    if positive < floor.amount:
        would_owe = floor_amount - cass_on_income
        if profile.has_other_insurance:
            other = rules.contributions["other_insurance"]
            flags.add(
                "other_insurance",
                f"Ai declarat că ești și salariat sau pensionar: diferența CASS de "
                f"{fmt_ro(would_owe)} lei până la baza minimă nu a fost adăugată. Excepția este "
                f"neconfirmată și depinde de nivelul salariului. De verificat. {other.note_ro}",
                f"You said you are also an employee or pensioner: the CASS difference of "
                f"{fmt_ro(would_owe)} lei up to the minimum base was not added. The exception is "
                f"unconfirmed and depends on the salary level. To be checked. {other.note_en}",
                other.legal_ref,
            )
            how_ro = (
                f"Venit net sub {floor.wages} × {wage_ro} = {fmt_ro(floor.amount)}, dar ai altă "
                f"asigurare: diferența de {fmt_ro(would_owe)} nu se adaugă (de verificat)."
            )
            how_en = (
                f"Net income below {floor.wages} × minimum wage {fmt_ro(wage)} = "
                f"{fmt_ro(floor.amount)}, but you have other insurance: the difference of "
                f"{fmt_ro(would_owe)} is not added (to be checked)."
            )
        else:
            cass_difference = would_owe
            how_ro = (
                f"Venit net sub {floor.wages} × {wage_ro} = {fmt_ro(floor.amount)}: diferență "
                f"până la {fmt_percent(cass_rate.rate)} × {fmt_ro(floor.amount)} = "
                f"{fmt_ro(floor_amount)}, adică {fmt_ro(floor_amount)} − "
                f"{fmt_ro(cass_on_income)} = {fmt_ro(would_owe)}. Nu se scade din venitul "
                "impozabil."
            )
            how_en = (
                f"Net income below {floor.wages} × minimum wage {fmt_ro(wage)} = "
                f"{fmt_ro(floor.amount)}: difference up to {fmt_percent(cass_rate.rate)} × "
                f"{fmt_ro(floor.amount)} = {fmt_ro(floor_amount)}, that is "
                f"{fmt_ro(floor_amount)} − {fmt_ro(cass_on_income)} = {fmt_ro(would_owe)}. It is "
                "not deducted from taxable income."
            )
            if difference_rule.confidence != "C2":
                flags.add(
                    "cass_difference",
                    f"Diferența CASS de {fmt_ro(would_owe)} lei: {difference_rule.note_ro}",
                    f"CASS difference of {fmt_ro(would_owe)} lei: {difference_rule.note_en}",
                    difference_rule.legal_ref,
                )
            if net <= 0:
                flags.add(
                    "cass_loss_year",
                    "An fără venit net (pierdere): sursele nu spun explicit dacă diferența CASS "
                    "se datorează și în acest caz. De verificat.",
                    "Year without net income (loss): the sources do not say explicitly whether "
                    "the CASS difference is owed in this case too. To be checked.",
                    difference_rule.legal_ref,
                )
        steps.append(
            TaxStep(
                "cass_difference",
                "CASS: diferență până la baza minimă",
                "CASS: difference up to the minimum base",
                how_ro,
                how_en,
                cass_difference,
                difference_rule.legal_ref,
                difference_rule.confidence,
            )
        )
    cass = cass_on_income + cass_difference
    if profile.has_other_insurance and "other_insurance" not in {f.code for f in flags.as_tuple()}:
        other = rules.contributions["other_insurance"]
        flags.add(
            "other_insurance",
            "Ai declarat că ești și salariat sau pensionar: CAS și CASS au fost calculate după "
            f"regula generală. De verificat. {other.note_ro}",
            "You said you are also an employee or pensioner: CAS and CASS were computed under "
            f"the general rule. To be checked. {other.note_en}",
            other.legal_ref,
        )

    # ---- taxable income
    order = rules.contributions["deduction_order"]
    losses_used = ZERO
    if carried_losses > 0 and positive > 0:
        loss_rule = rules.raw["contributions"]["loss_carry_forward"]
        limit = round_lei(positive * Decimal(loss_rule["limit_share"]))
        losses_used = min(round_lei(carried_losses), limit)
        flags.add_rule("carried_losses", rules.contributions["loss_carry_forward"])
        steps.append(
            TaxStep(
                "carried_losses",
                "Pierderi reportate folosite",
                "Losses carried forward used",
                f"Cel mult {fmt_percent(loss_rule['limit_share'])} × venit net {fmt_ro(positive)} "
                f"= {fmt_ro(limit)}; pierderi disponibile {fmt_ro(carried_losses)} "
                "(regulă neconfirmată).",
                f"At most {fmt_percent(loss_rule['limit_share'])} × net income {fmt_ro(positive)} "
                f"= {fmt_ro(limit)}; losses available {fmt_ro(carried_losses)} (rule unconfirmed).",
                losses_used,
                loss_rule["legal_ref"],
                loss_rule["confidence"],
            )
        )
    raw_taxable = positive - losses_used - cas - cass_on_income
    taxable = max(raw_taxable, ZERO)
    steps.append(
        TaxStep(
            "taxable_income",
            "Venit net anual impozabil",
            "Taxable net annual income",
            f"{fmt_ro(positive)} − pierderi reportate {fmt_ro(losses_used)} − CAS {fmt_ro(cas)} − "
            f"CASS {fmt_ro(cass_on_income)} (fără diferența de la art. 174 alin. (6)) = "
            f"{fmt_ro(raw_taxable)}" + ("; nu poate fi negativ: 0,00." if raw_taxable < 0 else "."),
            f"{fmt_ro(positive)} − losses carried forward {fmt_ro(losses_used)} − CAS "
            f"{fmt_ro(cas)} − CASS {fmt_ro(cass_on_income)} (without the art. 174 alin. (6) "
            f"difference) = {fmt_ro(raw_taxable)}"
            + ("; it cannot be negative: 0.00." if raw_taxable < 0 else "."),
            taxable,
            order.legal_ref,
            order.confidence,
        )
    )

    # ---- income tax
    tax_rate = rules.rates["income_tax"]
    income_tax = round_lei(taxable * tax_rate.rate)
    steps.append(
        TaxStep(
            "income_tax",
            tax_rate.label_ro,
            tax_rate.label_en,
            f"{fmt_percent(tax_rate.rate)} × {fmt_ro(taxable)} = {fmt_ro(income_tax)}.",
            f"{fmt_percent(tax_rate.rate)} × {fmt_ro(taxable)} = {fmt_ro(income_tax)}.",
            income_tax,
            tax_rate.legal_ref,
            tax_rate.confidence,
        )
    )
    total = cas + cass + income_tax
    steps.append(
        TaxStep(
            "total",
            "Total estimat de plată",
            "Estimated total to pay",
            f"CAS {fmt_ro(cas)} + CASS {fmt_ro(cass)} + impozit {fmt_ro(income_tax)} = "
            f"{fmt_ro(total)}.",
            f"CAS {fmt_ro(cas)} + CASS {fmt_ro(cass)} + income tax {fmt_ro(income_tax)} = "
            f"{fmt_ro(total)}.",
            total,
            "Cod fiscal art. 123, art. 151, art. 174",
        )
    )
    flags.extend(register.flags)
    return TaxEstimate(
        year=register.year,
        net_income=net,
        cas_base=cas_base,
        cas=cas,
        cas_optional=cas_optional,
        cass_base=cass_base,
        cass_on_income=cass_on_income,
        cass_difference=cass_difference,
        cass=cass,
        carried_losses_used=losses_used,
        taxable_income=taxable,
        income_tax=income_tax,
        total=total,
        steps=tuple(steps),
        flags=flags.as_tuple(),
        deadline=rules.d212_deadline,
    )
