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
            "contabilitatea și depune singură IU17 la Serviciul Fiscal de Stat (SFS): aici ai o "
            "evidență de lucru și o estimare. "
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

# Texts a regime words for itself: /ajutor ("help"), the reply to a message with nothing
# to file ("not_understood") and the line after a headcount of zero ("zero_headcount").
_IT_PARK_HELP_RO = (
    "Scrie-mi o factură emisă (ex.: „am facturat 5000 EUR către Acme” sau „factura 12 către "
    "Acme 30000 lei pe 15 martie”). La bani primiți („am primit 5000 EUR de la Acme”) te "
    "întreb dacă este o factură nouă sau încasarea uneia deja trecute. Salariile, plățile și "
    "dividendele („am plătit salariile 40000 lei”, „dividende 50000 lei”) le notez; nu schimbă "
    "impozitul unic. Venit din afara activităților IT: adaugă „altă activitate”.\n\n"
    "/registru – impozitul unic lună de lună (sau /registru 2026)\n"
    "/scadente – termenele: IU17 la SFS până pe 25, taxa parcului\n"
    "/angajati – numărul de angajați pentru minimul lunar (/angajati 2 sau /angajati 2026-03 2)\n"
    "/export – jurnalul și tabelul pe luni, în Excel, PDF și CSV\n"
    "/regim – schimbă regimul fiscal\n"
    "/anuleaza – șterge ultima înregistrare\n"
    "/sterge N – șterge înregistrarea nr. N\n"
    "/nume Denumire – denumirea de pe registre\n"
    "/abonament – abonament și plată\n"
    "/datele_mele – toate datele tale, ca fișier\n"
    "/sterge_cont – șterge contul și toate datele\n"
    "/limba – schimbă limba (English)\n\n"
    "Societatea își ține contabilitatea și depune singură IU17 la SFS; calculele de aici sunt "
    "estimări și nu înlocuiesc contabilul."
)
_IT_PARK_HELP_EN = (
    'Text me an invoice issued (e.g. "invoiced Acme 5000 EUR" or "invoice #12 to Acme 30000 '
    'MDL on 15 March"). For money received ("received 5000 EUR from Acme") I ask whether it '
    "is a new invoice or the payment of one already recorded. Salaries, payments and dividends "
    '("paid salaries 40000 MDL", "dividends 50000 MDL") are noted; they do not change the '
    'single tax. Revenue from outside the IT activities: add "other activity".\n\n'
    "/registru – the single tax month by month (or /registru 2026)\n"
    "/scadente – the dates: IU17 to SFS by the 25th, the park fee\n"
    "/angajati – the number of employees for the monthly minimum (/angajati 2 or /angajati "
    "2026-03 2)\n"
    "/export – the journal and the monthly table as Excel, PDF and CSV\n"
    "/regim – change the tax regime\n"
    "/undo – remove the last record\n"
    "/sterge N – remove record no. N\n"
    "/nume Name – the name on the registers\n"
    "/abonament – plan and payment\n"
    "/datele_mele – all your data as a file\n"
    "/sterge_cont – delete your account and all data\n"
    "/limba – switch language (română)\n\n"
    "The company keeps its own accounting and files the IU17 with SFS itself; the figures "
    "here are estimates and do not replace the accountant."
)
_IT_PARK_NOT_UNDERSTOOD_RO = (
    "N-am găsit aici o sumă de trecut în registru. Cât ai de plătit pe fiecare lună vezi cu "
    "/registru, iar termenele cu /scadente. Ca să treci ceva, scrie de exemplu: „am facturat "
    "5000 EUR către Acme” sau „am plătit salariile 40000 lei”. /ajutor"
)
_IT_PARK_NOT_UNDERSTOOD_EN = (
    "I could not find an amount to file here. What is due for each month is in /registru and "
    'the dates are in /scadente. To record something write, for example: "invoiced Acme 5000 '
    'EUR" or "paid salaries 40000 MDL". /help'
)
_IT_PARK_ZERO_RO = (
    "⚠ De verificat: cu 0 angajați minimul este 0. Dacă ești administrator-fondator de SRL "
    "fără contract de muncă, nu este confirmat dacă te numeri la minim (CF art. 370 alin. "
    "(2); practica SFS 37.39 vorbește doar de întreprinderea individuală). Întreabă contabilul."
)
_IT_PARK_ZERO_EN = (
    "⚠ To be checked (de verificat): with 0 employees the minimum is 0. If you are the "
    "founder-administrator of an SRL without an employment contract, whether you count for "
    "the minimum is not confirmed (CF art. 370 alin. (2); SFS practice 37.39 speaks only of "
    "an individual enterprise). Ask the accountant."
)
TEXTS_BY_REGIME = {
    "rezident_it_park": {
        "help": (_IT_PARK_HELP_RO, _IT_PARK_HELP_EN),
        "not_understood": (_IT_PARK_NOT_UNDERSTOOD_RO, _IT_PARK_NOT_UNDERSTOOD_EN),
        "zero_headcount": (_IT_PARK_ZERO_RO, _IT_PARK_ZERO_EN),
    }
}
