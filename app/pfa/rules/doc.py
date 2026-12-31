"""Writes the plain-language list of rules (docs/pfa-tax-rules.md) from the rule data.

Run ``python -m app.pfa.rules.doc`` to print it; a test keeps the committed file in step.
"""

import sys

from app.pfa.rules import Rules, Sourced, available_years, load_rules
from app.pfa.rules_money import fmt_percent, fmt_ro

DEDUCTIBILITY_RO = {
    "full": "deductibilă integral",
    "limited": "deductibilă limitat",
    "none": "nedeductibilă",
    "depreciation": "prin amortizare",
}
CONFIDENCE_RO = {
    "CONFIRMED": "CONFIRMAT (verificat pe textul oficial)",
    "C2": "C2 (două sau mai multe surse)",
    "C1": "C1 (o singură sursă)",
    "UNCONFIRMED": "NECONFIRMAT – de verificat",
}


def _conf(item) -> str:
    text = CONFIDENCE_RO[item.confidence]
    if item.verify and item.confidence != "UNCONFIRMED":
        text += " – de verificat (încadrarea sau aplicarea depinde de caz)"
    return text


def _src(url: str) -> str:
    return f"[sursă]({url})" if url else "fără sursă deschisă"


def _cell(text: str) -> str:
    return text.replace("|", "/").replace("\n", " ")


def render_markdown(rules: Rules) -> str:
    """The rules of one tax year as a Markdown document for an accountant to review."""
    raw = rules.raw
    out: list[str] = []
    add = out.append
    add(f"# Regulile fiscale aplicate de produs – veniturile din {rules.tax_year}")
    add("")
    add(
        "Document generat din `app/pfa/rules/"
        f"{rules.tax_year}.json` (`python -m app.pfa.rules.doc {rules.tax_year}`). Nu îl edita de "
        "mână: schimbă datele și regenerează-l."
    )
    add("")
    add(f"**Limita metodei.** {raw.get('method_limit_ro', '')}")
    add("")
    add(
        "Produsul se adresează unui PFA impozitat în sistem real, cu contabilitate în partidă "
        "simplă. Tot ce calculează este o **estimare, de verificat înainte de depunere**. O regulă "
        "marcată «de verificat» nu se aplică în tăcere: produsul fie întreabă utilizatorul, fie "
        "afișează nota «de verificat» lângă cifră."
    )
    add("")
    rounding = raw.get("rounding")
    if rounding:
        add(f"Rotunjire: {rounding['note_ro']} ({CONFIDENCE_RO[rounding['confidence']]})")
    else:
        add(
            "Rotunjire: toate sumele se țin în lei cu două zecimale, rotunjite la ban "
            "(jumătatea în sus)."
        )
    add("")

    add("## 1. Cote și plafoane")
    add("")
    add("| Element | Valoare | Temei legal | Încredere | Sursă |")
    add("|---|---|---|---|---|")
    wage = rules.minimum_wage_info
    add(
        f"| Salariul minim brut folosit la plafoane | {fmt_ro(rules.minimum_wage)} lei | "
        f"{_cell(wage.legal_ref)} | {_conf(wage)} | {_src(wage.source_url)} |"
    )
    for rate in rules.rates.values():
        add(
            f"| {rate.label_ro} | {fmt_percent(rate.rate)} | {_cell(rate.legal_ref)} | "
            f"{_conf(rate)} | {_src(rate.source_url)} |"
        )
    for item in rules.thresholds.values():
        add(
            f"| {item.label_ro} | {item.wages} × {fmt_ro(rules.minimum_wage)} = "
            f"{fmt_ro(item.amount)} lei | {_cell(item.legal_ref)} | {_conf(item)} | "
            f"{_src(item.source_url)} |"
        )
    add("")
    add(f"{wage.note_ro}")
    add("")

    add("## 2. Cum se estimează CAS, CASS și impozitul")
    add("")
    cas, cass, tax = rules.rates["cas"], rules.rates["cass"], rules.rates["income_tax"]
    th = rules.thresholds
    add(
        f"1. **CAS** {fmt_percent(cas.rate)}: datorată dacă venitul net este de cel puțin "
        f"{fmt_ro(th['cas_lower'].amount)} lei. Baza minimă este {fmt_ro(th['cas_lower'].amount)} "
        f"lei (CAS {fmt_ro(th['cas_lower'].amount * cas.rate)} lei) până la "
        f"{fmt_ro(th['cas_upper'].amount)} lei venit net și {fmt_ro(th['cas_upper'].amount)} lei "
        f"(CAS {fmt_ro(th['cas_upper'].amount * cas.rate)} lei) de la acest nivel în sus. Sub "
        "plafon este opțională și nu intră în estimare."
    )
    add(
        f"2. **CASS** {fmt_percent(cass.rate)} din venitul net, cu baza maximă "
        f"{fmt_ro(th['cass_cap'].amount)} lei (CASS {fmt_ro(th['cass_cap'].amount * cass.rate)} "
        f"lei). Sub {fmt_ro(th['cass_floor'].amount)} lei venit net se adaugă diferența până la "
        f"{fmt_ro(th['cass_floor'].amount * cass.rate)} lei, în afară de cazul în care ai salariu "
        f"de cel puțin {fmt_ro(th['cass_floor'].amount)} lei pe an sau pensie. Într-un an cu "
        "pierdere sau cu venit net zero nu se datorează CASS deloc."
    )
    add(
        "   Pensionarii nu datorează CAS pentru venitul din activitate; salariații o datorează "
        "după regula generală. Răspunsurile se dau la înscriere și se schimbă cu /profil."
    )
    add(
        f"3. **Impozit pe venit** {fmt_percent(tax.rate)} din venitul net anual impozabil = venit "
        "net − pierderi reportate − CAS − CASS (fără diferența până la baza minimă)."
    )
    add("")
    add("| Regulă | Temei legal | Încredere | Sursă |")
    add("|---|---|---|---|")
    for item in rules.contributions.values():
        add(
            f"| {_cell(item.note_ro)} | {_cell(item.legal_ref)} | {_conf(item)} | "
            f"{_src(item.source_url)} |"
        )
    add("")

    add("## 3. Plafoane anuale pentru cheltuielile deductibile limitat")
    add("")
    add("| Plafon | Regulă | Temei legal | Încredere | Sursă |")
    add("|---|---|---|---|---|")
    for cap in rules.caps.values():
        add(
            f"| {cap.label_ro} | {_cell(cap.note_ro)} | {_cell(cap.legal_ref)} | {_conf(cap)} | "
            f"{_src(cap.source_url)} |"
        )
    add("")
    add(
        f"Plafoanele în euro: {rules.eur_info.note_ro} – {_cell(rules.eur_info.legal_ref)} "
        f"({_conf(rules.eur_info)})"
    )
    add("")
    for cap in rules.caps.values():
        if cap.valid_from is not None:
            add(
                f"- {cap.label_ro}: se aplică plăților făcute începând cu "
                f"{cap.valid_from:%d.%m.%Y}; plățile dinainte nu se deduc."
            )
    add("")

    add("## 4. Categorii de cheltuieli")
    add("")
    add(
        "«Întreabă» înseamnă că botul cere utilizatorului să aleagă între activitate, mixt și "
        "personal; până la răspuns se aplică tratamentul provizoriu din tabel."
    )
    add("")
    add(
        "| Categorie | Tratament | Cotă provizorie | Plafon | Întreabă | Temei legal | "
        "Încredere | Sursă |"
    )
    add("|---|---|---|---|---|---|---|---|")
    for category in rules.categories.values():
        cap = rules.caps[category.cap_key].label_ro if category.cap_key else "–"
        add(
            f"| **{category.label_ro}** (`{category.key}`) | "
            f"{DEDUCTIBILITY_RO[category.deductibility]} | {fmt_percent(category.default_share)} | "
            f"{cap} | {'da' if category.ask_business_use else 'nu'} | "
            f"{_cell(category.legal_ref)} | {_conf(category)} | {_src(category.source_url)} |"
        )
    add("")
    add("### Explicații pe categorii")
    add("")
    for category in rules.categories.values():
        parts = [category.note_ro] if category.note_ro else []
        if category.ask_business_use:
            parts.append(f"Întrebare: „{category.question_ro}”")
            if category.mixed_share is not None:
                parts.append(f"Răspuns «mixt»: {fmt_percent(category.mixed_share)} deductibil.")
            else:
                parts.append(
                    "Răspuns «mixt»: legea nu dă un procent, deci utilizatorul trebuie să spună "
                    "partea pentru activitate; până atunci nu se deduce nimic."
                )
        words = ", ".join((*category.keywords_ro, *category.keywords_en))
        if words:
            parts.append(f"Cuvinte recunoscute: {words}.")
        add(f"- **{category.label_ro}** – {' '.join(parts)}")
    add("")

    add("## 5. Mijloace fixe și amortizare")
    add("")
    add("| Regulă | Temei legal | Încredere | Sursă |")
    add("|---|---|---|---|")
    info = rules.fixed_asset_info
    add(
        f"| Prag de mijloc fix: {fmt_ro(rules.fixed_asset_threshold)} lei (de la acest prag în "
        f"sus se amortizează; sub prag este obiect de inventar, dedus integral la plată) | "
        f"{_cell(info.legal_ref)} | {_conf(info)} | {_src(info.source_url)} |"
    )
    if rules.disputed_info is not None:
        item = rules.disputed_info
        add(
            f"| {_cell(item.note_ro)} | {_cell(item.legal_ref)} | {_conf(item)} | "
            f"{_src(item.source_url)} |"
        )
    for item in (rules.depreciation_method, rules.depreciation_start, rules.entry_value_info):
        add(
            f"| {_cell(item.note_ro)} | {_cell(item.legal_ref)} | {_conf(item)} | "
            f"{_src(item.source_url)} |"
        )
    item = rules.car_monthly_cap_info
    add(
        f"| Autoturisme: amortizare deductibilă de cel mult {fmt_ro(rules.car_monthly_cap)} lei "
        f"pe lună | {_cell(item.legal_ref)} | {_conf(item)} | {_src(item.source_url)} |"
    )
    add("")
    add("| Clasă | Durată din catalog | Durată folosită implicit | Cod catalog | Încredere |")
    add("|---|---|---|---|---|")
    for asset in rules.asset_classes.values():
        add(
            f"| {asset.label_ro} | {asset.life_years_min}–{asset.life_years_max} ani | "
            f"{asset.default_life_years} ani (de verificat: o alege contribuabilul) | "
            f"{_cell(asset.catalogue_code)} | {_conf(asset)} |"
        )
    add("")

    add("## 6. TVA")
    add("")
    add("| Regulă | Temei legal | Încredere |")
    add("|---|---|---|")
    vat_raw = raw.get("vat", {})
    for key, item in rules.vat.items():
        data = vat_raw[key]
        if "rate" in data:
            label = "Cota standard" if key == "standard_rate" else "Cota redusă"
            text = f"{label}: {fmt_percent(data['rate'])}"
        elif "amount" in data:
            text = f"Plafon de scutire: {fmt_ro(data['amount'], 0)} lei cifră de afaceri"
        else:
            text = item.note_ro
        add(f"| {_cell(text)} | {_cell(item.legal_ref)} | {_conf(item)} |")
    add("")

    add("## 7. Documente justificative")
    add("")
    add("| Regulă | Temei legal | Încredere |")
    add("|---|---|---|")
    for item in rules.documents.values():
        add(f"| {_cell(item.note_ro)} | {_cell(item.legal_ref)} | {_conf(item)} |")
    add("")

    if rules.fx_info is not None:
        add("### Plăți și încasări în valută")
        add("")
        add(f"{rules.fx_info.note_ro} – {_cell(rules.fx_info.legal_ref)} ({_conf(rules.fx_info)})")
        add("")
    add("## 8. Registre")
    add("")
    journal = raw["journal"]
    add(
        f"**{journal['title_ro']} (cod {journal['code']})** – {journal['legal_ref']}. Coloane, în "
        "ordine"
        + (
            " (numerotate "
            + "–".join((journal["column_numbers"][0], journal["column_numbers"][-1]))
            + ")"
            if journal.get("column_numbers")
            else ""
        )
        + ": "
        + "; ".join(journal["columns"])
        + f". {journal['note_ro']}"
    )
    add("")
    register = raw["fiscal_register"]
    add(
        f"**{register['title_ro']}** – {register['legal_ref']}. Antet: "
        f"«{register['header_line']}». Coloane: "
        + "; ".join(register["columns"])
        + f". {register['note_ro']}"
    )
    add("")
    add("Rânduri folosite:")
    add("")
    for row in register["rows"].values():
        add(f"- {row['ro']} – {row['legal_ref']}")
    add("")
    if rules.d212_deadline is not None:
        deadline = raw["deadlines"]["d212"]
        add(f"Termen: {deadline['note_ro']} ({CONFIDENCE_RO[deadline['confidence']]})")
        add("")

    add("## 9. Toate regulile marcate «de verificat»")
    add("")
    for label, item in _review_items(rules):
        add(f"- **{label}** – {_cell(item.legal_ref)}. {item.note_ro}".rstrip())
    add("")
    return "\n".join(out)


def _review_items(rules: Rules) -> list[tuple[str, object]]:
    items: list[tuple[str, object]] = []
    for category in rules.categories.values():
        if category.needs_review:
            items.append((f"Categorie: {category.label_ro}", category))
    for cap in rules.caps.values():
        if cap.needs_review:
            items.append((f"Plafon: {cap.label_ro}", cap))
    for asset in rules.asset_classes.values():
        if asset.needs_review:
            items.append((f"Durată de amortizare: {asset.label_ro}", asset))
    if rules.eur_rate is None:
        items.append(
            (
                "Cursul mediu anual al euro (valoare)",
                Sourced(
                    legal_ref=rules.eur_info.legal_ref,
                    confidence="UNCONFIRMED",
                    note_ro="Valoarea pentru anul acesta nu este în date: plafoanele în euro nu "
                    "se pot calcula până când este publicată și trecută în date sau în "
                    "configurare.",
                ),
            )
        )
    named = {
        "Curs euro pentru plafoane": rules.eur_info,
        "Începutul amortizării": rules.depreciation_start,
        "Valoarea de intrare a mijlocului fix": rules.entry_value_info,
        "Pragul de mijloc fix în perioada disputată": rules.disputed_info,
    }
    for label, item in named.items():
        if item is not None and item.needs_review:
            items.append((label, item))
    rounding = rules.raw.get("rounding")
    if rounding and rounding.get("confidence") == "UNCONFIRMED":
        items.append(
            (
                "Rotunjirea sumelor",
                Sourced(
                    legal_ref=rounding["legal_ref"],
                    confidence="UNCONFIRMED",
                    note_ro=rounding["note_ro"],
                ),
            )
        )
    for group, label in (
        (rules.contributions, "Contribuții"),
        (rules.documents, "Documente"),
        (rules.vat, "TVA"),
    ):
        for key, item in group.items():
            if item.needs_review:
                items.append((f"{label}: {key}", item))
    return items


if __name__ == "__main__":
    year = int(sys.argv[1]) if len(sys.argv) > 1 else max(available_years())
    sys.stdout.write(render_markdown(load_rules(year)))
