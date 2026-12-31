"""Render the Moldovan rule data as a plain-language document.

    .venv/bin/python -m app.pfa.md.rules.doc > docs/md-tax-rules.md

The document lists every rule of every year with its value, legal reference, source and
confidence, so a person can check the data against the law texts.
"""

from __future__ import annotations

import sys
from decimal import Decimal

from app.pfa.md.regimes import LABELS
from app.pfa.md.rules import REGIMES, MdRules, Rule, available_years, load_rules

GROUPS: tuple[tuple[str, str], ...] = (
    ("income_tax", "Impozitul pe venit / Income tax"),
    ("exemption", "Scutiri personale / Personal exemptions"),
    ("vat", "TVA / VAT"),
    ("cnas", "Asigurări sociale (CNAS) / Social insurance"),
    ("aoam", "Asigurare medicală (AOAM) / Medical insurance"),
    ("fx", "Valută / Currency"),
    *((key, f"{LABELS[key][0]} / {LABELS[key][1]}") for key in REGIMES),
)
MARKS = {
    "C2": "C2 (două sau mai multe extrase)",
    "C1": "C1 (un extras)",
    "UNCONFIRMED": "UNCONFIRMED (de verificat)",
}


def _cell(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def _value(rule: Rule) -> str:
    if rule.value is None:
        return "—" if rule.unit == "text" else "**neconfirmat** (null)"
    if rule.unit == "lei":
        return f"{Decimal(rule.value):,.2f} lei".replace(",", " ")
    if rule.unit == "rate":
        return f"{(Decimal(rule.value) * 100).normalize():f}%"
    if rule.unit == "day":
        return f"ziua {rule.value}"
    return rule.value


def _confidence(rule: Rule) -> str:
    mark = MARKS[rule.confidence]
    if rule.verify and rule.confidence != "UNCONFIRMED":
        mark += " ⚠ de verificat"
    return mark


def _table(rules: list[Rule]) -> list[str]:
    lines = [
        "| Regulă | Rule | Valoare | Temei legal | Încredere | Sursă |",
        "|---|---|---|---|---|---|",
    ]
    for rule in rules:
        ro = rule.label_ro + (f" — {rule.note_ro}" if rule.note_ro else "")
        en = rule.label_en + (f" — {rule.note_en}" if rule.note_en else "")
        source = f"<{rule.source_url}>" if rule.source_url else "—"
        lines.append(
            f"| {_cell(ro)} | {_cell(en)} | {_value(rule)} | {_cell(rule.legal_ref)} | "
            f"{_confidence(rule)} | {source} |"
        )
    return lines


def _year(rules: MdRules) -> list[str]:
    package = rules.package
    lines = [
        f"## Anul {rules.year} / Year {rules.year}",
        "",
        (
            f"Pachet fiscal: {package.get('legal_ref', '—')} [{package.get('confidence', '—')}]. "
            f"{package.get('note_ro', '')} / {package.get('note_en', '')}"
        ),
        "",
    ]
    for prefix, name in GROUPS:
        group = rules.group(prefix)
        if not group:
            continue
        lines += [f"### {name} ({rules.year})", "", *_table(group), ""]
    unknown = [r for r in rules.rules.values() if r.value is None and r.unit != "text"]
    review = [r for r in rules.rules.values() if r.needs_review]
    lines += [
        f"### De verificat în {rules.year} / To be checked for {rules.year}",
        "",
        (
            f"{len(review)} din {len(rules.rules)} reguli sunt marcate „de verificat”; "
            f"{len(unknown)} cifre sunt necunoscute (null) și nu intră în niciun calcul:"
        ),
        "",
        *[f"- `{rule.key}`: {rule.label_ro} ({rule.legal_ref})" for rule in unknown],
        "",
    ]
    return lines


def render_markdown() -> str:
    years = [load_rules(year) for year in available_years()]
    first = years[0]
    lines = [
        (
            "# Republica Moldova: regulile fiscale folosite de bot / Moldova: the tax rules "
            "the bot uses"
        ),
        "",
        (
            "Generat din `app/pfa/md/rules/<an>.json` cu `python -m app.pfa.md.rules.doc`. "
            "Nu edita de mână. / Generated from the rule data; do not edit by hand."
        ),
        "",
        f"Data cercetării / research date: {first.research_date}.",
        "",
        f"**Metodă.** {first.method_ro}",
        "",
        f"**Method.** {first.method_en}",
        "",
        (
            "Nicio regulă de aici nu a fost verificată pe textul legii. O cifră „neconfirmat "
            "(null)” nu este folosită în niciun calcul: botul spune că cifra nu este confirmată. "
            '/ No rule here was checked against the law text. A figure shown as "neconfirmat '
            '(null)" is used in no computation: the bot says the figure is not confirmed.'
        ),
        "",
        "## Ce calculează botul pe regim / What the bot computes per regime",
        "",
        (
            "- **Antreprenor independent** (CF cap. 10^4): impozit unic pe venitul brut, lunar și "
            "cumulat; cota de bază până la plafon și cota superioară pe partea peste plafon; cât "
            "a rămas până la plafon; termenul de plată al fiecărei luni. Cheltuielile se notează "
            "și nu schimbă impozitul. Diferența AOAM nu se calculează."
        ),
        (
            "- **Activitate independentă** (CF cap. 10^2): cota din vânzările brute cu minimul "
            "anual, prima AOAM redusă; CNAS nu se adaugă (nestabilit)."
        ),
        (
            "- **Patentă**: contribuția fixă CNAS pe lună și pe an (zero pentru pensionari și "
            "persoane cu dizabilități); taxa patentei și AOAM nu se calculează; fără total."
        ),
        (
            "- **Întreprinzător individual**: venit minus cheltuieli cu document (la valoarea "
            "integrală, „de verificat”), scutirea personală, 12%, plus CNAS și AOAM fixe."
        ),
        (
            "- **Fără formă înregistrată (CET18)**: 12% după scutirea personală și prima AOAM; "
            "pentru un angajat: 12% din tot venitul, fără AOAM."
        ),
        (
            "- **Rezident Moldova IT Park** (CF Titlul X): pe fiecare lună, cota impozitului "
            "unic din venitul din vânzări (la data facturii) comparată cu minimul pe angajat "
            "(partea din salariul mediu prognozat × angajații lunii); care dintre ele se "
            "aplică, suma și termenul (ziua 25 a lunii următoare, cu următoarea zi lucrătoare "
            "când cade în weekend). Încasarea unei facturi deja trecute nu se adună. Salariile "
            "și cheltuielile se notează și nu schimbă impozitul. Dividendele se țin separat, cu "
            "impozitul reținut al anului, și nu se adună la impozitul unic. Partea din venit "
            "marcată „altă activitate” se urmărește față de pragul activităților eligibile. "
            "Taxa parcului, majorările, amenzile și TVA nu se calculează. Societatea își ține "
            "contabilitatea și depune singură IU17: botul dă o evidență de lucru și o estimare."
        ),
        "",
        (
            "Registru: sursele nu numesc un registru obligatoriu pentru aceste regimuri, deci "
            "botul ține un jurnal datat de încasări și plăți, ca evidență de lucru, nu ca "
            "formular oficial."
        ),
        "",
    ]
    for rules in years:
        lines += _year(rules)
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    sys.stdout.write(render_markdown())
