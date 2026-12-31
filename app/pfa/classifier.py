"""Picks the tax treatment of one expense from its text. Deterministic, no network.

All tax knowledge lives in the rule data (``app/pfa/rules/<year>.json``); this module
only matches text to a category and applies what the data says. It never raises the
deduction on its own: when business use is unclear the provisional treatment is the
conservative one and a question is returned for the user.
"""

import re
from dataclasses import dataclass, replace
from datetime import date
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
from app.pfa.rules_money import fmt_en, fmt_percent, fmt_ro, round_lei
from app.pfa.types import Entry, Profile, Treatment

ZERO = Decimal(0)
ONE = Decimal(1)
LOW_CONFIDENCE = Decimal("0.600")
PERSONAL_CATEGORY = "personale"
INCOME_CATEGORY = "venit"

PERSONAL_PAID_SOURCE = "Cod fiscal art. 68 alin. (7) lit. a); OMFP 170/2015 cap. V"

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
    # A durable good or a service, asked when an unrecognised expense of at least the
    # fixed-asset threshold is said to be for the business.
    "asset": "asset",
    "service": "service",
    # "Altceva, pentru activitate": none of the offered categories. Filed with the deduction
    # held back (nothing deducted) and flagged, never deducted in full without a category.
    "other": "other",
    "altceva": "other",
}
LIFE_PREFIX = "life:"  # "life:3": the useful life in years chosen for a fixed asset
DROP = "drop"  # the choice "do not file it"; handled by the bot, never by apply_answer
# "Personal, paid from the PFA's cash or bank account": a movement of the business's money,
# filed in the journal as a non-deductible payment (OMFP 170/2015 cap. V).
PAID_FROM_BUSINESS = "private_pfa"
CATEGORY_PREFIX = "category:"  # "category:contributie_profesionala": the reading chosen
OTHER = "other"
NO_INTEREST = "no_interest"  # a loan instalment filed whole, as non-deductible
NOT_EXPENSE = "not_expense"  # "this is not an expense": handled by the bot, never filed
# Offered when an expense was not recognised and the user says it is for the activity: the
# chosen category's own rule then applies.
COMMON_CATEGORIES = ("consumabile", "servicii_terti", "software", "publicitate", "deplasare")
HELD_BACK_RO = (
    "Deducere reținută: 0 lei dedus acum. Natura cheltuielii nu a fost recunoscută; apare la "
    "«de verificat» în /registru. Ca să o deduci, șterge înregistrarea și trimite-o din nou "
    "cu o descriere mai clară sau întreabă contabilul."
)
HELD_BACK_EN = (
    "Deduction held back: nothing is deducted for now. The nature of the expense was not "
    "recognised; it is listed under 'to check' in /registru. To deduct it, remove the record "
    "and send it again with a clearer description, or ask your accountant."
)
MAX_LIFE_CHOICES = 8


@dataclass(frozen=True)
class ClassifiedTreatment(Treatment):
    """A ``Treatment`` (which carries the English text, ``needs_review`` and ``needs_share``)
    with the notes and marks specific to the Romanian rules."""

    notes_ro: tuple[str, ...] = ()
    notes_en: tuple[str, ...] = ()
    rule_confidence: str = "C2"  # C2, C1 or UNCONFIRMED, from the legal notes
    tax_year: int = 0
    asset_value: Decimal | None = None  # entry value compared with the fixed-asset threshold
    doc_notes_ro: tuple[str, ...] = ()  # what the document type can and cannot support
    doc_notes_en: tuple[str, ...] = ()
    # Personal spending is not an operation of the business: the bot does not file the
    # record unless the user says it was for the activity.
    personal_use: bool = False
    # One-tap answers to ``question_ro``: (answer for ``apply_answer``, Romanian, English).
    # Empty: the bot shows its usual business / mixed / personal buttons.
    choices: tuple[tuple[str, str, str], ...] = ()
    # Fixed assets: the life and commissioning date stated in the message or chosen.
    useful_life_years: int | None = None
    put_into_use: date | None = None
    entry_value: Decimal | None = None  # the amount compared with the fixed-asset threshold
    no_document: bool = False  # the user said there is no supporting document
    # Personal spending paid from the PFA's money: in the journal, never deductible.
    paid_from_business: bool = False
    # Not recognised, "something else, for the activity": filed, nothing deducted, flagged.
    held_back: bool = False
    # A loan instalment given as one amount: the bot asks how much of it is interest.
    asks_interest: bool = False
    # VAT payer: the VAT taken out of an amount stated "cu TVA" (None: stated by the user or
    # not known), whether it was computed from a rate, and whether it is unknown.
    vat_amount: Decimal | None = None
    vat_computed: bool = False
    vat_rate: Decimal | None = None
    vat_unknown: bool = False
    # Short lines the bot shows under the filed record (Romanian, English).
    reply_notes_ro: tuple[str, ...] = ()
    reply_notes_en: tuple[str, ...] = ()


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
        for lang, keywords in (("ro", category.keywords_ro), ("en", category.keywords_en)):
            for keyword in keywords:
                plain = normalize_text(keyword.rstrip("*"))
                index.append((_pattern(keyword, lang), category.key, plain))
    return tuple(index)


# Romanian nouns are written with the article and the case at the end ("laptopul",
# "telefonului", "mașina", "asigurării", "abonamente"): a keyword also matches these forms.
_RO_ENDINGS = "ul|ului|u|a|ei|i|ii|e|le|lor|uri|urile|urilor|ile|ilor|ele|elor"
_RO_A_ENDINGS = "a|e|ei|i|ii|ele|elor|ile|ilor"
_RO_E_ENDINGS = "e|ea|ei|i|ii|a|le|lor|ile|ilor|ele|elor"
MIN_INFLECTED = 4  # shorter words ("cas", "pc", "bar") are matched exactly


def _word_pattern(word: str, lang: str) -> str:
    if len(word) < MIN_INFLECTED or not word.isalpha():
        return re.escape(word)
    if lang == "en":
        return re.escape(word) + "(?:s|es)?"
    if word[-1] == "a":
        return re.escape(word[:-1]) + f"(?:{_RO_A_ENDINGS})"
    if word[-1] == "e":
        return re.escape(word[:-1]) + f"(?:{_RO_E_ENDINGS})"
    return re.escape(word) + f"(?:{_RO_ENDINGS})?"


def _pattern(keyword: str, lang: str = "") -> re.Pattern[str]:
    """Whole-word match of a keyword; ``lang`` "ro"/"en" also accepts inflected forms."""
    prefix = keyword.endswith("*")
    words = normalize_text(keyword.rstrip("*")).split()
    if lang:
        body = " ".join(_word_pattern(word, lang) for word in words)
    else:
        body = re.escape(" ".join(words))
    tail = r"[a-z0-9]*" if prefix else ""
    return re.compile(rf"(?<![a-z0-9]){body}{tail}(?![a-z0-9])")


@lru_cache(maxsize=8)
def _hint_patterns(year: int) -> dict[str, tuple[re.Pattern[str], ...]]:
    rules = load_rules(year)
    business = (*rules.hints.get("business_ro", ()), *rules.hints.get("business_en", ()))
    personal = (*rules.hints.get("personal_ro", ()), *rules.hints.get("personal_en", ()))
    groups = {"business": business, "personal": personal}
    for name in ("mixed", "no_document", "family", "vat_included", "vat_extra", "no_vat"):
        groups[name] = (*rules.hints.get(f"{name}_ro", ()), *rules.hints.get(f"{name}_en", ()))
    return {name: tuple(_pattern(word) for word in words) for name, words in groups.items()}


@lru_cache(maxsize=8)
def _variant_patterns(year: int) -> dict[str, dict[str, tuple[re.Pattern[str], ...]]]:
    """Per category with a second reading: the words that settle it either way."""
    out: dict[str, dict[str, tuple[re.Pattern[str], ...]]] = {}
    for category in load_rules(year).categories.values():
        if category.variant is None:
            continue
        out[category.key] = {
            side: tuple(
                _pattern(word, lang)
                for lang in ("ro", "en")
                for word in category.variant.get(f"{side}_words_{lang}", ())
            )
            for side in ("other", "this")
        }
    return out


# "folosită și, uneori, personal", "for work and sometimes for the family": mixed use.
_AND_PERSONAL = re.compile(
    r"(?<![a-z0-9])(?:si|and|dar si|cat si|but also|also|as well as)(?: [a-z0-9]+){0,4}? "
    r"(?:personal[a-z]*|famili[a-z]*|privat[a-z]*|family|private[a-z]*)(?![a-z0-9])"
)
_VAT_RATE = re.compile(
    r"(?:tva|vat)(?: inclus[aă]?| included| incl\.?)?\W{0,3}(?:de |of |la |at )?(\d{1,2})\s?"
    r"(?:%|la suta|percent)"
    r"|(\d{1,2})\s?(?:%|la suta|percent)\s?(?:tva|vat)"
)
# "am scos 500 lei din cont pentru mine", "took 300 out for myself": the owner takes money
# out of the business. The words between the verb and "pentru mine" are the amount.
_OWNER_WITHDRAWAL = re.compile(
    r"(?<![a-z0-9])(?:scos|retras|ridicat|luat|transferat|virat|mutat|withdrew|withdrawn"
    r"|took out|took|drew|transferred|moved)(?: [a-z0-9]+){0,8}? "
    r"(?:pentru mine|pentru uz personal|in interes personal|pentru cheltuieli personale"
    r"|pentru familie|pentru acasa|in contul (?:meu )?personal|for myself|for me"
    r"|for personal use|to my personal account|for the family)(?![a-z0-9])"
)
_VAT_PLUS = re.compile(r"\+\s?(?:tva|vat)\b")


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


def _hint_text(entry: Entry) -> str:
    """Everything the user wrote: hints may sit outside the cleaned description."""
    return normalize_text(
        " ".join([entry.description or "", entry.counterparty or "", entry.raw or ""])
    )


_SHARE_WORDS = (
    (re.compile(r"\b(?:trei sferturi|three quarters)\b"), Decimal("0.75")),
    (re.compile(r"\b(?:jumatate|jumate|half)\b"), Decimal("0.50")),
    (re.compile(r"\b(?:o treime|a third|one third)\b"), Decimal("0.3333")),
    (re.compile(r"\b(?:un sfert|a quarter|one quarter)\b"), Decimal("0.25")),
)
_PERCENT = re.compile(r"(\d{1,3})(?:[.,](\d{1,2}))?\s*(?:%|la suta|procente|percent)")
_FRACTION = re.compile(r"(?<![\d/.])([1-9])\s*/\s*([2-9]|10)(?![\d/.])")
# "12 mp din 60 mp", "15 sqm out of 75": the part of the surface used for the activity.
_SURFACE = re.compile(
    r"(?<![\d.,])(\d{1,4}(?:[.,]\d{1,2})?) ?(?:mp|m2|m²|metri p[aă]tra[tț]i|sqm|sq m"
    r"|square met(?:er|re)s) (?:din(?: cei| cele| totalul de)?|of|out of|dintr-un total de) "
    r"(\d{1,4}(?:[.,]\d{1,2})?)"
)
_NOT_A_SHARE = re.compile(r"(?:tva|vat|reducere|discount|dobanda|interest|comision)\W{0,3}$")
_PERSONAL_AFTER = re.compile(r"^\W{0,3}(?:\w+\W+){0,2}?personal")
_BUSINESS_AFTER = re.compile(
    r"^\W{0,3}(?:\w+\W+){0,3}?(?:activitate|pfa|business|birou|munca|lucru|serviciu|work)"
)


def share_in_text(text: str) -> Decimal | None:
    """The business part the user states in the message ("30%", "jumătate", "1/3"), if any.

    "60% personal" is read as 40% for the business. A percentage that belongs to VAT or a
    discount is not a share.
    """
    raw = (text or "").lower()
    plain = normalize_text(raw.replace("%", " la suta "))
    found = _PERCENT.search(plain)
    if found and not _NOT_A_SHARE.search(plain[: found.start()]):
        value = Decimal(f"{found.group(1)}.{found.group(2) or '0'}") / Decimal(100)
        if ZERO < value <= ONE:
            after = plain[found.end() :]
            personal = _PERSONAL_AFTER.search(after) and not _BUSINESS_AFTER.search(after)
            return ONE - value if personal else value
    for pattern, value in _SHARE_WORDS:
        if pattern.search(plain):
            return value
    surface = _SURFACE.search(raw)
    if surface:
        part, whole = (Decimal(g.replace(",", ".")) for g in surface.groups())
        if ZERO < part < whole:
            return (part / whole).quantize(Decimal("0.0001"))
    fraction = _FRACTION.search(raw)
    if fraction:
        top, bottom = int(fraction.group(1)), int(fraction.group(2))
        if top < bottom:
            return (Decimal(top) / Decimal(bottom)).quantize(Decimal("0.0001"))
    return None


_LIFE = re.compile(r"(?<!\d)(\d{1,2}) (?:de )?(?:ani|years?|yrs?)\b")
_NOT_A_LIFE = re.compile(r"(?:garantie|garantia|warranty|vechi de|old)\W{0,12}$")
_MONTHS = {
    "ianuarie": 1,
    "februarie": 2,
    "martie": 3,
    "aprilie": 4,
    "mai": 5,
    "iunie": 6,
    "iulie": 7,
    "august": 8,
    "septembrie": 9,
    "octombrie": 10,
    "noiembrie": 11,
    "decembrie": 12,
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_IN_USE = (
    r"(?:in functiune|in folosinta|in uz|into use|in use|into service|commissioned)"
    r"(?: (?:pe|la|din|in|de la|on|from|since|data de|pe data de))?"
)
_IN_USE_NUMERIC = re.compile(_IN_USE + r" (\d{1,2}) (\d{1,2}) (\d{4})\b")
_IN_USE_NAMED = re.compile(_IN_USE + r" (?:(\d{1,2}) )?(" + "|".join(_MONTHS) + r")(?: (\d{4}))?\b")


def stated_life_years(text: str) -> int | None:
    """The useful life the user states for a fixed asset ("amortizare 3 ani"), if any."""
    plain = normalize_text(text or "")
    for found in _LIFE.finditer(plain):
        if _NOT_A_LIFE.search(plain[: found.start()]):
            continue
        years = int(found.group(1))
        if 1 <= years <= 60:
            return years
    return None


def stated_put_into_use(text: str, default_year: int) -> date | None:
    """The commissioning date the user states ("pus în funcțiune 15.03.2026"), if any."""
    plain = normalize_text(text or "")
    try:
        found = _IN_USE_NUMERIC.search(plain)
        if found:
            return date(int(found.group(3)), int(found.group(2)), int(found.group(1)))
        found = _IN_USE_NAMED.search(plain)
        if found:
            year = int(found.group(3)) if found.group(3) else default_year
            return date(year, _MONTHS[found.group(2)], int(found.group(1) or 1))
    except ValueError:
        return None
    return None


def classify(entry: Entry, profile: Profile) -> ClassifiedTreatment:
    """Category and tax treatment of one entry, with a question when business use is unclear."""
    rules = load_rules(profile.tax_year)
    if entry.kind == "income":
        return _income(rules, profile)

    text = _entry_text(entry)
    everything = _hint_text(entry)
    matches = _best_matches(text, rules.tax_year)
    hints = _hint_patterns(rules.tax_year)
    entry, vat = _vat_from_text(entry, profile, rules, hints, everything)
    stated_share = share_in_text(entry.raw or entry.description or "")
    says_business = any(p.search(everything) for p in hints["business"])
    says_mixed = (
        stated_share is not None
        or any(p.search(everything) for p in hints["mixed"])
        or bool(_AND_PERSONAL.search(everything))
    )
    says_family = any(p.search(everything) for p in hints["family"])
    # "și personal" is mixed use, not personal use.
    says_personal = not says_mixed and any(p.search(everything) for p in hints["personal"])
    no_document = any(p.search(everything) for p in hints["no_document"])
    value = _entry_value(entry, profile)

    if not matches:
        # The pay verb is not part of the cleaned description ("am sponsorizat clubul", "am
        # donat ..."): a category that is never deductible is still recognised from the
        # whole message. This can only remove a deduction, never create one.
        matches = [
            m
            for m in _best_matches(everything, rules.tax_year)
            if rules.categories[m.category].deductibility == "none"
            and not rules.categories[m.category].ask_business_use
            and not rules.categories[m.category].personal
        ]
    variant_asked = False
    if not matches:
        if says_personal and not says_business:
            category = rules.categories.get(PERSONAL_CATEGORY, rules.categories[FALLBACK_UNKNOWN])
            confidence = Decimal("0.750")
        else:
            category = rules.categories[FALLBACK_UNKNOWN]
            confidence = Decimal("0.300")
        ambiguous = False
    else:
        top = _prefer_barred(matches, rules, says_business and not says_personal)
        category = rules.categories[top.category]
        if category.deductibility != "none" or category.ask_business_use:
            # The name of a professional body beats the general word "cotizație".
            named = next((m for m in matches if rules.categories[m.category].priority), None)
            if named is not None:
                top, category = named, rules.categories[named.category]
        if category.variant is not None:
            sides = _variant_patterns(rules.tax_year)[category.key]
            if any(p.search(everything) for p in sides["other"]):
                category = rules.categories[category.variant["category"]]
            elif not any(p.search(everything) for p in sides["this"]):
                variant_asked = True
        if category.asset_class and value < rules.fixed_asset_threshold:
            # "toner imprimantă", "hârtie imprimantă": the supply, not the machine.
            supply = next(
                (m for m in matches if rules.categories[m.category].overrides_assets), None
            )
            if supply is not None:
                top, category = supply, rules.categories[supply.category]
        confidence = Decimal("0.900") if top.length >= 5 else Decimal("0.750")
        ambiguous = any(
            other.length == top.length and _differs(rules.categories[other.category], category)
            for other in matches[1:]
        )
        if ambiguous:
            confidence = Decimal("0.500")

    if _OWNER_WITHDRAWAL.search(everything) and (not matches or category.personal):
        withdrawal = next((c for c in rules.categories.values() if c.journal_only), None)
        if withdrawal is not None:
            category, confidence, variant_asked = withdrawal, Decimal("0.900"), False

    treatment = _from_category(rules, category, confidence)
    treatment = replace(
        treatment,
        entry_value=value,
        useful_life_years=stated_life_years(entry.raw or entry.description or ""),
        put_into_use=stated_put_into_use(
            entry.raw or entry.description or "", (entry.date or date(rules.tax_year, 1, 1)).year
        ),
    )
    treatment = _apply_fixed_asset(treatment, rules, category, entry, profile)
    business_only = says_business and not says_personal and not says_mixed

    if category.journal_only:
        # An owner withdrawal or a loan instalment: money of the business that went out.
        # Filed in the journal as non-deductible, whatever the other words say.
        pass
    elif category.own_use_capped:
        # Deductible within its cap although paid for the taxpayer's own personal purpose;
        # only the taxpayer's own (not a family member's) counts.
        if says_family and not says_business:
            treatment = _looks_personal(treatment, own_use=True)
    elif category.personal and business_only and category.business_category:
        # A gift "for clients": the business reading of a personal word (protocol).
        treatment = _answer(treatment, "business", None, rules)
    elif category.personal or (says_personal and not says_business):
        treatment = _looks_personal(treatment)
    elif says_mixed and (category.ask_business_use or category.asset_class):
        if stated_share == ONE:
            treatment = _answer(treatment, "business", None, rules)
        else:
            treatment = _answer(treatment, "mixed", stated_share, rules)
    elif business_only and category.ask_business_use and category.hints_resolve:
        treatment = _answer(treatment, "business", None, rules)

    if variant_asked and treatment.question_ro is None:
        treatment = _ask_variant(treatment, category)
    if (
        category.journal_only
        and treatment.question_ro is None
        and _INSTALMENT.search(everything)
        and not _INTEREST_STATED.search(everything)
    ):
        treatment = _ask_interest(treatment)
    treatment = _apply_cap_start(treatment, rules, entry)
    if no_document and not treatment.personal_use:
        treatment = _without_document(treatment)
    if vat is not None:
        treatment = replace(treatment, **vat)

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
    return _with_text(_ask_life(treatment, rules), rules)


_PAID_HOW_RO = (
    "Dacă ai plătit-o din contul sau din casa PFA, o trec în Registrul-jurnal ca plată "
    "nedeductibilă (bani ai activității folosiți personal); dacă ai plătit-o din banii tăi "
    "personali, nu o trec deloc."
)
_PAID_HOW_EN = (
    "If you paid it from the PFA's bank account or cash, I file it in the journal as a "
    "non-deductible payment (business money used personally); if you paid it from your own "
    "money, I do not file it at all."
)
_PERSONAL_CHOICES = (
    (PAID_FROM_BUSINESS, "Personală, plătită din banii PFA", "Personal, paid from PFA money"),
    (DROP, "Personală, plătită din bani personali", "Personal, paid from my own money"),
)


def _looks_personal(treatment: ClassifiedTreatment, own_use: bool = False) -> ClassifiedTreatment:
    """Personal spending: nothing is deducted. Three answers: it was for the activity (the
    category's own rules then apply), personal but paid from the PFA's money (filed in the
    journal, non-deductible), or personal and paid privately (not filed).

    ``own_use``: a capped deduction that only the taxpayer's own subscription or policy gets.
    """
    if own_use:
        question_ro = (
            f"«{treatment.label_ro}» se deduce (în plafon) doar pentru titular, nu pentru "
            f"familie. Este al tău? {_PAID_HOW_RO}"
        )
        question_en = (
            f"'{treatment.label_en}' is deductible (within its cap) only for the taxpayer, "
            f"not for the family. Is it yours? {_PAID_HOW_EN}"
        )
        first = ("business", "Este al meu (titular)", "It is mine (the taxpayer)")
    else:
        question_ro = (
            f"Pare o cheltuială personală ({treatment.label_ro}): nu se deduce. A fost "
            f"totuși pentru activitate? {_PAID_HOW_RO}"
        )
        question_en = (
            f"This looks like personal spending ({treatment.label_en}): it is not "
            f"deductible. Was it for the business after all? {_PAID_HOW_EN}"
        )
        first = ("business", "E pentru activitate", "It is for the business")
    return replace(
        treatment,
        deductibility="none",
        share=ZERO,
        cap_key=None,
        personal_use=True,
        needs_share=False,
        question_ro=question_ro,
        question_en=question_en,
        choices=(first, *_PERSONAL_CHOICES),
    )


# A loan instalment given as one amount. The interest on a bank loan taken for the activity
# is an expense (Norme, Titlul IV, pct. 7 alin. (5) lit. e)); the principal is not (Cod
# fiscal art. 68 alin. (7) lit. g)).
_INSTALMENT = re.compile(
    r"(?<![a-z0-9])(?:rata|rate|ratei|ratele|instalment|installment|mortgage payment"
    r"|loan repayment|loan payment)(?![a-z0-9])"
)
_INTEREST_STATED = re.compile(
    r"(?<![a-z0-9])(?:dobanda|dobanzi|dobanzii|interest|principal|principalul)(?![a-z0-9])"
)


def _ask_interest(treatment: ClassifiedTreatment) -> ClassifiedTreatment:
    return replace(
        treatment,
        asks_interest=True,
        question_ro=(
            "Cât din rată este dobândă? Dobânda la un credit bancar luat pentru activitate se "
            "deduce (Norme metodologice, Titlul IV, pct. 7 alin. (5) lit. e)); suma împrumutată "
            "dată înapoi nu (Cod fiscal art. 68 alin. (7) lit. g)). Scrie suma dobânzii, de "
            "exemplu 300, sau alege răspunsul de mai jos."
        ),
        question_en=(
            "How much of the instalment is interest? Interest on a bank loan taken for the "
            "business is deductible (Norms, Title IV, pct. 7 (5) e)); the principal paid back "
            "is not (Fiscal Code art. 68 (7) g)). Type the interest amount, for example 300, "
            "or choose the answer below."
        ),
        choices=(
            (
                NO_INTEREST,
                "Nu știu / fără dobândă: toată rata, nedeductibilă",
                "I don't know / no interest: the whole instalment, not deductible",
            ),
        ),
    )


def _ask_variant(treatment: ClassifiedTreatment, category: Category) -> ClassifiedTreatment:
    """Two readings of the same words (voluntary dues or a mandatory contribution): ask."""
    variant = category.variant or {}
    return replace(
        treatment,
        share=ZERO,
        question_ro=variant["question_ro"],
        question_en=variant["question_en"],
        choices=(
            (f"{CATEGORY_PREFIX}{variant['category']}", variant["other_ro"], variant["other_en"]),
            (f"{CATEGORY_PREFIX}{category.key}", variant["this_ro"], variant["this_en"]),
        ),
    )


def _vat_from_text(
    entry: Entry,
    profile: Profile,
    rules: Rules,
    hints: dict[str, tuple[re.Pattern[str], ...]],
    everything: str,
) -> tuple[Entry, dict[str, object] | None]:
    """VAT payer: the VAT inside an amount stated "cu TVA" / "with VAT".

    Deducted VAT is not an expense (OMFP 3254/2017 art. 5 alin. (6)), so the net amount is
    what counts. With no VAT amount in the message it is computed from the rate stated, or
    from the standard rate (Cod fiscal art. 291 alin. (1)), and marked to be checked; with
    no word about VAT at all nothing is assumed and the entry is marked instead.
    Returns the entry (with the VAT filled in when computed) and the marks for the treatment.
    """
    if not profile.vat_payer or entry.kind != "expense":
        return entry, None
    if (entry.currency or "RON").upper() not in ("RON", "LEI"):
        return entry, None
    if any(p.search(everything) for p in hints["no_vat"]):
        return entry, None
    raw = (entry.raw or entry.description or "").lower()
    included = any(p.search(everything) for p in hints["vat_included"])
    extra = any(p.search(everything) for p in hints["vat_extra"]) or bool(_VAT_PLUS.search(raw))
    if not included or extra:
        if entry.vat_amount is None:
            return entry, {"vat_unknown": True}
        return entry, None
    standard = Decimal(str(rules.raw["vat"]["standard_rate"]["rate"]))
    reduced = Decimal(str(rules.raw["vat"]["reduced_rate"]["rate"]))
    rate = standard
    stated = _VAT_RATE.search(raw)
    if stated:
        value = Decimal(stated.group(1) or stated.group(2)) / Decimal(100)
        if value in (standard, reduced):
            rate = value
    computed = round_lei(entry.amount * rate / (ONE + rate))
    if entry.vat_amount is None:
        entry = replace(entry, vat_amount=computed)
    elif entry.vat_amount != computed:
        return entry, None  # the user gave the VAT amount: nothing was computed
    return entry, {
        "vat_amount": computed,
        "vat_computed": True,
        "vat_rate": rate,
    }


def _apply_cap_start(
    treatment: ClassifiedTreatment, rules: Rules, entry: Entry
) -> ClassifiedTreatment:
    """A capped deduction that only exists for payments from a given date (PEPP: 1 March 2026)."""
    cap = rules.caps.get(treatment.cap_key) if treatment.cap_key else None
    if cap is None or cap.valid_from is None or entry.date is None:
        return treatment
    if entry.date >= cap.valid_from:
        return treatment
    return replace(treatment, deductibility="none", share=ZERO)


def _without_document(treatment: ClassifiedTreatment) -> ClassifiedTreatment:
    """The user said there is no document: nothing is deducted (art. 68 alin. (4) lit. a))."""
    return replace(
        treatment,
        deductibility="none",
        share=ZERO,
        cap_key=None,
        question_ro=None,
        question_en=None,
        choices=(),
        needs_share=False,
        needs_review=True,
        no_document=True,
    )


def _ask_life(treatment: ClassifiedTreatment, rules: Rules) -> ClassifiedTreatment:
    """A fixed asset with no stated life: ask for it once the other questions are settled."""
    if (
        treatment.deductibility != "depreciation"
        or treatment.question_ro is not None
        or treatment.useful_life_years is not None
    ):
        return treatment
    category = rules.categories.get(treatment.category)
    asset = rules.asset_classes.get(category.asset_class or "") if category else None
    if asset is None:
        return treatment
    years = list(range(asset.life_years_min, asset.life_years_max + 1))
    if len(years) < 2 or len(years) > MAX_LIFE_CHOICES:
        return treatment
    return replace(
        treatment,
        question_ro=(
            f"Mijloc fix ({asset.label_ro}): pe câți ani îl amortizezi? Catalogul dă "
            f"{asset.life_years_min}–{asset.life_years_max} ani; durata o alegi tu. Până "
            "răspunzi, nu se deduce nimic."
        ),
        question_en=(
            f"Fixed asset ({asset.label_en}): over how many years do you depreciate it? The "
            f"catalogue gives {asset.life_years_min}–{asset.life_years_max} years; you choose. "
            "Until you answer, nothing is deducted."
        ),
        choices=tuple((f"{LIFE_PREFIX}{n}", f"{n} ani", f"{n} years") for n in years),
    )


def _prefer_barred(matches: list[_Match], rules: Rules, says_business: bool = False) -> _Match:
    """A category that is non-deductible whatever the purpose wins over a deductible one.

    Exceptions: its keyword is only a part of the longer phrase that matched ("cadou" inside
    "cadou client"), where the longer phrase is the more specific reading; a personal
    category when the text says the expense is for the business; and a keyword of at most
    three letters ("pad") against a longer deductible match.
    """
    top = matches[0]
    for match in matches:
        category = rules.categories[match.category]
        barred = category.deductibility == "none" and not category.ask_business_use
        if not barred:
            continue
        if category.personal and says_business and match is not top:
            continue
        if match.length <= 3 and top.length > match.length:
            continue
        if match.keyword not in top.keyword:
            return match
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
        source=row["legal_ref"],
        explanation_ro="Încasare: se înregistrează ca venit brut." + note_ro,
        explanation_en="Receipt: recorded as gross income." + note_en,
        rule_confidence="CONFIRMED",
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
        source=category.legal_ref,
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
    if share is not None and not ZERO <= share <= ONE:
        raise ValueError("share must be between 0 and 1")
    year = profile.tax_year if profile else getattr(treatment, "tax_year", 0)
    rules = _rules_for(year)
    current = _as_classified(treatment, rules)
    if (answer or "").startswith(LIFE_PREFIX):
        result = _life_chosen(current, answer[len(LIFE_PREFIX) :], rules)
        return _with_text(result, rules)
    if answer == NO_INTEREST:
        result = replace(
            current, question_ro=None, question_en=None, choices=(), asks_interest=False
        )
        return _with_text(result, rules)
    if (answer or "").startswith(CATEGORY_PREFIX):
        result = _category_chosen(current, answer[len(CATEGORY_PREFIX) :], rules)
        return _with_text(_ask_life(result, rules), rules)
    key = (
        PAID_FROM_BUSINESS if answer == PAID_FROM_BUSINESS else ANSWERS.get(normalize_text(answer))
    )
    if key is None:
        raise ValueError(f"Unknown answer {answer!r}: expected business, mixed or personal")
    result = _answer(current, key, share, rules)
    if current.no_document and not result.personal_use:
        result = _without_document(result)
    return _with_text(_ask_life(result, rules), rules)


def _category_chosen(treatment: ClassifiedTreatment, key: str, rules: Rules) -> ClassifiedTreatment:
    """One of the two readings offered by ``_ask_variant`` (never any other category)."""
    current = rules.categories.get(treatment.category)
    offered = {treatment.category}
    if current is not None and current.variant is not None:
        offered.add(current.variant["category"])
    offered |= {
        other.key
        for other in rules.categories.values()
        if other.variant is not None and other.variant["category"] == treatment.category
    }
    from_fallback = treatment.category in (FALLBACK_BUSINESS, FALLBACK_UNKNOWN)
    if from_fallback:
        offered |= set(COMMON_CATEGORIES)
    if key not in offered or key not in rules.categories:
        raise ValueError(f"Unknown category choice {key!r}")
    target = rules.categories[key]
    if from_fallback:
        # The category named by the user: its own rule applies, with its own question.
        chosen = _from_category(rules, target, Decimal("0.900"))
        return replace(
            treatment,
            category=chosen.category,
            label_ro=chosen.label_ro,
            label_en=chosen.label_en,
            deductibility=chosen.deductibility,
            share=chosen.share,
            cap_key=chosen.cap_key,
            source=chosen.source,
            rule_confidence=chosen.rule_confidence,
            needs_review=chosen.needs_review,
            confidence=chosen.confidence,
            question_ro=chosen.question_ro,
            question_en=chosen.question_en,
            choices=(),
            held_back=False,
            personal_use=False,
        )
    return replace(
        treatment,
        category=target.key,
        label_ro=target.label_ro,
        label_en=target.label_en,
        deductibility=target.deductibility,  # type: ignore[arg-type]
        share=target.default_share,
        cap_key=target.cap_key,
        source=target.legal_ref,
        rule_confidence=target.confidence,
        needs_review=target.needs_review,
        confidence=Decimal("0.950"),
        question_ro=None,
        question_en=None,
        choices=(),
    )


def _life_chosen(treatment: ClassifiedTreatment, text: str, rules: Rules) -> ClassifiedTreatment:
    """The useful life tapped for a fixed asset; it must lie inside the catalogue range."""
    if not text.isdigit():
        raise ValueError(f"Unknown useful life {text!r}")
    years = int(text)
    category = rules.categories.get(treatment.category)
    asset = rules.asset_classes.get(category.asset_class or "") if category else None
    if asset is not None and not asset.life_years_min <= years <= asset.life_years_max:
        raise ValueError(
            f"A life of {years} years is outside {asset.life_years_min}–{asset.life_years_max}"
        )
    return replace(
        treatment, question_ro=None, question_en=None, choices=(), useful_life_years=years
    )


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
        choices=(),
        confidence=Decimal("0.950"),
        needs_share=False,
        personal_use=False,
    )
    if category is None or treatment.category == INCOME_CATEGORY:
        return answered
    threshold = rules.fixed_asset_threshold
    is_asset = treatment.deductibility == "depreciation" or (
        category.asset_class is not None
        and treatment.asset_value is not None
        and treatment.asset_value >= threshold
    )

    if answer == "asset":
        # A durable good outside the known classes: depreciated, never expensed at once.
        return replace(
            answered,
            deductibility="depreciation",
            share=ONE,
            cap_key=None,
            asset_value=treatment.entry_value,
            needs_review=True,
        )
    if answer == "service":
        # A service or consumables that the rules did not recognise: which category?
        return _ask_category(answered, rules)
    if answer == OTHER:
        target = rules.categories[FALLBACK_BUSINESS]
        return replace(
            answered,
            category=target.key,
            label_ro=target.label_ro,
            label_en=target.label_en,
            source=target.legal_ref,
            rule_confidence=target.confidence,
            deductibility="none",
            share=ZERO,
            cap_key=None,
            needs_review=True,
            held_back=True,
        )
    if answer == PAID_FROM_BUSINESS:
        # Personal, but paid from the PFA's money: a payment of the business that is not an
        # expense. In the journal, never deducted.
        return replace(
            answered,
            deductibility="none",
            share=ZERO,
            cap_key=None,
            paid_from_business=True,
            source=PERSONAL_PAID_SOURCE,
            rule_confidence="CONFIRMED",
            needs_review=False,
        )
    if answer == "personal":
        # Personal use is never deductible. Whether it is filed at all depends on whose
        # money paid for it: one more tap.
        return replace(
            answered,
            deductibility="none",
            share=ZERO,
            cap_key=None,
            personal_use=True,
            question_ro=f"Cheltuială personală: nu se deduce. {_PAID_HOW_RO}",
            question_en=f"Personal spending: not deductible. {_PAID_HOW_EN}",
            choices=_PERSONAL_CHOICES,
        )
    if answer == "business" and treatment.personal_use and not category.personal:
        # "It is for the activity" after the "looks personal" question: the category's own
        # rules apply again (vehicle 50% question, share question, cap, depreciation),
        # never 100% by default.
        restored = replace(
            answered,
            deductibility="depreciation" if is_asset else category.deductibility,
            share=ONE if is_asset else category.default_share,
            cap_key=None if is_asset else category.cap_key,
        )
        if category.ask_business_use:
            return replace(
                restored,
                confidence=Decimal("0.900"),
                question_ro=category.question_ro,
                question_en=category.question_en,
            )
        if category.cap_key or category.journal_only:
            return restored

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
        source=target.legal_ref,
        rule_confidence=target.confidence,
        needs_review=target.needs_review or (is_asset and treatment.needs_review),
    )
    if answer == "business":
        if is_asset:
            return replace(moved, deductibility="depreciation", share=ONE, cap_key=None)
        if target.cap_key:
            return replace(moved, deductibility="limited", share=ONE, cap_key=target.cap_key)
        value = treatment.entry_value
        if target.key == FALLBACK_BUSINESS and value is not None and value >= threshold:
            # Not recognised and at least the fixed-asset threshold: a durable good must be
            # depreciated, so ask instead of deducting the whole amount at once.
            return replace(
                moved,
                deductibility="none",
                share=ZERO,
                cap_key=None,
                needs_review=True,
                question_ro=(
                    f"Suma este de cel puțin {fmt_ro(threshold)} lei. Este un bun durabil "
                    "(echipament, utilaj, mobilier), care se deduce prin amortizare, sau un "
                    "serviciu ori consumabile?"
                ),
                question_en=(
                    f"The amount is at least {fmt_en(threshold)} lei. Is it a durable good "
                    "(equipment, machinery, furniture), which is deducted through "
                    "depreciation, or a service or consumables?"
                ),
                choices=(
                    ("asset", "Bun durabil (se amortizează)", "Durable good (depreciated)"),
                    ("service", "Serviciu sau consumabile", "Service or consumables"),
                ),
            )
        if target.key == FALLBACK_BUSINESS:
            # "For the activity" on something the rules did not recognise never becomes a
            # full deduction by itself: the user names the category, whose rule applies.
            return _ask_category(moved, rules)
        deductibility = target.business_deductibility or "full"
        return replace(moved, deductibility=deductibility, share=ONE, cap_key=None)

    # mixed: a statutory share (vehicles: 50%) wins over a stated one
    mixed = category.mixed_share if category.mixed_share is not None else share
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


def _ask_category(treatment: ClassifiedTreatment, rules: Rules) -> ClassifiedTreatment:
    """Not recognised but for the activity: offer the most common categories, "something
    else" (filed with the deduction held back) and "not an expense"."""
    target = rules.categories[FALLBACK_BUSINESS]
    choices = [
        (f"{CATEGORY_PREFIX}{key}", rules.categories[key].label_ro, rules.categories[key].label_en)
        for key in COMMON_CATEGORIES
        if key in rules.categories
    ]
    choices.append((OTHER, "Altceva, pentru activitate", "Something else, for the business"))
    choices.append(
        (
            NOT_EXPENSE,
            "Nu e o cheltuială (bani proprii, împrumut, transfer)",
            "Not an expense (own money, loan, transfer)",
        )
    )
    return replace(
        treatment,
        category=target.key,
        label_ro=target.label_ro,
        label_en=target.label_en,
        source=target.legal_ref,
        rule_confidence=target.confidence,
        deductibility="none",
        share=ZERO,
        cap_key=None,
        needs_review=True,
        confidence=Decimal("0.500"),
        question_ro=(
            "Nu am recunoscut ce este cheltuiala. Alege categoria, ca să aplic regula ei; la "
            "«Altceva» o trec cu deducerea reținută (0 lei dedus) și marcată de verificat."
        ),
        question_en=(
            "I did not recognise what this expense is. Choose its category so that its rule "
            "applies; with 'Something else' it is filed with the deduction held back (nothing "
            "deducted) and flagged to check."
        ),
        choices=tuple(choices),
    )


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
    asked = treatment.question_ro is not None and not treatment.personal_use
    if treatment.deductibility != "none" or asked:
        notes_ro.extend(treatment.doc_notes_ro)
        notes_en.extend(treatment.doc_notes_en)
    if treatment.no_document and "no_document" in rules.documents:
        notes_ro.append(rules.documents["no_document"].note_ro)
        notes_en.append(rules.documents["no_document"].note_en)
    cap = rules.caps.get(category.cap_key or "") if category is not None else None
    if cap is not None and cap.valid_from is not None and treatment.deductibility == "none":
        notes_ro.append(cap.note_ro)
        notes_en.append(cap.note_en)
    if (
        treatment.deductibility == "depreciation"
        and treatment.useful_life_years is None
        and (category is None or category.asset_class is None)
    ):
        notes_ro.append(
            "Nu cunosc durata de amortizare a acestui bun: nu se calculează amortizare până "
            "nu o spui. Șterge înregistrarea și trimite-o din nou cu durata, de exemplu "
            "«utilaj 8000 lei factură, amortizare 5 ani»."
        )
        notes_en.append(
            "I do not know the useful life of this item: no depreciation is computed until "
            "you state it. Remove the record and send it again with the life, for example "
            "'machine 8000 lei invoice, depreciation 5 years'."
        )
    reply_ro: list[str] = []
    reply_en: list[str] = []
    if treatment.held_back and treatment.question_ro is None:
        reply_ro.append(HELD_BACK_RO)
        reply_en.append(HELD_BACK_EN)
    if treatment.paid_from_business:
        reply_ro.append(
            "Plată personală din banii PFA: trecută în Registrul-jurnal, nedeductibilă "
            "(nu intră în Registrul de evidență fiscală)."
        )
        reply_en.append(
            "Personal payment from the PFA's money: filed in the journal, not deductible "
            "(it does not enter the fiscal register)."
        )
    might_deduct = treatment.deductibility != "none" or (
        treatment.question_ro is not None and not treatment.personal_use
    )
    if might_deduct and treatment.vat_computed and treatment.vat_amount is not None:
        net = treatment.entry_value
        rate = fmt_percent(treatment.vat_rate or ZERO)
        rate_en = fmt_percent(treatment.vat_rate or ZERO, "en")
        ro = f"Plătitor de TVA: din suma cu TVA am scos TVA {fmt_ro(treatment.vat_amount)} lei"
        en = f"VAT payer: I took VAT of {fmt_en(treatment.vat_amount)} lei out of the amount"
        ro += f" (cota {rate})"
        en += f" (rate {rate_en})"
        if net is not None:
            ro += f"; cheltuiala este {fmt_ro(net)} lei"
            en += f"; the expense is {fmt_en(net)} lei"
        ro += ". Verifică pe factură cota și dreptul de deducere."
        en += ". Check the rate and the right to deduct on the invoice."
        reply_ro.append(ro)
        reply_en.append(en)
        treatment = replace(treatment, needs_review=True)
    elif might_deduct and treatment.vat_unknown:
        reply_ro.append(rules.vat["unknown"].note_ro)
        reply_en.append(rules.vat["unknown"].note_en)
        treatment = replace(treatment, needs_review=True)
    notes_ro.extend(reply_ro)
    notes_en.extend(reply_en)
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
        reply_notes_ro=tuple(reply_ro),
        reply_notes_en=tuple(reply_en),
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
        years = treatment.useful_life_years or asset.default_life_years
        chosen_ro = "durata aleasă de tine" if treatment.useful_life_years else "durata o alegi tu"
        chosen_en = "the life you chose" if treatment.useful_life_years else "you choose the life"
        ro.append(
            f"Amortizare liniară pe {years} ani (interval din catalog: "
            f"{asset.life_years_min}–{asset.life_years_max} ani; {chosen_ro}), începând cu "
            "luna următoare punerii în funcțiune."
        )
        en.append(
            f"Straight-line depreciation over {years} years (catalogue range: "
            f"{asset.life_years_min}–{asset.life_years_max} years; {chosen_en}), starting "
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
