"""Moldovan tax rules as data: one JSON file per tax year, loaded and validated here.

Every rule carries its legal reference, its source and a confidence mark (C2 = two or
more independent extracts, C1 = one extract, UNCONFIRMED = not seen). The notes behind
the data were compiled from search extracts, not from the primary texts, so nothing is
"confirmed by law text". A rule whose ``value`` is null is unknown for that year: the
code computes nothing from it and the bot says the figure is not confirmed.

A year without a file raises ``RulesError``: another year's rules are never applied.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.pfa.rules import CONFIDENCE_LEVELS, RulesError

RULES_DIR = Path(__file__).resolve().parent
UNITS = ("lei", "rate", "day", "date", "text")
REGIMES = ("antreprenor", "activ_indep", "patenta", "ii", "cet18", "rezident_it_park")


@dataclass(frozen=True)
class Rule:
    key: str
    label_ro: str
    label_en: str
    value: str | None  # as written in the data; None: not known for this year
    unit: str
    legal_ref: str
    confidence: str
    source_url: str = ""
    note_ro: str = ""
    note_en: str = ""
    verify: bool = False

    @property
    def needs_review(self) -> bool:
        """True when the product must show "de verificat" next to this rule."""
        return self.verify or self.confidence == "UNCONFIRMED"

    @property
    def known(self) -> bool:
        return self.value is not None

    @property
    def number(self) -> Decimal | None:
        """The value as a number (lei, rate, day); None when unknown or not numeric."""
        if self.value is None or self.unit not in ("lei", "rate", "day"):
            return None
        return Decimal(self.value)

    @property
    def month_day(self) -> tuple[int, int] | None:
        """(month, day) of a yearly date rule written as "MM-DD"."""
        if self.value is None or self.unit != "date" or len(self.value) != 5:
            return None
        return int(self.value[:2]), int(self.value[3:])

    def ref(self, lang: str = "ro") -> str:
        """The legal reference with the confidence mark, as shown to the user."""
        mark = "de verificat" if lang != "en" else "to be checked"
        tail = f" [{self.confidence}]" + (f" ⚠ {mark}" if self.needs_review else "")
        return f"{self.legal_ref}{tail}"


@dataclass(frozen=True)
class MdRules:
    year: int
    research_date: str
    method_ro: str
    method_en: str
    package: dict[str, str]
    rules: dict[str, Rule]

    def rule(self, key: str) -> Rule:
        try:
            return self.rules[key]
        except KeyError:
            raise RulesError(f"MD {self.year}: no rule {key!r}") from None

    def number(self, key: str) -> Decimal | None:
        return self.rule(key).number

    def group(self, prefix: str) -> list[Rule]:
        return [rule for key, rule in self.rules.items() if key.split(".", 1)[0] == prefix]


def available_years() -> tuple[int, ...]:
    return tuple(sorted(int(p.stem) for p in RULES_DIR.glob("[0-9][0-9][0-9][0-9].json")))


def has_year(year: int) -> bool:
    return (RULES_DIR / f"{year}.json").is_file()


@lru_cache(maxsize=8)
def load_rules(year: int) -> MdRules:
    path = RULES_DIR / f"{year}.json"
    if not path.is_file():
        raise RulesError(f"No Moldovan tax rules for {year}: add {path.name}")
    return parse_rules(json.loads(path.read_text(encoding="utf-8")))


def parse_rules(data: dict[str, Any]) -> MdRules:
    """Validate the data: every rule has a reference, a known confidence and a sane value."""
    year = data.get("year")
    if not isinstance(year, int) or data.get("country") != "MD" or data.get("currency") != "MDL":
        raise RulesError("MD rules: year, country 'MD' and currency 'MDL' are required")
    raw = data.get("rules")
    if not isinstance(raw, dict) or not raw:
        raise RulesError(f"MD {year}: no rules")
    rules: dict[str, Rule] = {}
    for key, item in raw.items():
        where = f"MD {year}: {key}"
        for field in ("label_ro", "label_en", "legal_ref", "confidence", "unit"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise RulesError(f"{where}: {field} is required")
        if item["confidence"] not in CONFIDENCE_LEVELS:
            raise RulesError(f"{where}: unknown confidence {item['confidence']!r}")
        if item["unit"] not in UNITS:
            raise RulesError(f"{where}: unknown unit {item['unit']!r}")
        value = item.get("value")
        if value is not None:
            if not isinstance(value, str):
                raise RulesError(f"{where}: value must be a string or null (never a float)")
            if item["unit"] in ("lei", "rate", "day"):
                try:
                    number = Decimal(value)
                except InvalidOperation:
                    raise RulesError(f"{where}: {value!r} is not a number") from None
                if number < 0 or (item["unit"] == "rate" and number > 1):
                    raise RulesError(f"{where}: {value!r} is out of range")
        elif item["confidence"] != "UNCONFIRMED" and item["unit"] in ("lei", "rate", "day"):
            raise RulesError(f"{where}: a figure without a value must be UNCONFIRMED")
        rules[key] = Rule(
            key=key,
            label_ro=item["label_ro"],
            label_en=item["label_en"],
            value=value,
            unit=item["unit"],
            legal_ref=item["legal_ref"],
            confidence=item["confidence"],
            source_url=item.get("source_url", ""),
            note_ro=item.get("note_ro", ""),
            note_en=item.get("note_en", ""),
            verify=bool(item.get("verify", False)),
        )
    return MdRules(
        year=year,
        research_date=str(data.get("research_date", "")),
        method_ro=str(data.get("method_ro", "")),
        method_en=str(data.get("method_en", "")),
        package=dict(data.get("package") or {}),
        rules=rules,
    )
