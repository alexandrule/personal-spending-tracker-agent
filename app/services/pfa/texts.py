"""Everything the public bot says, Romanian first and English second, plus number formats."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

LANGUAGES = ("ro", "en")

TEXTS: dict[str, dict[str, str]] = {
    "welcome": {
        "ro": "Bună! Țin registrele activității tale direct din Telegram: îmi scrii sau îmi "
        "trimiți o poză cu bonul, iar eu trec totul în registre.\n"
        "Câteva întrebări scurte și începem.",
        "en": "Hi! I keep your business books right here in Telegram: text me or send a photo "
        "of the receipt and I file it in your registers.\nA few quick questions and we start.",
    },
    # The numbering ("1/3 · ") is added by the onboarding module: it depends on the country.
    "q_country": {
        "ro": "În ce țară îți desfășori activitatea?",
        "en": "In which country do you work?",
    },
    "q_regime": {
        "ro": "Cum este impozitată activitatea ta?",
        "en": "How is your activity taxed?",
    },
    "q_vat": {"ro": "Ești plătitor de TVA?", "en": "Are you registered for VAT?"},
    "q_insurance": {
        "ro": "Ești și angajat sau pensionar?",
        "en": "Are you also an employee or a pensioner?",
    },
    "q_employee": {
        "ro": "Ești și angajat, cu scutirea personală folosită la angajator? "
        "(Schimbă scutirea și prima de asigurare medicală.)",
        "en": "Are you also an employee who uses the personal exemption at the employer? "
        "(It changes the exemption and the medical insurance premium.)",
    },
    "q_insured": {
        "ro": "Ești deja asigurat medical: ca angajat, sau asigurat de stat (pensionar, "
        "student etc.)? (Schimbă prima de asigurare medicală.)",
        "en": "Are you already medically insured: as an employee, or insured by the State "
        "(pensioner, student and so on)? (It changes the medical insurance premium.)",
    },
    "q_exemption": {
        "ro": "Ai folosit deja anul acesta scutirea personală la un loc de muncă (cerere "
        "depusă la angajator)? (Schimbă impozitul.)",
        "en": "Have you already used the personal exemption at a workplace this year (a "
        "request filed with the employer)? (It changes the tax.)",
    },
    "onboarding_done_income": {
        "ro": "Gata! Trimite prima încasare, de exemplu: „am primit 500 EUR de la Acme prin "
        "Payoneer” sau „încasat 1500 lei factura 12”, ori o poză cu documentul. Ai {days} "
        "zile de probă gratuite. /ajutor",
        "en": "Done! Send your first income, for example: \"received 500 EUR from Acme via "
        "Payoneer\" or \"received 1500 lei invoice 12\", or a photo of the document. You "
        "have {days} free trial days. /help",
    },
    "q_pensioner": {
        "ro": "Ești pensionar sau persoană cu dizabilități? (Schimbă contribuția socială fixă.)",
        "en": "Are you a pensioner or a person with disabilities? "
        "(It changes the fixed social contribution.)",
    },
    "btn_unknown": {"ro": "Nu știu", "en": "I don't know"},
    "btn_regime_skip": {
        "ro": "Continui fără regim (doar evidență)",
        "en": "Continue without a regime (record only)",
    },
    "note_unknown_described": {
        "ro": "Regimul nu este setat: țin evidența încasărilor și a plăților, dar nu calculez "
        "niciun impozit. Când îl afli, alege-l cu /regim.",
        "en": "No regime is set: I keep the record of receipts and payments but compute no "
        "tax. When you know it, choose it with /regim.",
    },
    "deadlines_unavailable": {
        "ro": "Nu am termene pentru țara ta în datele de reguli.",
        "en": "There are no dates for your country in the rule data.",
    },
    "btn_yes": {"ro": "Da", "en": "Yes"},
    "btn_no": {"ro": "Nu", "en": "No"},
    "onboarding_done": {
        "ro": "Gata! Trimite prima cheltuială, de exemplu: „hârtie imprimantă 45 lei bon”, "
        "sau o poză cu bonul. Ai {days} zile de probă gratuite. /ajutor",
        "en": "Done! Send your first expense, for example: \"printer paper 45 lei receipt\", "
        "or a photo of the receipt. You have {days} free trial days. /help",
    },
    "note_unknown": {
        "ro": "Dacă nu știi regimul, verifică în declarația ta fiscală sau întreabă contabilul. "
        "Până atunci țin evidența după regulile regimului implicit.",
        "en": "If you are not sure about your regime, check your tax return or ask your "
        "accountant. Until then I keep the books under the default regime's rules.",
    },
    "name_hint": {
        "ro": "Ca registrele să poarte numele tău, scrie: /nume Prenume Nume",
        "en": "To have your name on the registers, send: /nume First Last",
    },
    "name_set": {
        "ro": "Registrele vor purta numele: {name}.",
        "en": "The registers will carry the name: {name}.",
    },
    "name_usage": {
        "ro": "Numele de pe registre acum: {name}. Ca să-l schimbi, scrie: /nume Prenume Nume",
        "en": "Name on the registers now: {name}. To change it, send: /nume First Last",
    },
    "name_none": {"ro": "(nesetat)", "en": "(not set)"},
    "country_unavailable": {
        "ro": "Regulile pentru țara ta nu sunt disponibile acum, așa că nu am trecut nimic în "
        "registru. Datele tale rămân în siguranță: /datele_mele.",
        "en": "The rules for your country are not available right now, so I did not file "
        "anything. Your data is safe: /datele_mele.",
    },
    "onboarding_first": {
        "ro": "Mai întâi răspunde la întrebarea de mai jos, cu o apăsare.",
        "en": "First answer the question below with one tap.",
    },
    "welcome_back": {
        "ro": "Bine ai revenit! Trimite o cheltuială sau o încasare, ori vezi /ajutor.",
        "en": "Welcome back! Send an expense or an income, or see /help.",
    },
    "help": {
        "ro": "Scrie-mi o cheltuială sau o încasare (ex.: „laptop 4200 lei factura 1234”) "
        "sau trimite o poză ori un PDF cu bonul sau factura.\n\n"
        "/registru – rezumatul anului (sau /registru 2025)\n"
        "/export – registrele în Excel și PDF\n"
        "/scadente – următoarele termene de plată și de depunere\n"
        "/regim – schimbă regimul fiscal\n"
        "/anuleaza – șterge ultima înregistrare\n"
        "/sterge N – șterge înregistrarea nr. N\n"
        "/plata N numerar – schimbă plata (numerar sau bancă)\n"
        "/nume Prenume Nume – numele de pe registre\n"
        "/profil – angajat sau pensionar, TVA, pierderi reportate\n"
        "/abonament – abonament și plată\n"
        "/datele_mele – toate datele tale, ca fișier\n"
        "/sterge_cont – șterge contul și toate datele\n"
        "/limba – schimbă limba (English)\n\n"
        "Calculele sunt estimări; nu înlocuiesc sfatul unui contabil.",
        "en": "Text me an expense or an income (e.g. \"laptop 4200 lei invoice 1234\") or "
        "send a photo or PDF of the receipt or invoice.\n\n"
        "/registru – year summary (or /registru 2025)\n"
        "/export – the registers as Excel and PDF\n"
        "/scadente – the next payment and filing dates\n"
        "/regim – change the tax regime\n"
        "/undo – remove the last record\n"
        "/sterge N – remove record no. N\n"
        "/plata N cash – change the payment (cash or bank)\n"
        "/nume First Last – the name on the registers\n"
        "/profil – employee or pensioner, VAT, carried losses\n"
        "/abonament – plan and payment\n"
        "/datele_mele – all your data as a file\n"
        "/sterge_cont – delete your account and all data\n"
        "/limba – switch language (română)\n\n"
        "The figures are estimates; they do not replace an accountant's advice.",
    },
    "unknown_command": {
        "ro": "Nu cunosc comanda asta. Vezi /ajutor.",
        "en": "I don't know that command. See /help.",
    },
    "language_set": {"ro": "Vorbim în română.", "en": "We'll talk in English."},
    "help_employees": {
        "ro": "/angajati – numărul de angajați pentru minimul lunar (/angajati 2 sau "
        "/angajati 2026-03 2)",
        "en": "/angajati – the number of employees for the monthly minimum (/angajati 2 or "
        "/angajati 2026-03 2)",
    },
    "saved": {"ro": "Trecut în registru", "en": "Filed"},
    "income": {"ro": "încasare", "en": "income"},
    "record_no": {"ro": "nr. {n}", "en": "no. {n}"},
    "not_understood": {
        "ro": "N-am găsit aici o sumă de trecut în registru. Scrie, de exemplu: "
        "„hârtie 45 lei bon” sau „încasat 1500 lei factura 12”. /ajutor",
        "en": "I could not find an amount to file here. Try, for example: "
        "\"paper 45 lei receipt\" or \"received 1500 lei invoice 12\". /help",
    },
    "unsupported": {
        "ro": "Pot citi doar text, poze și PDF-uri.",
        "en": "I can only read text, photos and PDFs.",
    },
    "ask_amount": {
        "ro": "Nu am găsit cursul oficial pentru {currency} din {date}. Cât a fost în {book}? "
        "Scrie doar suma, de exemplu 497,50.",
        "en": "I could not find the official rate for {currency} on {date}. How much was it "
        "in {book}? Send just the amount, for example 497.50.",
    },
    "ask_confirm_default": {
        "ro": "Nu sunt sigur că am înțeles bine. Trec asta în registru?",
        "en": "I am not sure I understood. Should I file this?",
    },
    "ask_use_default": {
        "ro": "Cheltuiala este pentru activitate?",
        "en": "Is this expense for the business?",
    },
    "ask_share": {
        "ro": "Ce parte este pentru activitate?",
        "en": "What part is for the business?",
    },
    "ask_share_hint": {
        "ro": "Apasă un procent sau scrie-l, de exemplu 30%.",
        "en": "Tap a percentage or type it, for example 30%.",
    },
    "legal_ref": {"ro": "Temei: {source}", "en": "Basis: {source}"},
    "review_flag": {"ro": "⚠ de verificat", "en": "⚠ to be checked (de verificat)"},
    "payment_assumed_one": {
        "ro": "Plată: bancă (presupus). Dacă ai plătit cash, răspunde „numerar”.",
        "en": "Payment: bank (assumed). If you paid cash, reply \"cash\".",
    },
    "payment_assumed_many": {
        "ro": "Plată: bancă (presupus) la nr. {numbers}. Dacă ai plătit cash: "
        "/plata {n} numerar",
        "en": "Payment: bank (assumed) for no. {numbers}. If you paid cash: /plata {n} cash",
    },
    "payment_set": {"ro": "Plată: {method} · {brief}", "en": "Payment: {method} · {brief}"},
    "payment_usage": {
        "ro": "Scrie cum ai plătit: /plata numerar sau /plata bancă (pentru ultima "
        "înregistrare), ori /plata 7 numerar.",
        "en": "Send how you paid: /plata cash or /plata bank (for the last record), or "
        "/plata 7 cash.",
    },
    "payment_nothing": {
        "ro": "Nu ai nicio înregistrare la care să schimb plata.",
        "en": "You have no record whose payment I could change.",
    },
    "pay_cash": {"ro": "numerar", "en": "cash"},
    "pay_bank": {"ro": "bancă", "en": "bank"},
    "summary_payment_assumed": {
        "ro": "Înregistrări cu plata „bancă” presupusă: {n}. Corectează cu "
        "/plata N numerar.",
        "en": "Records with an assumed \"bank\" payment: {n}. Fix with /plata N cash.",
    },
    "instalment": {"ro": "Rată credit", "en": "Loan instalment"},
    "principal_only": {"ro": "principal, fără dobândă", "en": "principal, without interest"},
    "interest_part": {"ro": "Dobândă credit (din rată)", "en": "Loan interest (from the instalment)"},
    "ask_direction_default": {
        "ro": "Nu sunt sigur dacă banii au intrat sau au ieșit. Ce este suma aceasta?",
        "en": "I am not sure whether this money came in or went out. What is this amount?",
    },
    "btn_dir_income": {"ro": "Încasare din activitate", "en": "Income from the business"},
    "btn_dir_expense": {"ro": "Plată (cheltuială)", "en": "Payment (expense)"},
    "btn_dir_none": {
        "ro": "Nu e o operațiune a activității (bani proprii, transfer, împrumut)",
        "en": "Not a business operation (own money, transfer, loan)",
    },
    "not_operation": {
        "ro": "Nu am trecut nr. {n} în registru: nu este o operațiune a activității.",
        "en": "I did not file no. {n}: it is not an operation of the business.",
    },
    "btn_confirm": {"ro": "Da, trece în registru", "en": "Yes, file it"},
    "btn_cancel": {"ro": "Renunță", "en": "Cancel"},
    "btn_use_full": {"ro": "100% activitate", "en": "100% business"},
    "btn_use_mixed": {"ro": "Uz mixt", "en": "Mixed use"},
    "btn_use_personal": {"ro": "Personal", "en": "Personal"},
    "question_stale": {
        "ro": "Întrebarea aceasta nu mai este activă.",
        "en": "This question is no longer active.",
    },
    "dropped": {"ro": "Am renunțat la nr. {n}.", "en": "Dropped no. {n}."},
    "no_document_note": {
        "ro": "Fără document justificativ nu se deduce. Când ai factura sau bonul, șterge "
        "înregistrarea și trimite-o din nou.",
        "en": "Nothing is deducted without a supporting document. When you have the invoice "
        "or receipt, remove the record and send it again.",
    },
    "personal_not_filed": {
        "ro": "Nu am trecut-o în registru: cheltuielile personale nu sunt operațiuni ale "
        "activității.",
        "en": "I did not file it: personal spending is not a business operation.",
    },
    "removed": {
        "ro": "Am șters nr. {n}: {brief}.",
        "en": "Removed no. {n}: {brief}.",
    },
    "nothing_to_undo": {"ro": "Nu ai nimic de anulat.", "en": "There is nothing to undo."},
    "delete_usage": {
        "ro": "Scrie numărul înregistrării, de exemplu: /sterge 7",
        "en": "Send the record number, for example: /sterge 7",
    },
    "record_missing": {
        "ro": "Nu ai nicio înregistrare cu nr. {n}.",
        "en": "You have no record no. {n}.",
    },
    "year_usage": {
        "ro": "Scrie anul cu patru cifre, de exemplu: {command} 2025",
        "en": "Send the year with four digits, for example: {command} 2025",
    },
    "no_records": {
        "ro": "Nu ai nicio înregistrare în {year}.",
        "en": "You have no records in {year}.",
    },
    "export_caption": {
        "ro": "Registrele pe {year}",
        "en": "Registers for {year}",
    },
    "file_too_big": {
        "ro": "Fișierul e prea mare (maximum {mb} MB). Trimite o poză mai mică.",
        "en": "The file is too large (maximum {mb} MB). Please send a smaller photo.",
    },
    "file_type": {
        "ro": "Pot citi doar poze și PDF-uri.",
        "en": "I can only read photos and PDFs.",
    },
    "file_duplicate": {
        "ro": "Am primit deja documentul acesta, așa că nu l-am mai trecut o dată.",
        "en": "I already have this document, so I did not file it again.",
    },
    "file_unreadable": {
        "ro": "N-am reușit să citesc documentul. Scrie-mi suma și ce este, de exemplu: "
        "„hârtie 45 lei bon”.",
        "en": "I could not read the document. Text me the amount and what it is, for "
        "example: \"paper 45 lei receipt\".",
    },
    "plan_trial": {
        "ro": "Perioadă de probă: încă {days} zile (până la {date}).",
        "en": "Free trial: {days} more days (until {date}).",
    },
    "plan_paid": {
        "ro": "Abonament activ până la {date}.",
        "en": "Plan active until {date}.",
    },
    "plan_expired": {
        "ro": "Perioada de probă s-a încheiat și nu ai un abonament activ.",
        "en": "Your free trial has ended and you have no active plan.",
    },
    "plan_price": {
        "ro": "Abonamentul costă {stars} ⭐ pe lună și se plătește în Telegram Stars.",
        "en": "The plan costs {stars} ⭐ a month, paid in Telegram Stars.",
    },
    "pay_prompt": {
        "ro": "Perioada de probă s-a încheiat, așa că nu am trecut nimic în registru. "
        "Abonamentul costă {stars} ⭐ pe lună. Datele tale rămân disponibile: /registru, "
        "/export, /datele_mele.",
        "en": "Your free trial has ended, so I did not file anything. The plan costs "
        "{stars} ⭐ a month. Your data stays available: /registru, /export, /datele_mele.",
    },
    "btn_pay": {"ro": "Plătește {stars} ⭐ pe lună", "en": "Pay {stars} ⭐ a month"},
    "btn_pay_link": {"ro": "Altă metodă de plată", "en": "Another way to pay"},
    "invoice_title": {"ro": "Abonament lunar", "en": "Monthly plan"},
    "invoice_description": {
        "ro": "Registrele PFA-ului tău, ținute din Telegram. 30 de zile.",
        "en": "Your PFA books, kept from Telegram. 30 days.",
    },
    "payment_thanks": {
        "ro": "Mulțumesc! Abonamentul este activ până la {date}.",
        "en": "Thank you! Your plan is active until {date}.",
    },
    "precheckout_error": {
        "ro": "Plata nu a putut fi verificată. Deschide /abonament și încearcă din nou.",
        "en": "The payment could not be verified. Open /abonament and try again.",
    },
    "data_caption": {"ro": "Toate datele tale.", "en": "All your data."},
    "delete_confirm": {
        "ro": "Șterg definitiv contul, toate înregistrările și toate documentele tale. "
        "Nu se poate anula. Ești sigur?",
        "en": "I will permanently delete your account, every record and every document. "
        "This cannot be undone. Are you sure?",
    },
    "btn_delete_yes": {"ro": "Da, șterge tot", "en": "Yes, delete everything"},
    "btn_delete_no": {"ro": "Nu, păstrează", "en": "No, keep it"},
    "delete_done": {
        "ro": "Contul și toate datele tale au fost șterse. Poți reveni oricând cu /start.",
        "en": "Your account and all your data were deleted. Come back any time with /start.",
    },
    "delete_cancelled": {"ro": "Nu am șters nimic.", "en": "Nothing was deleted."},
    "start_first": {"ro": "Scrie /start ca să începem.", "en": "Send /start to begin."},
    "rate_limited": {
        "ro": "Prea multe mesaje într-un minut. Te rog așteaptă puțin și trimite din nou.",
        "en": "Too many messages in a minute. Please wait a little and send again.",
    },
    "ded_full": {"ro": "deductibil integral", "en": "fully deductible"},
    "ded_limited": {"ro": "deductibil {pct}%", "en": "{pct}% deductible"},
    "ded_none": {"ro": "nedeductibil", "en": "not deductible"},
    "ded_depreciation": {"ro": "se deduce prin amortizare", "en": "deducted by depreciation"},
}

DOC_NAMES: dict[str, dict[str, str]] = {
    "factura": {"ro": "factură", "en": "invoice"},
    "bon": {"ro": "bon", "en": "receipt"},
    "chitanta": {"ro": "chitanță", "en": "cash receipt"},
    "extras": {"ro": "extras de cont", "en": "statement"},
    "contract": {"ro": "contract", "en": "contract"},
}


def lang_from_code(language_code: str | None) -> str:
    """Romanian unless Telegram says the user's app is in English."""
    return "en" if (language_code or "").lower().startswith("en") else "ro"


def t(lang: str, key: str, **values: object) -> str:
    text = TEXTS[key].get(lang) or TEXTS[key]["ro"]
    return text.format(**values) if values else text


def fmt_number(value: Decimal, lang: str, places: int = 2) -> str:
    quantum = Decimal(1).scaleb(-places)
    english = f"{value.quantize(quantum, rounding=ROUND_HALF_UP):,.{places}f}"
    if lang == "en":
        return english
    return english.replace(",", " ").replace(".", ",").replace(" ", ".")


def fmt_money(value: Decimal, lang: str, currency: str) -> str:
    """An amount with its ISO currency code. Book-currency amounts are named by the bot
    service the way the user's country names them (for Romania: "lei")."""
    return f"{fmt_number(value, lang)} {currency}".rstrip()


def fmt_date(value: date, lang: str) -> str:
    return value.strftime("%d.%m.%Y") if lang == "ro" else value.isoformat()


def fmt_percent(share: Decimal) -> str:
    pct = (share * 100).quantize(Decimal("0.01")).normalize()
    return f"{pct:f}"


def deductibility_text(deductibility: str, share: Decimal, lang: str) -> str:
    if deductibility == "limited":
        return t(lang, "ded_limited", pct=fmt_percent(share))
    key = f"ded_{deductibility}"
    return t(lang, key) if key in TEXTS else deductibility


def doc_text(doc_type: str, doc_number: str, lang: str) -> str:
    name = DOC_NAMES.get(doc_type, {}).get(lang, "")
    return " ".join(part for part in (name, doc_number) if part)


_AMOUNT = re.compile(r"^\s*(\d[\d.,\s]*)\s*(lei|ron|mdl)?\s*$", re.IGNORECASE)


def parse_amount(text: str) -> Decimal | None:
    """Read a bare amount typed by the user: 497,50 · 1.234,56 · 1234.56 · 45 lei."""
    match = _AMOUNT.match(text)
    if not match:
        return None
    digits = re.sub(r"\s", "", match.group(1)).rstrip(".,")
    if "," in digits and "." in digits:
        decimal_mark = "," if digits.rfind(",") > digits.rfind(".") else "."
        thousands = "." if decimal_mark == "," else ","
        digits = digits.replace(thousands, "").replace(decimal_mark, ".")
    elif "," in digits:
        digits = digits.replace(",", ".") if digits.count(",") == 1 else digits.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", digits):
        digits = digits.replace(".", "")
    try:
        value = Decimal(digits)
    except InvalidOperation:
        return None
    return value if value > 0 else None


_PAYMENT_WORDS = {
    "numerar": "cash",
    "cash": "cash",
    "banca": "bank",
    "bancă": "bank",
    "bank": "bank",
    "card": "bank",
    "transfer": "bank",
}


def parse_payment_word(text: str) -> str | None:
    """"numerar" / "cash" -> "cash"; "bancă" / "bank" / "card" -> "bank"; else None."""
    return _PAYMENT_WORDS.get((text or "").strip().strip(".!").lower())


def payment_text(method: str, lang: str) -> str:
    return t(lang, "pay_cash" if method == "cash" else "pay_bank")


_SHARE = re.compile(r"^\s*\d{1,3}(?:[.,]\d+)?\s*%?\s*$")


def parse_share_text(text: str, parser=None) -> Decimal | None:
    """A bare percentage typed by the user ("30%", "30", "0,3") as a share 0..1.

    ``parser`` is the country's own ``parse_share`` when it has one. Anything that is not
    just a number with an optional percent sign is not a share.
    """
    if not _SHARE.match(text or ""):
        return None
    if parser is not None:
        return parser(text)
    number = Decimal(re.search(r"\d+(?:[.,]\d+)?", text).group(0).replace(",", "."))
    if "%" in text or number > 1:
        number /= 100
    return number if 0 <= number <= 1 else None
