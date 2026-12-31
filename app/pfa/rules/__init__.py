"""Tax rules as data: one JSON file per tax year, loaded and validated here.

Adding a year means adding ``<year>.json`` next to this file; no code changes.
A year without a file raises ``RulesError``: rules of another year are never
applied silently.
"""

import json
import os
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

RULES_DIR = Path(__file__).resolve().parent
# CONFIRMED: checked against the official text, with the exact article. C2 / C1: two or
# more / one secondary source. UNCONFIRMED: not checked; shown as "de verificat".
CONFIDENCE_LEVELS = ("CONFIRMED", "C2", "C1", "UNCONFIRMED")
FX_RATE_DAYS = ("previous_banking_day", "same_day")
EUR_RATE_ENV = "PFA_EUR_AVERAGE_RATE_{year}"
DEDUCTIBILITIES = ("full", "limited", "none", "depreciation")
CAP_TYPES = ("percent", "eur_per_year", "unknown", "not_deductible")
CAP_BASES = ("gross_income", "gross_income_minus_other_deductible", "salary_expenses")
FALLBACK_BUSINESS = "alte_cheltuieli"
FALLBACK_UNKNOWN = "neclasificat"


class RulesError(ValueError):
    """The rule data for a year is missing or does not pass validation."""


def normalize_text(text: str) -> str:
    """Lower-case, strip diacritics and collapse punctuation to single spaces."""
    text = text.replace("ș", "s").replace("ț", "t").replace("Ș", "s").replace("Ț", "t")
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = "".join(ch if ch.isalnum() or ch in "&'" else " " for ch in plain)
    return " ".join(cleaned.replace("'", "").split())


@dataclass(frozen=True)
class Sourced:
    """Anything that changes money: it must say where it comes from and how sure it is."""

    legal_ref: str
    confidence: str
    source_url: str = ""
    note_ro: str = ""
    note_en: str = ""
    verify: bool = False

    @property
    def needs_review(self) -> bool:
        """True when the product must show "de verificat" instead of applying silently."""
        return self.verify or self.confidence == "UNCONFIRMED"

    @property
    def confirmed(self) -> bool:
        """True when the rule was checked against the official text."""
        return self.confidence == "CONFIRMED" and not self.verify


@dataclass(frozen=True)
class Rate(Sourced):
    rate: Decimal = Decimal(0)
    label_ro: str = ""
    label_en: str = ""


@dataclass(frozen=True)
class Threshold(Sourced):
    wages: int = 0
    amount: Decimal = Decimal(0)
    label_ro: str = ""
    label_en: str = ""


@dataclass(frozen=True)
class Cap(Sourced):
    key: str = ""
    label_ro: str = ""
    label_en: str = ""
    type: str = "unknown"
    rate: Decimal | None = None
    base: str | None = None
    amount_eur: Decimal | None = None
    valid_from: date | None = None  # payments before this date are not deductible


@dataclass(frozen=True)
class AssetClass(Sourced):
    key: str = ""
    label_ro: str = ""
    label_en: str = ""
    life_years_min: int = 0
    life_years_max: int = 0
    default_life_years: int = 0
    catalogue_code: str = ""
    car_cap: bool = False


@dataclass(frozen=True)
class Category(Sourced):
    key: str = ""
    label_ro: str = ""
    label_en: str = ""
    deductibility: str = "none"
    default_share: Decimal = Decimal(0)
    cap_key: str | None = None
    ask_business_use: bool = False
    personal: bool = False
    asset_class: str | None = None
    keywords_ro: tuple[str, ...] = ()
    keywords_en: tuple[str, ...] = ()
    question_ro: str = ""
    question_en: str = ""
    mixed_share: Decimal | None = None  # statutory share for mixed use; None: the user must say
    business_category: str | None = None  # category to move to when the answer is "business"
    business_deductibility: str | None = None
    hints_resolve: bool = False  # a business/personal word in the text answers the question
    vehicle: bool = False
    # Supplies for equipment ("toner imprimantă"): wins over an equipment word in the text.
    overrides_assets: bool = False
    # Its keywords win over a longer keyword of another deductible category (the name of a
    # professional body beside the general word "cotizație").
    priority: bool = False
    # Movements of the business's money that are not expenses (owner withdrawals, loan
    # instalments): always filed in the journal as non-deductible, never asked as "personal".
    journal_only: bool = False
    # Deductible within a cap although "paid for the taxpayer's own personal purpose"
    # (art. 68 alin. (5) lit. g)–h), r), s)): a personal word does not make it personal.
    own_use_capped: bool = False
    # A second reading of the same words that the text or the user must settle (voluntary
    # association dues or the mandatory contribution to a professional body): the other
    # category, the words that settle it either way and the question to ask otherwise.
    variant: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Rules:
    tax_year: int
    minimum_wage: Decimal
    minimum_wage_info: Sourced
    rates: dict[str, Rate]
    thresholds: dict[str, Threshold]
    caps: dict[str, Cap]
    categories: dict[str, Category]
    asset_classes: dict[str, AssetClass]
    fixed_asset_threshold: Decimal
    fixed_asset_previous_threshold: Decimal
    fixed_asset_info: Sourced
    disputed_from: date | None
    disputed_to: date | None
    disputed_info: Sourced | None
    depreciation_start: Sourced
    depreciation_method: Sourced
    entry_value_info: Sourced
    car_monthly_cap: Decimal
    car_monthly_cap_info: Sourced
    eur_rate: Decimal | None
    eur_info: Sourced
    contributions: dict[str, Sourced]
    documents: dict[str, Sourced]
    vat: dict[str, Sourced]
    hints: dict[str, tuple[str, ...]]
    journal_columns: tuple[str, ...]
    d212_deadline: date | None
    raw: dict[str, Any] = field(repr=False, compare=False, default_factory=dict)
    # Which day's official rate converts a foreign-currency operation (FX_RATE_DAYS).
    fx_rate_day: str = "same_day"
    fx_info: Sourced | None = None
    retention: Sourced | None = None  # how long the registers and documents are kept
    retention_years: int | None = None

    def category(self, key: str) -> Category | None:
        return self.categories.get(key)

    def row(self, key: str) -> dict[str, str]:
        """Label and legal reference of one fiscal-register row."""
        return self.raw["fiscal_register"]["rows"][key]

    def annual_eur_rate(self) -> Decimal | None:
        """Annual average EUR rate for the caps set in euro, or None when not yet known.

        The rule data wins; otherwise the owner may supply it through the environment
        variable ``PFA_EUR_AVERAGE_RATE_<year>`` (for example ``5.0985``). A value that is
        not a positive number is ignored: a cap is never computed from a bad rate.
        """
        if self.eur_rate is not None:
            return self.eur_rate
        text = os.environ.get(EUR_RATE_ENV.format(year=self.tax_year), "").strip()
        if not text:
            return None
        try:
            value = Decimal(text.replace(",", "."))
        except InvalidOperation:
            return None
        return value if value.is_finite() and value > 0 else None

    def retention_until(self, year: int | None = None) -> date | None:
        """Last day the registers and documents of ``year`` must be kept, by the rule data."""
        if self.retention_years is None:
            return None
        return date((year or self.tax_year) + 1 + self.retention_years, 7, 1)


def available_years() -> tuple[int, ...]:
    return tuple(sorted(int(p.stem) for p in RULES_DIR.glob("[0-9][0-9][0-9][0-9].json")))


@lru_cache(maxsize=8)
def load_rules(year: int) -> Rules:
    """Load and validate the rules of one tax year."""
    path = RULES_DIR / f"{int(year)}.json"
    if not path.is_file():
        years = ", ".join(str(y) for y in available_years()) or "none"
        raise RulesError(f"No tax rules for {year}. Available years: {years}.")
    with path.open(encoding="utf-8") as handle:
        return parse_rules(json.load(handle))


def _dec(value: Any, where: str) -> Decimal:
    if isinstance(value, float):
        raise RulesError(f"{where}: numbers must be written as strings, not floats")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise RulesError(f"{where}: {value!r} is not a number") from exc


def _sourced_fields(data: dict[str, Any], where: str) -> dict[str, Any]:
    ref = data.get("legal_ref")
    confidence = data.get("confidence")
    if not isinstance(ref, str) or not ref.strip():
        raise RulesError(f"{where}: missing legal_ref")
    if confidence not in CONFIDENCE_LEVELS:
        raise RulesError(f"{where}: confidence must be one of {CONFIDENCE_LEVELS}")
    return {
        "legal_ref": ref,
        "confidence": confidence,
        "source_url": data.get("source_url", ""),
        "note_ro": data.get("note_ro", ""),
        "note_en": data.get("note_en", ""),
        "verify": bool(data.get("verify", False)),
    }


def _sourced(data: dict[str, Any], where: str) -> Sourced:
    return Sourced(**_sourced_fields(data, where))


def _need(data: dict[str, Any], key: str, where: str) -> Any:
    if key not in data:
        raise RulesError(f"{where}: missing {key!r}")
    return data[key]


def parse_rules(data: dict[str, Any]) -> Rules:
    """Validate a rules document and turn it into typed objects."""
    if not isinstance(data, dict):
        raise RulesError("rules document must be an object")
    year = _need(data, "tax_year", "rules")
    if not isinstance(year, int):
        raise RulesError("tax_year must be an integer")

    wage_data = _need(data, "minimum_wage", "rules")
    wage = _dec(_need(wage_data, "amount", "minimum_wage"), "minimum_wage.amount")
    if wage <= 0:
        raise RulesError("minimum_wage.amount must be positive")

    rates: dict[str, Rate] = {}
    for key in ("income_tax", "cas", "cass"):
        item = _need(_need(data, "rates", "rules"), key, "rates")
        rate = _dec(_need(item, "rate", f"rates.{key}"), f"rates.{key}.rate")
        if not Decimal(0) < rate < Decimal(1):
            raise RulesError(f"rates.{key}.rate must be between 0 and 1")
        rates[key] = Rate(
            rate=rate,
            label_ro=item.get("label_ro", key),
            label_en=item.get("label_en", key),
            **_sourced_fields(item, f"rates.{key}"),
        )

    thresholds: dict[str, Threshold] = {}
    for key in ("cas_lower", "cas_upper", "cass_floor", "cass_cap"):
        item = _need(_need(data, "thresholds", "rules"), key, "thresholds")
        wages = _need(item, "wages", f"thresholds.{key}")
        amount = _dec(_need(item, "amount", f"thresholds.{key}"), f"thresholds.{key}.amount")
        if amount != wage * wages:
            raise RulesError(
                f"thresholds.{key}: amount {amount} is not {wages} x minimum wage {wage}"
            )
        thresholds[key] = Threshold(
            wages=wages,
            amount=amount,
            label_ro=item.get("label_ro", key),
            label_en=item.get("label_en", key),
            **_sourced_fields(item, f"thresholds.{key}"),
        )
    if not (
        thresholds["cas_lower"].amount < thresholds["cas_upper"].amount
        and thresholds["cass_floor"].amount < thresholds["cass_cap"].amount
    ):
        raise RulesError("thresholds are not in ascending order")

    caps: dict[str, Cap] = {}
    for key, item in _need(data, "caps", "rules").items():
        where = f"caps.{key}"
        cap_type = item.get("type")
        if cap_type not in CAP_TYPES:
            raise RulesError(f"{where}: type must be one of {CAP_TYPES}")
        rate = base = amount_eur = None
        valid_from = item.get("valid_from")
        if cap_type == "percent":
            rate = _dec(_need(item, "rate", where), f"{where}.rate")
            base = _need(item, "base", where)
            if base not in CAP_BASES:
                raise RulesError(f"{where}: base must be one of {CAP_BASES}")
            if not Decimal(0) < rate <= Decimal(1):
                raise RulesError(f"{where}: rate must be between 0 and 1")
        elif cap_type == "eur_per_year":
            amount_eur = _dec(_need(item, "amount_eur", where), f"{where}.amount_eur")
            if amount_eur <= 0:
                raise RulesError(f"{where}: amount_eur must be positive")
        caps[key] = Cap(
            key=key,
            label_ro=_need(item, "label_ro", where),
            label_en=_need(item, "label_en", where),
            type=cap_type,
            rate=rate,
            base=base,
            amount_eur=amount_eur,
            valid_from=date.fromisoformat(valid_from) if valid_from else None,
            **_sourced_fields(item, where),
        )

    assets_data = _need(data, "fixed_assets", "rules")
    asset_classes: dict[str, AssetClass] = {}
    for key, item in _need(assets_data, "classes", "fixed_assets").items():
        where = f"fixed_assets.classes.{key}"
        low, high = _need(item, "life_years_min", where), _need(item, "life_years_max", where)
        default = _need(item, "default_life_years", where)
        if not (isinstance(low, int) and isinstance(high, int) and 0 < low <= default <= high):
            raise RulesError(f"{where}: default life must lie inside the catalogue range")
        asset_classes[key] = AssetClass(
            key=key,
            label_ro=_need(item, "label_ro", where),
            label_en=_need(item, "label_en", where),
            life_years_min=low,
            life_years_max=high,
            default_life_years=default,
            catalogue_code=item.get("catalogue_code", ""),
            car_cap=bool(item.get("car_cap", False)),
            **_sourced_fields(item, where),
        )
    threshold_data = _need(assets_data, "threshold", "fixed_assets")
    disputed = threshold_data.get("disputed_period")

    categories: dict[str, Category] = {}
    seen_keywords: dict[str, str] = {}
    for item in _need(data, "categories", "rules"):
        key = _need(item, "key", "categories[]")
        where = f"categories.{key}"
        if key in categories:
            raise RulesError(f"{where}: duplicate category key")
        deductibility = item.get("deductibility")
        if deductibility not in DEDUCTIBILITIES:
            raise RulesError(f"{where}: deductibility must be one of {DEDUCTIBILITIES}")
        share = _dec(_need(item, "default_share", where), f"{where}.default_share")
        if not Decimal(0) <= share <= Decimal(1):
            raise RulesError(f"{where}: default_share must be between 0 and 1")
        mixed = item.get("mixed_share")
        mixed_share = None if mixed is None else _dec(mixed, f"{where}.mixed_share")
        if mixed_share is not None and not Decimal(0) <= mixed_share <= Decimal(1):
            raise RulesError(f"{where}: mixed_share must be between 0 and 1")
        cap_key = item.get("cap_key")
        if cap_key is not None and cap_key not in caps:
            raise RulesError(f"{where}: unknown cap_key {cap_key!r}")
        asset_class = item.get("asset_class")
        if asset_class is not None and asset_class not in asset_classes:
            raise RulesError(f"{where}: unknown asset_class {asset_class!r}")
        if deductibility == "depreciation" and asset_class is None:
            raise RulesError(f"{where}: a depreciation category needs an asset_class")
        ask = bool(item.get("ask_business_use", False))
        if ask and not (item.get("question_ro") and item.get("question_en")):
            raise RulesError(f"{where}: a category that asks needs question_ro and question_en")
        for lang in ("ro", "en"):
            for keyword in item.get(f"keywords_{lang}", []):
                norm = normalize_text(keyword.rstrip("*")) + ("*" if keyword.endswith("*") else "")
                if not norm.strip("*"):
                    raise RulesError(f"{where}: empty keyword")
                owner = seen_keywords.setdefault(norm, key)
                if owner != key:
                    raise RulesError(f"keyword {keyword!r} is in both {owner!r} and {key!r}")
        categories[key] = Category(
            key=key,
            label_ro=_need(item, "label_ro", where),
            label_en=_need(item, "label_en", where),
            deductibility=deductibility,
            default_share=share,
            cap_key=cap_key,
            ask_business_use=ask,
            personal=bool(item.get("personal", False)),
            asset_class=asset_class,
            keywords_ro=tuple(item.get("keywords_ro", [])),
            keywords_en=tuple(item.get("keywords_en", [])),
            question_ro=item.get("question_ro", ""),
            question_en=item.get("question_en", ""),
            mixed_share=mixed_share,
            business_category=item.get("business_category"),
            business_deductibility=item.get("business_deductibility"),
            hints_resolve=bool(item.get("hints_resolve", False)),
            vehicle=bool(item.get("vehicle", False)),
            overrides_assets=bool(item.get("overrides_assets", False)),
            priority=bool(item.get("priority", False)),
            journal_only=bool(item.get("journal_only", False)),
            own_use_capped=bool(item.get("own_use_capped", False)),
            variant=item.get("variant"),
            **_sourced_fields(item, where),
        )
    for key, category in categories.items():
        target = category.business_category
        if target is not None and target not in categories:
            raise RulesError(f"categories.{key}: unknown business_category {target!r}")
        if category.variant is not None:
            where = f"categories.{key}.variant"
            if category.variant.get("category") not in categories:
                raise RulesError(f"{where}: unknown category")
            for field_name in ("question_ro", "question_en", "this_ro", "this_en"):
                _need(category.variant, field_name, where)
            for field_name in ("other_ro", "other_en"):
                _need(category.variant, field_name, where)
    for required in (FALLBACK_BUSINESS, FALLBACK_UNKNOWN):
        if required not in categories:
            raise RulesError(f"categories: the fallback category {required!r} is required")

    euro = _need(data, "euro", "rules")
    eur_rate = euro.get("annual_average_rate")
    eur_value = None if eur_rate is None else _dec(eur_rate, "euro.annual_average_rate")
    if eur_value is not None and eur_value <= 0:
        raise RulesError("euro.annual_average_rate must be positive")

    journal = _need(data, "journal", "rules")
    columns = tuple(_need(journal, "columns", "journal"))
    if len(columns) != 8:
        raise RulesError("journal.columns must list the 8 official columns")
    _sourced(journal, "journal")
    register = _need(data, "fiscal_register", "rules")
    _sourced(register, "fiscal_register")
    for row_key in (
        "income_activity",
        "gross_income",
        "deductible_full",
        "deductible_limited",
        "depreciation",
        "total_deductible",
        "non_deductible",
        "net_income",
        "net_loss",
    ):
        row = _need(_need(register, "rows", "fiscal_register"), row_key, "fiscal_register.rows")
        if not (row.get("ro") and row.get("en") and row.get("legal_ref")):
            raise RulesError(f"fiscal_register.rows.{row_key}: needs ro, en and legal_ref")

    fx = data.get("fx")
    fx_day = fx.get("rate_day", "same_day") if fx else "same_day"
    if fx_day not in FX_RATE_DAYS:
        raise RulesError(f"fx.rate_day must be one of {FX_RATE_DAYS}")
    retention = data.get("documents", {}).get("retention")
    retention_years = retention.get("years") if retention else None
    if retention is not None and not (isinstance(retention_years, int) and retention_years > 0):
        raise RulesError("documents.retention.years must be a positive integer")

    deadline = data.get("deadlines", {}).get("d212")
    hints = {k: tuple(v) for k, v in data.get("hints", {}).items()}

    return Rules(
        tax_year=year,
        minimum_wage=wage,
        minimum_wage_info=_sourced(wage_data, "minimum_wage"),
        rates=rates,
        thresholds=thresholds,
        caps=caps,
        categories=categories,
        asset_classes=asset_classes,
        fixed_asset_threshold=_dec(_need(threshold_data, "amount", "threshold"), "threshold"),
        fixed_asset_previous_threshold=_dec(
            threshold_data.get("previous_amount", threshold_data["amount"]), "previous_amount"
        ),
        fixed_asset_info=_sourced(threshold_data, "fixed_assets.threshold"),
        disputed_from=date.fromisoformat(disputed["from"]) if disputed else None,
        disputed_to=date.fromisoformat(disputed["to"]) if disputed else None,
        disputed_info=_sourced(disputed, "fixed_assets.disputed_period") if disputed else None,
        depreciation_start=_sourced(
            _need(assets_data, "start_rule", "fixed_assets"), "fixed_assets.start_rule"
        ),
        depreciation_method=_sourced(
            _need(assets_data, "method", "fixed_assets"), "fixed_assets.method"
        ),
        entry_value_info=_sourced(
            _need(assets_data, "entry_value_non_vat_payer", "fixed_assets"),
            "fixed_assets.entry_value_non_vat_payer",
        ),
        car_monthly_cap=_dec(
            _need(_need(assets_data, "car_monthly_cap", "fixed_assets"), "amount", "car cap"),
            "fixed_assets.car_monthly_cap.amount",
        ),
        car_monthly_cap_info=_sourced(
            assets_data["car_monthly_cap"], "fixed_assets.car_monthly_cap"
        ),
        eur_rate=eur_value,
        eur_info=_sourced(euro, "euro"),
        contributions={
            key: _sourced(item, f"contributions.{key}")
            for key, item in _need(data, "contributions", "rules").items()
        },
        documents={
            key: _sourced(item, f"documents.{key}")
            for key, item in _need(data, "documents", "rules").items()
        },
        vat={key: _sourced(item, f"vat.{key}") for key, item in data.get("vat", {}).items()},
        hints=hints,
        journal_columns=columns,
        d212_deadline=date.fromisoformat(deadline["date"]) if deadline else None,
        raw=data,
        fx_rate_day=fx_day,
        fx_info=_sourced(fx, "fx") if fx else None,
        retention=_sourced(retention, "documents.retention") if retention else None,
        retention_years=retention_years,
    )
