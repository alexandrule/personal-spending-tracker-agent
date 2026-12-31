"""Reader tests. The messages are made up (written from how Romanian freelancers type),
to find bugs; they are not real user data."""

import time
from datetime import date
from decimal import Decimal

import pytest

from app.pfa.reader import read_message

TODAY = date(2026, 6, 17)  # a Wednesday


def E(kind, amount, cur="RON", **kw):
    return {"kind": kind, "amount": Decimal(amount), "currency": cur, **kw}


def X(amount, cur="RON", **kw):
    return E("expense", amount, cur, **kw)


def I(amount, cur="RON", **kw):
    return E("income", amount, cur, **kw)


D = date

# (message, expected entries) -> status "entries"
RO_ENTRIES = [
    ("benzina 200 lei", [X("200", desc="benzina")]),
    ("am plătit 150 lei pe hârtie și toner", [X("150", desc="hârtie")]),
    ("am cumpărat toner 89,90 lei cu cardul", [X("89.90", payment="bank", desc="toner")]),
    ("taxi 35 lei numerar", [X("35", payment="cash", desc="taxi")]),
    ("am achitat chiria 1.500 lei prin transfer bancar", [X("1500", payment="bank")]),
    ("factura 1234 Enel 320,45 lei",
     [X("320.45", doc_type="factura", doc_number="1234", party="Enel")]),
    ("fact. seria ABC nr. 45 toner 120,50 lei",
     [X("120.50", doc_type="factura", doc_number="ABC 45", desc="toner")]),
    ("bon motorină 250 lei OMV", [X("250", doc_type="bon", party="OMV", desc="motorină")]),
    ("chitanță 17 chirie 1500 lei", [X("1500", doc_type="chitanta", doc_number="17")]),
    ("extras comision bancar 12 lei", [X("12", doc_type="extras", desc="comision")]),
    ("am cumpărat un laptop de 5000 lei de la eMAG, factura 123, din care TVA 798,32",
     [X("5000", doc_type="factura", doc_number="123", party="eMAG", vat=Decimal("798.32"),
        desc="laptop")]),
    ("hosting 10 euro", [X("10", "EUR", desc="hosting")]),
    ("domeniu 15 usd", [X("15", "USD")]),
    ("abonament 20 gbp", [X("20", "GBP")]),
    ("100 lei moldovenești taxi", [X("100", "MDL")]),
    ("licență Adobe 60 €", [X("60", "EUR", party="Adobe")]),
    ("două sute cincizeci de lei toner", [X("250", desc="toner")]),
    ("o mie două sute lei chirie birou", [X("1200", desc="chirie")]),
    ("juma de mie pe un scaun", [X("500", desc="scaun")]),
    ("un leu jumate pâine", [X("1.50")]),
    ("5k laptop", [X("5000", desc="laptop")]),
    ("am dat 2 mii pe monitor", [X("2000", desc="monitor")]),
    ("cincizeci de lei parcare", [X("50", desc="parcare")]),
    ("o sută de lei cadou client", [X("100")]),
    ("am plătit 1 250,50 lei contabilitate", [X("1250.50", desc="contabilitate")]),
    ("am plătit 2.500 lei avocat", [X("2500")]),
    ("curent 320,45", [X("320.45", desc="curent")]),
    ("3 x 50 lei toner", [X("150")]),
    ("hârtie 50 lei, toner 200 lei, cu cardul",
     [X("50", payment="bank", desc="hârtie"), X("200", payment="bank", desc="toner")]),
    ("hârtie 50, toner 200, total 250", [X("50"), X("200")]),
    ("ieri benzină 200 lei, azi parcare 10 lei",
     [X("200", date=D(2026, 6, 16)), X("10", date=D(2026, 6, 17))]),
    ("ieri am plătit 80 lei parcare", [X("80", date=D(2026, 6, 16))]),
    ("alaltăieri curent 320 lei", [X("320", date=D(2026, 6, 15))]),
    ("luni am plătit internetul 45 lei", [X("45", date=D(2026, 6, 15))]),
    ("vinerea trecută am plătit 80 lei parcare", [X("80", date=D(2026, 6, 12))]),
    ("săptămâna trecută joi taxi 45 lei", [X("45", date=D(2026, 6, 11))]),
    ("pe 3 am plătit chiria 1500 lei", [X("1500", date=D(2026, 6, 3))]),
    ("pe 3 martie am plătit 300 lei domeniu", [X("300", date=D(2026, 3, 3))]),
    ("benzină 200 lei 10.06", [X("200", date=D(2026, 6, 10))]),
    ("am plătit 100 lei contabil pe 05.06.2026", [X("100", date=D(2026, 6, 5))]),
    ("am plătit 100 lei pe 03/14/2026 pentru curs", [X("100", date=D(2026, 3, 14))]),
    ("am plătit 100 lei pe 03/04/2026 pentru curs", [X("100", date=D(2026, 4, 3))]),
    ("azi cafea cu clientul 25 lei", [X("25", date=TODAY)]),
    ("acum 3 zile am luat cartuș 140 lei", [X("140", date=D(2026, 6, 14))]),
    ("am plătit CAS 2000 lei la trezorerie prin bancă", [X("2000", payment="bank", desc="CAS")]),
    ("am plătit 250 lei la Dedeman cu cardul", [X("250", payment="bank", party="Dedeman")]),
    ("am cumpărat birotică de la Acme SRL CUI RO12345678, 340 lei",
     [X("340", party="Acme SRL", tax_id="RO12345678", desc="birotică")]),
    ("plată factură Vodafone 59,99 lei cu cardul",
     [X("59.99", payment="bank", party="Vodafone", doc_type="factura")]),
    ("am dat 35 de lei pe taxi cash", [X("35", payment="cash", desc="taxi")]),
    ("monitor 899 lei Altex factura FV-00123",
     [X("899", party="Altex", doc_type="factura", doc_number="FV-00123")]),
    ("am încasat 5000 lei factura 12 de la Acme",
     [I("5000", doc_type="factura", doc_number="12", party="Acme")]),
    ("clientul X mi-a plătit 300 euro", [I("300", "EUR", party="X")]),
    ("încasare 2.500 lei OP", [I("2500", payment="bank")]),
    ("am emis factura 14, 3000 lei, încasată azi",
     [I("3000", doc_type="factura", doc_number="14", date=TODAY)]),
    ("mi-au intrat 3000 lei în cont de la clientul Vertigo",
     [I("3000", payment="bank", party="Vertigo")]),
    ("Acme SRL a plătit factura 12, 4.500,00 lei prin transfer bancar",
     [I("4500", payment="bank", party="Acme SRL", doc_number="12")]),
    ("am primit 2000 lei de la Acme SRL pentru factura 7",
     [I("2000", party="Acme SRL", doc_number="7")]),
    ("încasat 1.250,75 lei de la SC Beta Trade SRL", [I("1250.75", party="SC Beta Trade SRL")]),
    ("am încasat 800 lei numerar, chitanța 5, de la Ionescu",
     [I("800", payment="cash", doc_type="chitanta", doc_number="5")]),
    ("am încasat 5000 lei de la Acme SRL și am plătit 200 lei benzină",
     [I("5000", party="Acme SRL"), X("200", desc="benzină")]),
    ("am primit avans 1000 lei de la client", [I("1000")]),
    ("încasare factura 21 Globex 750 eur", [I("750", "EUR", doc_number="21")]),
]

EN_ENTRIES = [
    ("paid 250 at Dedeman by card", [X("250", payment="bank", party="Dedeman")]),
    ("bought toner 120 lei cash, receipt",
     [X("120", payment="cash", doc_type="bon", desc="toner")]),
    ("spent 45 eur on hosting, paid by card", [X("45", "EUR", payment="bank", desc="hosting")]),
    ("lunch with client 120 lei card", [X("120", payment="bank", desc="lunch")]),
    ("bought a monitor for 899 lei at Altex, invoice FV-00123",
     [X("899", party="Altex", doc_type="factura", doc_number="FV-00123", desc="monitor")]),
    ("fuel 200 lei", [X("200", desc="fuel")]),
    ("taxi 35 cash", [X("35", payment="cash")]),
    ("paid rent 1,500 lei by bank transfer", [X("1500", payment="bank", desc="rent")]),
    ("invoice 1234 Enel 320.45 lei",
     [X("320.45", doc_type="factura", doc_number="1234", party="Enel")]),
    ("receipt diesel 250 lei OMV", [X("250", doc_type="bon", party="OMV")]),
    ("bought a laptop for 5000 lei from eMAG, invoice 123, of which VAT 798.32",
     [X("5000", doc_number="123", party="eMAG", vat=Decimal("798.32"), desc="laptop")]),
    ("domain $15", [X("15", "USD", desc="domain")]),
    ("Adobe license £60", [X("60", "GBP", party="Adobe")]),
    ("two hundred fifty lei toner", [X("250", desc="toner")]),
    ("a hundred lei parking", [X("100", desc="parking")]),
    ("paid 1,250.50 lei accounting", [X("1250.50", desc="accounting")]),
    ("3 x 50 lei toner", [X("150")]),
    ("paper 50 lei, toner 200 lei, by card",
     [X("50", payment="bank"), X("200", payment="bank")]),
    ("paper 50, toner 200, total 250", [X("50"), X("200")]),
    ("yesterday fuel 200 lei, today parking 10 lei",
     [X("200", date=D(2026, 6, 16)), X("10", date=TODAY)]),
    ("yesterday paid 80 lei parking", [X("80", date=D(2026, 6, 16))]),
    ("day before yesterday electricity 320 lei", [X("320", date=D(2026, 6, 15))]),
    ("on Monday paid internet 45 lei", [X("45", date=D(2026, 6, 15))]),
    ("last Friday paid 80 lei parking", [X("80", date=D(2026, 6, 12))]),
    ("last week Thursday taxi 45 lei", [X("45", date=D(2026, 6, 11))]),
    ("on the 3rd paid rent 1500 lei", [X("1500", date=D(2026, 6, 3))]),
    ("March 3 paid 300 lei for domain", [X("300", date=D(2026, 3, 3), desc="domain")]),
    ("paid 300 lei for domain on 3 March", [X("300", date=D(2026, 3, 3))]),
    ("paid 100 lei accountant on 05.06.2026", [X("100", date=D(2026, 6, 5))]),
    ("2 days ago paid $20 for Figma subscription", [X("20", "USD", date=D(2026, 6, 15))]),
    ("today coffee with client 25 lei", [X("25", date=TODAY)]),
    ("bought office supplies from Acme SRL, tax id RO12345678, 340 lei",
     [X("340", party="Acme SRL", tax_id="RO12345678")]),
    ("paid Vodafone bill 59.99 lei by card", [X("59.99", payment="bank", party="Vodafone")]),
    ("Uber 30 lei", [X("30", party="Uber")]),
    ("received 5000 lei invoice 12 from Acme",
     [I("5000", doc_type="factura", doc_number="12", party="Acme")]),
    ("client Globex paid me 300 euro yesterday",
     [I("300", "EUR", party="Globex", date=D(2026, 6, 16))]),
    ("invoice 14 issued, 3000 lei, collected today",
     [I("3000", doc_number="14", date=TODAY)]),
    ("Acme Corp paid invoice 7, 1,200.50 USD by wire",
     [I("1200.50", "USD", party="Acme Corp", doc_number="7", payment="bank")]),
    ("got paid 800 eur by Initech for the website", [I("800", "EUR", party="Initech")]),
    ("got 500 eur from Acme for the logo project", [I("500", "EUR", party="Acme")]),
    ("payment received 2,500 lei bank transfer invoice 9",
     [I("2500", payment="bank", doc_number="9")]),
    ("payment from Globex 750 eur", [I("750", "EUR", party="Globex")]),
    ("received 5000 lei from Acme SRL and paid 200 lei fuel",
     [I("5000", party="Acme SRL"), X("200", desc="fuel")]),
    ("received advance 1000 lei from client", [I("1000")]),
    ("am platit hosting 12 usd by card", [X("12", "USD", payment="bank", desc="hosting")]),
    ("paid 300 lei pentru contabilitate, factura 77",
     [X("300", doc_number="77", desc="contabilitate")]),
    ("invoice 33 încasată, 1200 eur de la Globex",
     [I("1200", "EUR", doc_number="33", party="Globex")]),
    ("bought hartie 45 lei cash", [X("45", payment="cash", desc="hartie")]),
    ("ieri paid 60 lei for parking cu cardul", [X("60", payment="bank", date=D(2026, 6, 16))]),
    ("client Initech mi-a platit 2.000 lei, invoice 8", [I("2000", doc_number="8")]),
]

# Second batch: written after the first version worked, run unseen, then kept as tests.
SECOND_BATCH = [
    ("Am achitat abonamentul Digi, 45 de lei, cu cardul, pe 2 iunie",
     [X("45", payment="bank", party="Digi", date=D(2026, 6, 2))]),
    ("factură Orange nr. 5567 din 01.06.2026, 89,50 lei",
     [X("89.50", doc_type="factura", doc_number="5567", date=D(2026, 6, 1))]),
    ("Am încasat de la Vertex Media SRL 3.200 lei pentru factura VM 0031",
     [I("3200", party="Vertex Media SRL", doc_number="VM 0031")]),
    ("A intrat plata de la client, 1500 euro, factura 9", [I("1500", "EUR", doc_number="9")]),
    ("încasat avans 2000 lei proiect site, numerar, chitanța 12",
     [I("2000", payment="cash", doc_type="chitanta", doc_number="12")]),
    ("azi 2 cafele cu clientul 36 lei", [X("36", date=TODAY)]),
    ("cazare Cluj 2 nopți 480 lei, factura 221", [X("480", doc_number="221", desc="cazare")]),
    ("bilet tren București-Cluj 98,5 lei", [X("98.50", desc="bilet tren")]),
    ("rovinietă 28 euro online", [X("28", "EUR")]),
    ("am plătit impozitul pe venit 3.450 lei la trezorerie", [X("3450", desc="impozitul")]),
    ("Am cumparat un telefon de 3.499,99 lei in rate", [X("3499.99", desc="telefon")]),
    ("parcare 5 lei si spalatorie 40 lei", [X("5", desc="parcare"), X("40", desc="spalatorie")]),
    ("taxi 23 lei + cafea 12 lei", [X("23"), X("12")]),
    ("Paid the accountant 400 lei by bank transfer on June 2",
     [X("400", payment="bank", date=D(2026, 6, 2), desc="accountant")]),
    ("Client paid invoice 31: 3,200 lei", [I("3200", doc_number="31", party=None)]),
    ("Got an advance of 2000 lei for the website project, cash", [I("2000", payment="cash")]),
    ("Bought 2 coffees with the client, 36 lei today", [X("36", date=TODAY)]),
    ("Hotel in Cluj 2 nights 480 lei invoice 221", [X("480", doc_number="221")]),
    ("Income tax paid 3,450 lei", [X("3450")]),
    ("Stripe payout 2,345.67 eur", [I("2345.67", "EUR")]),
    ("received 1,000 USD from Upwork", [I("1000", "USD", party="Upwork")]),
    ("am platit 1200 din care tva 208", [X("1200", vat=Decimal(208))]),
    ("am dat 50 de euro pe domeniu si 20 de euro pe ssl",
     [X("50", "EUR", desc="domeniu"), X("20", "EUR", desc="ssl")]),
    ("250 lei toner si 2 topuri hartie", [X("250", desc="toner")]),
    ("am cheltuit vreo 200 de lei pe benzina", [X("200", desc="benzina")]),
    ("am platit 200 benzina", [X("200", desc="benzina")]),
]

# Third batch: also run unseen first (25 of 30 were right), then kept as tests.
THIRD_BATCH = [
    ("am alimentat cu 250 de lei la Petrom, bon, card",
     [X("250", payment="bank", party="Petrom", doc_type="bon")]),
    ("Factura E.ON gaz 412,33 lei plătită azi din cont",
     [X("412.33", payment="bank", party="E.ON", date=TODAY)]),
    ("am încasat 12.500,00 lei, factura 0045, client Nordic Tech SRL, CUI 34567890",
     [I("12500", doc_number="0045", party="Nordic Tech SRL", tax_id="34567890")]),
    ("Trei sute de lei pe cartușe", [X("300", desc="cartușe")]),
    ("Mi-a plătit clientul din Germania 850 EUR prin Wise", [I("850", "EUR", payment="bank")]),
    ("am plătit 1.850 lei CASS și 2.300 lei CAS", [X("1850", desc="CASS"), X("2300", desc="CAS")]),
    ("sâmbătă am luat un hard extern 349 lei de la PC Garage",
     [X("349", party="PC Garage", date=D(2026, 6, 13), desc="hard extern")]),
    ("ieri seară cină cu clientul 187 lei, bon", [X("187", date=D(2026, 6, 16), doc_type="bon")]),
    ("Chirie spațiu 300 euro, plătită pe 5 prin transfer",
     [X("300", "EUR", payment="bank", date=D(2026, 6, 5))]),
    ("am luat de pe emag un scaun ergonomic la 899,99", [X("899.99", desc="scaun")]),
    ("Reîncărcare cartelă 30 lei", [X("30")]),
    ("taxă domeniu .ro 62,27 lei cu TVA", [X("62.27")]),
    ("plata Facebook Ads 150 usd", [X("150", "USD", desc="Facebook Ads")]),
    ("Invoice #2026-014 paid by Brightside Ltd, 2,400 GBP, bank transfer",
     [I("2400", "GBP", party="Brightside Ltd", doc_number="2026-014", payment="bank")]),
    ("Paid 59 EUR for JetBrains license, card", [X("59", "EUR", payment="bank")]),
    ("Coworking day pass 75 lei cash yesterday",
     [X("75", payment="cash", date=D(2026, 6, 16))]),
    ("Bank fee 12.50 lei", [X("12.50", desc="fee")]),
    ("New laptop 6,499 lei from eMAG, invoice EMG123456, VAT 1,127.93",
     [X("6499", party="eMAG", doc_number="EMG123456", vat=Decimal("1127.93"))]),
    ("Electricity bill 215.40 lei paid by card on 12.06",
     [X("215.40", payment="bank", date=D(2026, 6, 12))]),
    ("fuel 250, parking 15, lunch 60", [X("250"), X("15"), X("60")]),
]
THIRD_UNSURE = [
    ("onorariu avocat 1.000 lei + TVA 210 lei", "1210"),
    ("dobândă cont 3,45 lei", "3.45"),
    ("am scos 500 lei de la bancomat", "500"),
    ("Withdrew 500 lei from ATM", "500"),
    ("Reimbursed by client for travel 320 lei", "320"),
    ("Lent 300 lei to a friend", "300"),
    ("Got 1500 lei", "1500"),
    ("paid 2 invoices today", None),
]

# (message, best-guess amount or None) -> status "unsure"
RO_UNSURE = [
    ("am primit salariul 5000 lei", "5000"),
    ("salariu 4500 lei", "4500"),
    ("mi-a dat Andrei înapoi 200 lei", "200"),
    ("am primit cadou 500 lei de la mama", "500"),
    ("am primit 300 lei", "300"),
    ("retur eMAG 150 lei", "150"),
    ("am luat un împrumut de 10000 lei", "10000"),
    ("am emis factura 15 de 2000 lei către Beta SRL", "2000"),
    ("servicii consultanță 1000 lei + TVA", "1000"),
    ("am plătit chiria", None),
    ("50 lei", "50"),
    ("factura 250", "250"),
    ("cafea 10.06", None),
    ("2 tonere a câte 150 lei", None),
    ("am primit factura de la Enel 250 lei", "250"),
    ("am plătit 500 lei din factura de 1200 lei", "500"),
    ("dividende 3000 lei", "3000"),
    ("am plătit 200 lei benzină, e deductibilă?", "200"),
]
EN_UNSURE = [
    ("got my salary 5000", "5000"),
    ("salary 4500 lei", "4500"),
    ("John paid me back 200 lei", "200"),
    ("received a gift 500 lei from mom", "500"),
    ("received 300 lei", "300"),
    ("refund from Amazon 50 usd", "50"),
    ("took a loan of 10000 lei", "10000"),
    ("issued invoice 15 for 2000 lei to Beta SRL", "2000"),
    ("consulting 1000 lei + VAT", "1000"),
    ("paid the rent", None),
    ("50", "50"),
    ("invoice 250", "250"),
    ("2 toners 150 lei each", None),
    ("received the bill from Enel 250 lei", "250"),
    ("dividends 3000 lei", "3000"),
]

RO_NOT = [
    "am 2 pisici", "reducere 30%", "vreau să cumpăr un laptop de 5000",
    "cât am cheltuit luna asta?", "/start", "bună ziua", "mulțumesc", "buget 3000 lei pe lună",
    "trebuie să plătesc 500 lei impozit", "mâine plătesc chiria 1500 lei",
    "nu mi-a plătit clientul factura de 3000 lei", "ne vedem la 5", "am alergat 10 km",
    "am 30 de ani", "laptopul costă 5000 lei", "am de încasat 3000 lei de la Acme", "export",
    "cum adaug o factură?", "am 500 lei în cont", "", "   ", "n-am încasat încă factura 12",
    "azi sunt 25 de grade afară", "am dormit 8 ore",
]
EN_NOT = [
    "I have 2 cats", "30% discount", "want to buy a laptop for 5000",
    "how much did I spend this month?", "/help", "hello", "thanks",
    "budget 3000 lei per month", "need to pay 500 lei tax", "will pay rent tomorrow 1500 lei",
    "client hasn't paid invoice 12 of 3000 lei", "meeting at 5", "ran 10 km today",
    "the laptop costs 5000 lei", "invoice due next week 3000 lei", "export",
    "is fuel deductible?", "I have 500 lei in my account", "show report",
    "I slept 8 hours", "we are 3 people in the team",
]

_FIELDS = {
    "payment": "payment", "doc_type": "doc_type", "doc_number": "doc_number",
    "party": "counterparty", "tax_id": "counterparty_tax_id", "vat": "vat_amount",
    "date": "date",
}


def _check(result, expected, message):
    assert result.status == "entries", (message, result)
    assert len(result.entries) == len(expected), (message, result.entries)
    for entry, want in zip(result.entries, expected, strict=True):
        assert entry.kind == want["kind"], (message, entry)
        assert entry.amount == want["amount"], (message, entry)
        assert entry.currency == want["currency"], (message, entry)
        assert entry.raw == message.strip()
        for key, attr in _FIELDS.items():
            if key in want:
                assert getattr(entry, attr) == want[key], (message, key, entry)
        if "desc" in want:
            assert want["desc"].lower() in entry.description.lower(), (message, entry)
        assert len(entry.description) < len(message) + 30


@pytest.mark.parametrize(("message", "expected"), RO_ENTRIES, ids=[m for m, _ in RO_ENTRIES])
def test_romanian_entries(message, expected):
    _check(read_message(message, TODAY), expected, message)


@pytest.mark.parametrize(("message", "expected"), EN_ENTRIES, ids=[m for m, _ in EN_ENTRIES])
def test_english_and_mixed_entries(message, expected):
    _check(read_message(message, TODAY), expected, message)


@pytest.mark.parametrize(
    ("message", "expected"), SECOND_BATCH + THIRD_BATCH,
    ids=[m for m, _ in SECOND_BATCH + THIRD_BATCH],
)
def test_second_batch_entries(message, expected):
    _check(read_message(message, TODAY), expected, message)


@pytest.mark.parametrize(
    "message",
    ["am platit 3 facturi", "am cumparat 2 tonere", "am vândut un monitor vechi cu 300 lei pe OLX",
     "mi-a virat ANAF 1200 lei restituire impozit", "Sold an old monitor for 300 lei"],
)
def test_second_batch_unsure(message):
    assert read_message(message, TODAY).status == "unsure"


@pytest.mark.parametrize(("message", "guess"), RO_UNSURE + EN_UNSURE + THIRD_UNSURE,
                         ids=[m for m, _ in RO_UNSURE + EN_UNSURE + THIRD_UNSURE])
def test_unsure_asks_instead_of_filing(message, guess):
    result = read_message(message, TODAY)
    assert result.status == "unsure", (message, result)
    assert result.question_ro and result.question_en
    if guess is not None:
        assert result.entries and result.entries[0].amount == Decimal(guess), (message, result)


@pytest.mark.parametrize("message", RO_NOT + EN_NOT, ids=[m or "empty" for m in RO_NOT + EN_NOT])
def test_not_an_entry(message):
    result = read_message(message, TODAY)
    assert result.status == "not_an_entry", (message, result)
    assert result.entries == ()


def test_case_counts():
    ro = len(RO_ENTRIES) + len(RO_UNSURE) + len(RO_NOT)
    en = len(EN_ENTRIES) + len(EN_UNSURE) + len(EN_NOT)
    assert ro >= 75 and en >= 75 and ro + en >= 150


def test_default_currency_and_date_none():
    result = read_message("taxi 100 lei", TODAY, default_currency="MDL")
    assert result.entries[0].currency == "MDL"
    assert result.entries[0].date is None
    assert read_message("taxi 100", TODAY, default_currency="EUR").entries[0].currency == "EUR"


def test_income_from_friend_is_never_filed_silently():
    for message in ("mi-a trimis mama 300 lei", "am primit înapoi 100 lei de la un prieten",
                    "my friend sent me 100 eur"):
        assert read_message(message, TODAY).status == "unsure", message


def test_speed_under_one_millisecond():
    messages = [m for m, _ in RO_ENTRIES + EN_ENTRIES] + RO_NOT + EN_NOT
    for m in messages:  # warm up
        read_message(m, TODAY)
    # The fastest of several rounds: a busy machine slows a round down, it never speeds one up.
    rounds = []
    for _ in range(5):
        start = time.perf_counter()
        for m in messages:
            read_message(m, TODAY)
        rounds.append((time.perf_counter() - start) / len(messages))
    per_message = min(rounds)
    assert per_message < 0.001, per_message


def test_never_raises_on_odd_input():
    import random

    rng = random.Random(7)
    token_text = (
        "am platit incasat factura nr seria bon 12 3.000 1,5 lei eur $ € % + tva din care si , . "
        "ieri pe 10.06 03/14/2026 x k mie jumate de la SRL CUI RO12 card cash ? / - : ( ) 0 00 "
        "luni mai paid received invoice # each total 1 000 000,00 99999999999 ș Ț İ ß 🧾"
    )
    words = token_text.split()
    for _ in range(3000):
        message = " ".join(rng.choice(words) for _ in range(rng.randint(1, 12)))
        result = read_message(message, TODAY)
        assert result.status in ("entries", "not_an_entry", "unsure")
        if result.status == "unsure":
            assert result.question_ro and result.question_en
        for entry in result.entries:
            assert entry.amount > 0


# ----------------------------------------------------- findings from the scoring run


def test_a_year_next_to_another_amount_with_currency_is_not_a_second_entry():
    """"impozit pe clădiri 2026, 340 lei": 2026 is the year paid for, not 2.026 lei."""
    for text, amount in (
        ("impozit pe clădiri 2026, 340 lei chitanță", "340"),
        ("impozit teren 2025, 120 lei, chitanta 5", "120"),
        ("building tax 2026, 340 lei receipt", "340"),
    ):
        result = read_message(text, date(2026, 6, 16))
        assert result.status == "entries"
        assert [entry.amount for entry in result.entries] == [Decimal(amount)]
        assert "impozit" in result.entries[0].description or "tax" in result.entries[0].description
    # With its own currency, or with no other priced amount, the number stays an amount.
    priced = read_message("laptop 2026 lei, toner 100 lei", date(2026, 6, 16))
    assert [entry.amount for entry in priced.entries] == [Decimal(2026), Decimal(100)]
    bare = read_message("hârtie 50, toner 2026", date(2026, 6, 16))
    assert [entry.amount for entry in bare.entries] == [Decimal(50), Decimal(2026)]


def test_the_transfer_verb_means_a_bank_payment():
    for text, kind in (
        ("am virat 500 lei chirie birou", "expense"),
        ("mi-au virat 1500 lei de la Client SRL", "income"),
        ("I wired 300 EUR for hosting", "expense"),
    ):
        result = read_message(text, date(2026, 6, 16))
        assert [(entry.kind, entry.payment) for entry in result.entries] == [(kind, "bank")]
    assert read_message("am virat 500 lei numerar", date(2026, 6, 16)).entries[0].payment == "cash"


def test_the_commissioning_date_of_an_asset_is_not_the_payment_date():
    today = date(2026, 6, 16)
    stated = read_message("mobilier 7200 lei factura 10, pus în funcțiune 01.03.2026", today)
    assert stated.entries[0].date is None  # no payment date in the message: today is used
    both = read_message(
        "laptop 6500 lei factura 3 din 10.02.2026 pus in functiune 15.03.2026", today
    )
    assert both.entries[0].date == date(2026, 2, 10)
    english = read_message("laptop 6500 lei invoice 4, put into use 2 March 2026", today)
    assert english.entries[0].date is None
    plain = read_message("laptop 6500 lei factura 5 pe 12.05.2026", today)
    assert plain.entries[0].date == date(2026, 5, 12)
