"""Picks the tax treatment of one expense from its text. Deterministic, no network.

All tax knowledge lives in the rule data (``app/pfa/rules/<year>.json``); this module
only matches text to a category and applies what the data says. It never raises the
deduction on its own: when business use is unclear the provisional treatment is the
conservative one and a question is returned for the user.
"""

import re
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from app.pfa.rules import (
    FALLBACK_BUSINESS,
    FALLBACK_UNKNOWN,
    Category,
    Rules,
    available_years,
    load_rules,
    normalize_text,
)
from app.pfa.rules_money import fmt_en, fmt_percent, fmt_ro
from app.pfa.types import Entry, Profile, Treatment

ZERO = Decimal(0)
ONE = Decimal(1)
LOW_CONFIDENCE = Decimal("0.600")
PERSONAL_CATEGORY = "personale"
INCOME_CATEGORY = "venit"

ANSWERS = {
    "business": "business",
    "activitate": "business",
    "afacere": "business",
    "pfa": "business",
    "mixed": "mixed",
    "mixt": "mixed",
    "mixta": "mixed",
    "personal": "personal",
    "personala": "personal",
}


@dataclass(frozen=True)
class ClassifiedTreatment(Treatment):
    """A ``Treatment`` with the English text and the review marks the bot can show."""

    label_en: str = ""
    explanation_en: str = ""
    notes_ro: tuple[str, ...] = ()
    notes_en: tuple[str, ...] = ()
    rule_confidence: str = "C2"  # C2, C1 or UNCONFIRMED, from the legal notes
    needs_review: bool = False  # show "de verificat"
    tax_year: int = 0
    asset_value: Decimal | None = None  # entry value compared with the fixed-asset threshold
    needs_share: bool = False  # "mixed" was chosen and the law gives no percentage
    doc_notes_ro: tuple[str, ...] = ()  # what the document type can and cannot support
    doc_notes_en: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Match:
    category: str
    length: int
    keyword: str


@lru_cache(maxsize=8)
def _keyword_index(year: int) -> tuple[tuple[re.Pattern[str], str, str], ...]:
    rules = load_rules(year)
    index = []
    for category in rules.categories.values():
        for keyword in (*category.keywords_ro, *category.keywords_en):
            index.append((_pattern(keyword), category.key, normalize_text(keyword.rstrip("*"))))
    return tuple(index)


def _pattern(keyword: str) -> re.Pattern[str]:
    prefix = keyword.endswith("*")
    body = re.escape(normalize_text(keyword.rstrip("*")))
    tail = r"[a-z0-9]*" if prefix else ""
    return re.compile(rf"(?<![a-z0-9]){body}{tail}(?![a-z0-9])")


@lru_cache(maxsize=8)
def _hint_patterns(year: int) -> dict[str, tuple[re.Pattern[str], ...]]:
    rules = load_rules(year)
    business = (*rules.hints.get("business_ro", ()), *rules.hints.get("business_en", ()))
    personal = (*rules.hints.get("personal_ro", ()), *rules.hints.get("personal_en", ()))
    return {
        "business": tuple(_pattern(word) for word in business),
        "personal": tuple(_pattern(word) for word in personal),
    }


def _entry_text(entry: Entry) -> str:
    parts = [entry.description or "", entry.counterparty or ""]
    text = normalize_text(" ".join(parts))
    return text or normalize_text(entry.raw or "")


def _best_matches(text: str, year: int) -> list[_Match]:
    """Best keyword per category, longest first (ties keep the rule-data order)."""
    best: dict[str, _Match] = {}
    for pattern, category, keyword in _keyword_index(year):
        if pattern.search(text):
            current = best.get(category)
            if current is None or len(keyword) > current.length:
                best[category] = _Match(category, len(keyword), keyword)
    return sorted(best.values(), key=lambda m: -m.length)


def _rules_for(year: int | None) -> Rules:
    if year:
        return load_rules(year)
    return load_rules(max(available_years()))


def classify(entry: Entry, profile: Profile) -> ClassifiedTreatment:
    """Category and tax treatment of one entry, with a question when business use is unclear."""
    rules = load_rules(profile.tax_year)
    if entry.kind == "income":
        return _income(rules, profile)

    text = _entry_text(entry)
    matches = _best_matches(text, rules.tax_year)
    hints = _hint_patterns(rules.tax_year)
    says_business = any(p.search(text) for p in hints["business"])
    says_personal = any(p.search(text) for p in hints["personal"])

    if not matches:
        if says_personal and not says_business:
            category = rules.categories.get(PERSONAL_CATEGORY, rules.categories[FALLBACK_UNKNOWN])
            confidence = Decimal("0.750")
        else:
            category = rules.categories[FALLBACK_UNKNOWN]
            confidence = Decimal("0.300")
        ambiguous = False
    else:
        top = _prefer_barred(matches, rules)
        category = rules.categories[top.category]
        confidence = Decimal("0.900") if top.length >= 5 else Decimal("0.750")
        ambiguous = any(
            other.length == top.length and _differs(rules.categories[other.category], category)
            for other in matches[1:]
        )
        if ambiguous:
            confidence = Decimal("0.500")

    treatment = _from_category(rules, category, confidence)
    treatment = _apply_fixed_asset(treatment, rules, category, entry, profile)

    if says_personal and not says_business:
        # The user said it is personal: nothing is deducted, whatever the category.
        if treatment.deductibility != "none" or treatment.question_ro is not None:
            treatment = _answer(treatment, "personal", None, rules)
    elif (
        says_business and not says_personal and category.ask_business_use and category.hints_resolve
    ):
        treatment = _answer(treatment, "business", None, rules)

    if treatment.confidence < LOW_CONFIDENCE and treatment.question_ro is None:
        treatment = replace(
            treatment,
            question_ro=(
                f"Am încadrat cheltuiala la «{treatment.label_ro}», dar nu sunt sigur. "
                "Este pentru activitate, mixtă sau personală?"
            ),
            question_en=(
                f"I filed this under '{treatment.label_en}', but I am not sure. "
                "Is it for your business, mixed, or personal?"
            ),
        )
    notes = _document_notes(entry, treatment, rules)
    treatment = replace(
        treatment,
        doc_notes_ro=tuple(ro for ro, _ in notes),
        doc_notes_en=tuple(en for _, en in notes),
    )
    return _with_text(treatment, rules)


def _prefer_barred(matches: list[_Match], rules: Rules) -> _Match:
    """A category that is non-deductible whatever the purpose wins over a deductible one.

    Exception: its keyword is only a part of the longer phrase that matched ("cadou" inside
    "cadou client"), where the longer phrase is the more specific reading.
    """
    top = matches[0]
    for match in matches:
        category = rules.categories[match.category]
        barred = category.deductibility == "none" and not category.ask_business_use
        if barred and match.keyword not in top.keyword:
            return match
        if barred:
            break
    return top


def _differs(a: Category, b: Category) -> bool:
    return (a.deductibility, a.default_share, a.cap_key) != (
        b.deductibility,
        b.default_share,
        b.cap_key,
    )


def _income(rules: Rules, profile: Profile) -> ClassifiedTreatment:
    row = rules.row("income_activity")
    note_ro = note_en = ""
    if profile.vat_payer:
        note_ro = " " + rules.vat["payer_net_of_vat"].note_ro
        note_en = " " + rules.vat["payer_net_of_vat"].note_en
    return ClassifiedTreatment(
        category=INCOME_CATEGORY,
        label_ro="Venit din activitate",
        label_en="Business income",
        deductibility="none",
        share=ZERO,
        confidence=Decimal("0.900"),
        source=f"{row['legal_ref']} [C2]",
        explanation_ro="Încasare: se înregistrează ca venit brut." + note_ro,
        explanation_en="Receipt: recorded as gross income." + note_en,
        rule_confidence="C2",
        tax_year=rules.tax_year,
    )


def _from_category(rules: Rules, category: Category, confidence: Decimal) -> ClassifiedTreatment:
    ask = category.ask_business_use
    return ClassifiedTreatment(
        category=category.key,
        label_ro=category.label_ro,
        label_en=category.label_en,
        deductibility=category.deductibility,  # type: ignore[arg-type]
        share=category.default_share,
        cap_key=category.cap_key,
        confidence=confidence,
        question_ro=category.question_ro if ask else None,
        question_en=category.question_en if ask else None,
        source=f"{category.legal_ref} [{category.confidence}]",
        rule_confidence=category.confidence,
        needs_review=category.needs_review,
        tax_year=rules.tax_year,
    )


def _entry_value(entry: Entry, profile: Profile) -> Decimal:
    if profile.vat_payer and entry.vat_amount is not None:
        return entry.amount - entry.vat_amount
    return entry.amount


def _apply_fixed_asset(
    treatment: ClassifiedTreatment,
    rules: Rules,
    category: Category,
    entry: Entry,
    profile: Profile,
) -> ClassifiedTreatment:
    """Send durable goods at or above the threshold to depreciation."""
    if category.asset_class is None:
        return treatment
    if (entry.currency or "RON").upper() not in ("RON", "LEI"):
        return replace(treatment, asset_value=None, needs_review=True)
    value = _entry_value(entry, profile)
    if value >= rules.fixed_asset_threshold:
        return replace(
            treatment,
            deductibility="depreciation",
            cap_key=None,
            asset_value=value,
            needs_review=True,
        )
    if category.deductibility == "depreciation":
        # A vehicle below the threshold: the notes do not say how to treat it.
        return replace(
            treatment, deductibility="none", share=ZERO, asset_value=value, needs_review=True
        )
    disputed = (
        entry.date is not None
        and rules.disputed_from is not None
        and rules.disputed_to is not None
        and rules.disputed_from <= entry.date <= rules.disputed_to
        and value >= rules.fixed_asset_previous_threshold
    )
    return replace(treatment, asset_value=value, needs_review=treatment.needs_review or disputed)


def apply_answer(
    treatment: Treatment,
    answer: str,
    share: Decimal | None = None,
    *,
    profile: Profile | None = None,
) -> ClassifiedTreatment:
    """Apply one of the three button answers: "business", "mixed" or "personal".

    ``share`` (0..1) is the business part for "mixed" when the law gives no percentage;
    without it the result keeps a follow-up question and deducts nothing yet.
    """
    key = ANSWERS.get(normalize_text(answer))
    if key is None:
        raise ValueError(f"Unknown answer {answer!r}: expected business, mixed or personal")
    if share is not None and not ZERO <= share <= ONE:
        raise ValueError("share must be between 0 and 1")
    year = profile.tax_year if profile else getattr(treatment, "tax_year", 0)
    rules = _rules_for(year)
    result = _answer(_as_classified(treatment, rules), key, share, rules)
    return _with_text(result, rules)


def _as_classified(treatment: Treatment, rules: Rules) -> ClassifiedTreatment:
    if isinstance(treatment, ClassifiedTreatment):
        return treatment
    category = rules.categories.get(treatment.category)
    return ClassifiedTreatment(
        category=treatment.category,
        label_ro=treatment.label_ro,
        label_en=category.label_en if category else treatment.label_ro,
        deductibility=treatment.deductibility,
        share=treatment.share,
        cap_key=treatment.cap_key,
        confidence=treatment.confidence,
        question_ro=treatment.question_ro,
        question_en=treatment.question_en,
        source=treatment.source,
        explanation_ro=treatment.explanation_ro,
        rule_confidence=category.confidence if category else "UNCONFIRMED",
        needs_review=category.needs_review if category else True,
        tax_year=rules.tax_year,
    )


def _answer(
    treatment: ClassifiedTreatment, answer: str, share: Decimal | None, rules: Rules
) -> ClassifiedTreatment:
    category = rules.categories.get(treatment.category)
    answered = replace(
        treatment,
        question_ro=None,
        question_en=None,
        confidence=Decimal("0.950"),
        needs_share=False,
    )
    if category is None or treatment.category == INCOME_CATEGORY:
        return answered
    is_asset = treatment.deductibility == "depreciation"

    if answer == "personal":
        return replace(answered, deductibility="none", share=ZERO, cap_key=None)

    barred = category.deductibility == "none" and not category.ask_business_use
    if barred and not category.personal:
        # Not deductible by law whatever the purpose (fines, donations, income tax...).
        return replace(answered, deductibility="none", share=ZERO, cap_key=None)

    target_key = category.business_category or (FALLBACK_BUSINESS if barred else category.key)
    target = rules.categories[target_key]
    moved = replace(
        answered,
        category=target.key,
        label_ro=target.label_ro,
        label_en=target.label_en,
        source=f"{target.legal_ref} [{target.confidence}]",
        rule_confidence=target.confidence,
        needs_review=target.needs_review or (is_asset and treatment.needs_review),
    )
    if answer == "business":
        if is_asset:
            return replace(moved, share=ONE)
        if target.cap_key:
            return replace(moved, deductibility="limited", share=ONE, cap_key=target.cap_key)
        deductibility = target.business_deductibility or "full"
        return replace(moved, deductibility=deductibility, share=ONE, cap_key=None)

    # mixed
    mixed = share if share is not None else category.mixed_share
    cap_key = None if is_asset else target.cap_key
    deductibility = "depreciation" if is_asset else "limited"
    if mixed is None:
        return replace(
            moved,
            deductibility=deductibility,
            share=ZERO,
            cap_key=cap_key,
            needs_share=True,
            question_ro=(
                f"Ce procent din «{target.label_ro}» este pentru activitate? Legea nu dă un "
                "procent fix: folosește partea reală (de exemplu suprafața folosită pentru "
                "lucru). Răspunde cu un număr, de exemplu 30%."
            ),
            question_en=(
                f"What percentage of '{target.label_en}' is for your business? The law gives no "
                "fixed percentage: use the real share (for example the surface used for work). "
                "Reply with a number, for example 30%."
            ),
        )
    return replace(moved, deductibility=deductibility, share=mixed, cap_key=cap_key)


def parse_share(text: str) -> Decimal | None:
    """Read "30%", "30" or "0,3" as a share between 0 and 1; None when it is not one."""
    found = re.search(r"\d+(?:[.,]\d+)?", text or "")
    if not found:
        return None
    try:
        number = Decimal(found.group(0).replace(",", "."))
    except InvalidOperation:
        return None
    if "%" in text or number > ONE:
        number = number / Decimal(100)
    return number if ZERO <= number <= ONE else None


def _document_notes(
    entry: Entry, treatment: ClassifiedTreatment, rules: Rules
) -> tuple[tuple[str, str], ...]:
    """Notes on whether the document can support a deduction."""
    might_deduct = treatment.deductibility != "none" or treatment.question_ro is not None
    if not might_deduct:
        return ()
    notes = []
    documents = rules.documents
    if entry.doc_type == "bon":
        rule = documents["bon_simplified_invoice"]
        notes.append((rule.note_ro, rule.note_en))
    elif entry.doc_type in ("chitanta", "extras"):
        rule = documents["payment_proof_only"]
        notes.append((rule.note_ro, rule.note_en))
    elif entry.doc_type in (None, "other"):
        rule = documents["missing_document"]
        notes.append((rule.note_ro, rule.note_en))
    return tuple(notes)


def _with_text(treatment: ClassifiedTreatment, rules: Rules) -> ClassifiedTreatment:
    """Write the Romanian and English explanation from the final state."""
    if treatment.category == INCOME_CATEGORY:
        return treatment
    category = rules.categories.get(treatment.category)
    head_ro, head_en = _headline(treatment, rules, category)
    notes_ro: list[str] = []
    notes_en: list[str] = []
    if category is not None and category.note_ro:
        notes_ro.append(category.note_ro)
        notes_en.append(category.note_en)
    if category is not None and category.asset_class and treatment.deductibility != "none":
        ro, en = _asset_notes(treatment, rules)
        notes_ro.extend(ro)
        notes_en.extend(en)
    if treatment.deductibility != "none" or treatment.question_ro is not None:
        notes_ro.extend(treatment.doc_notes_ro)
        notes_en.extend(treatment.doc_notes_en)
    if treatment.needs_review:
        notes_ro.append(
            "De verificat: regula nu este confirmată pe textul oficial sau depinde de o "
            "alegere a ta."
        )
        notes_en.append(
            "To be checked (de verificat): the rule is not confirmed against the official text or "
            "depends on a choice of yours."
        )
    return replace(
        treatment,
        explanation_ro=" ".join([head_ro, *notes_ro]),
        explanation_en=" ".join([head_en, *notes_en]),
        notes_ro=tuple(notes_ro),
        notes_en=tuple(notes_en),
    )


def _headline(
    treatment: ClassifiedTreatment, rules: Rules, category: Category | None
) -> tuple[str, str]:
    pending = treatment.question_ro is not None
    share = treatment.share
    if treatment.deductibility == "depreciation":
        value = treatment.asset_value
        if value is not None:
            ro = (
                f"Mijloc fix: valoarea de {fmt_ro(value)} lei este cel puțin pragul de "
                f"{fmt_ro(rules.fixed_asset_threshold)} lei, deci se deduce prin amortizare, nu "
                "la plată."
            )
            en = (
                f"Fixed asset: the value of {fmt_en(value)} lei is at or above the "
                f"{fmt_en(rules.fixed_asset_threshold)} lei threshold, so it is deducted through "
                "depreciation, not when paid."
            )
        else:
            ro = "Mijloc fix: se deduce prin amortizare, nu la plată."
            en = "Fixed asset: deducted through depreciation, not when paid."
        if share < ONE:
            ro += f" Partea pentru activitate: {fmt_percent(share)}."
            en += f" Business share: {fmt_percent(share, 'en')}."
    elif treatment.deductibility == "none":
        ro, en = "Nedeductibilă.", "Not deductible."
    elif treatment.cap_key and treatment.cap_key in rules.caps:
        cap = rules.caps[treatment.cap_key]
        ro = f"Deductibilă limitat, în plafonul anual «{cap.label_ro}»."
        en = f"Limited deductibility, within the yearly cap '{cap.label_en}'."
        if share < ONE:
            ro += f" Partea pentru activitate: {fmt_percent(share)}."
            en += f" Business share: {fmt_percent(share, 'en')}."
    elif share >= ONE:
        ro, en = "Deductibilă integral.", "Fully deductible."
    else:
        ro = f"Deductibilă {fmt_percent(share)}."
        en = f"{fmt_percent(share, 'en')} deductible."
    if pending:
        if share > ZERO and treatment.deductibility != "none":
            ro += " Până răspunzi, rămâne așa."
            en += " Until you answer, it stays like this."
        else:
            ro = "Până răspunzi, nu se deduce nimic."
            en = "Until you answer, nothing is deducted."
            if treatment.deductibility == "depreciation":
                ro = "Mijloc fix (se deduce prin amortizare). " + ro
                en = "Fixed asset (deducted through depreciation). " + en
    return ro, en


def _asset_notes(treatment: ClassifiedTreatment, rules: Rules) -> tuple[list[str], list[str]]:
    category = rules.categories[treatment.category]
    asset = rules.asset_classes[category.asset_class] if category.asset_class else None
    ro: list[str] = []
    en: list[str] = []
    if treatment.deductibility == "depreciation" and asset is not None:
        ro.append(
            f"Amortizare liniară pe {asset.default_life_years} ani (interval din catalog: "
            f"{asset.life_years_min}–{asset.life_years_max} ani; durata o alegi tu), începând cu "
            "luna următoare punerii în funcțiune."
        )
        en.append(
            f"Straight-line depreciation over {asset.default_life_years} years (catalogue range: "
            f"{asset.life_years_min}–{asset.life_years_max} years; you choose the life), starting "
            "the month after the asset is put into use."
        )
        if asset.car_cap:
            cap = fmt_ro(rules.car_monthly_cap)
            ro.append(f"Amortizarea este plafonată la {cap} lei pe lună.")
            en.append(f"Depreciation is capped at {fmt_en(rules.car_monthly_cap)} lei a month.")
    elif treatment.asset_value is None:
        ro.append(
            f"Plata este în valută: dacă valoarea în lei este de cel puțin "
            f"{fmt_ro(rules.fixed_asset_threshold)} lei, bunul este mijloc fix și se amortizează."
        )
        en.append(
            f"Paid in foreign currency: if the value in lei is at least "
            f"{fmt_en(rules.fixed_asset_threshold)} lei, the item is a fixed asset and is "
            "depreciated."
        )
    elif (
        rules.disputed_info is not None
        and treatment.needs_review
        and treatment.asset_value >= rules.fixed_asset_previous_threshold
        and not category.needs_review
    ):
        ro.append(rules.disputed_info.note_ro)
        en.append(rules.disputed_info.note_en)
    return ro, en
