"""Moldova's regimes as offered at sign-up: labels, the note shown once, and the short
explanation behind "Nu știu". The texts describe; they never recommend a regime."""

from __future__ import annotations

# key (max 16 characters), Romanian label, English label, note_ro, note_en
REGIME_TABLE: tuple[tuple[str, str, str, str, str], ...] = (
    (
        "antreprenor",
        "Antreprenor independent (freelancer)",
        "Independent entrepreneur (freelancer)",
        (
            "Regim: impozit unic pe venitul brut, plătit lunar după avizul SFS (CF cap. 10^4). "
            "Cheltuielile le notez, dar nu schimbă impozitul. Jurnalul de aici este o evidență "
            "de lucru: evidența oficială o ține SFS. Termene: /scadente."
        ),
        (
            "Regime: a single tax on gross income, paid monthly on the tax service's notice "
            "(Fiscal Code ch. 10^4). Expenses are noted but do not change the tax. The journal "
            "here is a working record: the tax service keeps the official one. Dates: /scadente."
        ),
    ),
    (
        "activ_indep",
        "Activitate independentă (comerț cu amănuntul)",
        "Independent activity (retail trade)",
        (
            "Regim: impozit pe vânzările brute, cu un minim pe an (CF cap. 10^2). Se aplică doar "
            "comercianților înregistrați la SFS până la 1 iulie 2026. Cheltuielile le notez, dar "
            "nu schimbă impozitul. Termene: /scadente."
        ),
        (
            "Regime: a tax on gross sales with a yearly minimum (Fiscal Code ch. 10^2). It "
            "applies only to traders registered by 1 July 2026. Expenses are noted but do not "
            "change the tax. Dates: /scadente."
        ),
    ),
    (
        "patenta",
        "Patentă de întreprinzător",
        "Entrepreneur's patent",
        (
            "Regim: patentă (Legea nr. 93/1998). Taxa patentei și limita vânzărilor nu apar în "
            "sursele mele, deci nu le calculez: îți arăt contribuția fixă CNAS, prima AOAM și "
            "termenele (/scadente) și țin evidența încasărilor și a plăților. Trece plata "
            "patentei ca „patenta luna martie 600 lei chitanță”."
        ),
        (
            "Regime: patent (Law 93/1998). The patent fee and the sales limit are not in my "
            "sources, so they are not computed: you get the fixed social contribution, the "
            "medical premium, the dates (/scadente) and a record of receipts and payments. "
            'File a patent payment as "patenta luna martie 600 lei chitanță".'
        ),
    ),
    (
        "ii",
        "Întreprinzător individual (Î.I.)",
        "Individual entrepreneur (Î.I.)",
        (
            "Regim: 12% din venit minus cheltuielile cu document, după scutirea personală, plus "
            "sumele fixe CNAS și AOAM (redusă dacă o plătești până la 31 martie). Limitele de deductibilitate nu apar în sursele mele: scad "
            "cheltuielile cu document la valoarea integrală și le marchez „de verificat”."
        ),
        (
            "Regime: 12% of income minus documented expenses, after the personal exemption, plus "
            "the fixed social and medical amounts. Deductibility limits are not in my sources: "
            "documented expenses are deducted at face value and marked to be checked."
        ),
    ),
    (
        "cet18",
        "Fără formă înregistrată (declar prin CET18)",
        "No registered form (I file CET18)",
        (
            "Regim: 12% după scutirea personală, declarat și plătit prin CET18 până la 30 aprilie "
            "a anului următor. Cheltuielile le notez, dar nu schimbă impozitul. Termene: /scadente."
        ),
        (
            "Regime: 12% after the personal exemption, declared and paid through CET18 by "
            "30 April of the following year. Expenses are noted but do not change the tax. "
            "Dates: /scadente."
        ),
    ),
    (
        "rezident_it_park",
        "Rezident Moldova IT Park",
        "Moldova IT Park resident",
        (
            "Regim: impozit unic de 7% din venitul din vânzări al fiecărei luni, dar nu mai "
            "puțin decât minimul pe angajat (CF Titlul X, art. 370). Trec venitul la data "
            "facturii, nu a încasării; salariile și cheltuielile le notez, dar nu schimbă "
            "impozitul; dividendele le țin separat. Societatea rezidentă își ține în continuare "
            "contabilitatea și depune singură IU17: aici ai o evidență de lucru și o estimare. "
            "Numărul de angajați îl schimbi cu /angajati 2 (sau /angajati 2026-03 2 pentru o "
            "lună). Termene: /scadente."
        ),
        (
            "Regime: a single tax of 7% of each month's sales revenue, but not less than the "
            "minimum per employee (Fiscal Code Titlul X, art. 370). Revenue is entered at the "
            "invoice date, not the payment date; salaries and expenses are noted but do not "
            "change the tax; dividends are kept apart. A resident company still keeps its "
            "accounting and files the IU17 itself: this is a working record and an estimate. "
            "Change the number of employees with /angajati 2 (or /angajati 2026-03 2 for one "
            "month). Dates: /scadente."
        ),
    ),
)

LABELS = {key: (ro, en) for key, ro, en, _, _ in REGIME_TABLE}
LABELS["unknown"] = ("regim nesetat", "regime not set")

# Extra sign-up questions per regime: only the ones that change a figure.
#   patenta, activ_indep: pensioners and persons with disabilities are exempt from the
#            fixed CNAS contribution.
#   cet18:   two separate facts. "insured": already medically insured (an employee, or
#            insured by the State), so no AOAM premium. "exemption": the personal exemption
#            was already used at a workplace, so it is not applied again.
FOLLOW_UP = {
    "patenta": ("pensioner",),
    "activ_indep": ("pensioner",),
    "cet18": ("insured", "exemption"),
    # The monthly minimum is a sum per employee: the headcount changes the tax.
    "rezident_it_park": ("employees",),
}
# Regimes where an expense does not change the tax: after sign-up the bot invites the
# first income, not the first expense.
INCOME_FIRST = ("antreprenor", "activ_indep", "patenta", "cet18", "rezident_it_park")
# The first message suggested after sign-up, where the generic one does not fit.
_IT_PARK_FIRST_RO = (
    "Gata! Trimite prima factură emisă, de exemplu: „am facturat 5000 EUR către Acme” sau "
    "„factura 12 către Acme 30000 lei”. Ai {days} zile de probă gratuite. /ajutor"
)
_IT_PARK_FIRST_EN = (
    'Done! Send your first invoice issued, for example: "invoiced Acme 5000 EUR" or '
    '"invoice #12 to Acme 30000 MDL". You have {days} free trial days. /help'
)
FIRST_ENTRY = {"rezident_it_park": (_IT_PARK_FIRST_RO, _IT_PARK_FIRST_EN)}

REGIME_QUESTION_RO = "Sub ce formă lucrezi?"
REGIME_QUESTION_EN = "Under which form do you work?"

REGIME_HELP_RO = (
    "Pe scurt, după sursele consultate (descriere, nu sfat):\n"
    "• Antreprenor independent: persoană fizică ce prestează singură servicii din lista "
    "legii; impozit unic pe venitul brut, fără contabilitate (din 2026).\n"
    "• Activitate independentă: comerț cu amănuntul fără formă juridică; doar cei "
    "înregistrați până la 1 iulie 2026.\n"
    "• Patentă: lucrezi pe baza unei patente plătite lunar.\n"
    "• Întreprinzător individual: ai o întreprindere individuală înregistrată; impozit pe "
    "venit minus cheltuieli.\n"
    "• Fără formă înregistrată: primești bani ca persoană fizică și îi declari prin CET18.\n"
    "• Rezident Moldova IT Park: societate sau întreprindere individuală cu contract cu "
    "parcul; impozit unic de 7% din vânzări, cu un minim pe angajat.\n"
    "Forma ta apare în actele de înregistrare (ASP, SFS). Alege mai jos sau continuă fără "
    "regim: țin evidența, dar nu calculez impozite până îl alegi cu /regim."
)
REGIME_HELP_EN = (
    "In short, from the sources consulted (a description, not advice):\n"
    "• Independent entrepreneur: an individual providing services alone, from the law's "
    "list; a single tax on gross income, no accounting (since 2026).\n"
    "• Independent activity: retail trade without a legal form; only those registered by "
    "1 July 2026.\n"
    "• Patent: you work under a patent paid monthly.\n"
    "• Individual entrepreneur: you have a registered sole proprietorship; tax on income "
    "minus expenses.\n"
    "• No registered form: you receive money as a private individual and declare it "
    "through CET18.\n"
    "• Moldova IT Park resident: a company or individual enterprise under a contract with "
    "the park; a single tax of 7% of sales with a minimum per employee.\n"
    "Your form is on your registration papers (ASP, SFS). Choose below or continue "
    "without a regime: the record is kept, but no tax is computed until you choose it "
    "with /regim."
)

FX_NOTE_RO = "Curs oficial BNM din ziua operațiunii. Temei: CF art. 21 alin. (4) ⚠ de verificat"
FX_NOTE_EN = (
    "BNM official rate of the day of the operation. Basis: CF art. 21 alin. (4) "
    "⚠ to be checked (de verificat)"
)

# The conversion line under a converted record, where the regime has its own rule.
_IT_PARK_FX_RO = (
    "Curs oficial BNM din ziua facturii (data din mesaj). Temei: SNC „Diferențe de curs "
    "valutar și de sumă” ⚠ de verificat; la o factură plătită în avans, cursul poate fi "
    "cel din ziua avansului."
)
_IT_PARK_FX_EN = (
    "BNM official rate of the invoice day (the date in the message). Basis: SNC "
    "„Diferențe de curs valutar și de sumă” ⚠ to be checked (de verificat); for a prepaid "
    "invoice the rate of the day of the advance may apply."
)
FX_NOTE_BY_REGIME = {"rezident_it_park": (_IT_PARK_FX_RO, _IT_PARK_FX_EN)}
