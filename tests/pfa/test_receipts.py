"""Receipt-text tests. The receipts are made up (typical layouts, invented numbers and
deliberate OCR noise) to find bugs; they are not real documents."""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa.receipts import buyer_code_printed, read_receipt_text

TODAY = date(2026, 6, 17)
D = Decimal

LIDL = """LIDL DISCOUNT S.R.L.
Str. Capitan Aviator Alexandru Serbanescu nr. 58
C.I.F.: RO22891860
Paine alba 500g        4,99 B
Lapte 3.5% 1L          6,49 B
Cafea boabe 1kg       54,99 A
SUBTOTAL              66,47
TOTAL                 66,47
CARD                  66,47
TVA A 21,00%           9,54
TVA B 11,00%           1,14
TOTAL TVA             10,68
BON FISCAL NR: 0123
DATA: 15/06/2026 ORA: 18:22
"""
OMV = """OMV PETROM MARKETING SRL
CIF: RO11201891
Statia 1234 Bucuresti
MOTORINA STANDARD
 38,52 L x 7,79        300,07
TOTAL LEI              300,07
NUMERAR                350,00
REST                    49,93
TVA A 21%               52,08
CIF CLIENT: RO40123456
BF 0457   17.06.2026 08:15
"""
EMAG = """FACTURA FISCALA
Seria EMG nr. 1234567
Data emiterii: 10.06.2026
Data scadentei: 10.07.2026
Furnizor: DANTE INTERNATIONAL SA
CIF: RO14399840
Reg. Com.: J40/372/2002
Client: POPESCU ION PFA
CIF: 38123456
Nr. Denumire produs  UM Cant. Pret unitar Valoare TVA
1 Laptop Lenovo ThinkPad  buc 1  3.360,50  3.360,50  705,71
Total fara TVA: 3.360,50
Total TVA 21%: 705,71
Total de plata: 4.066,21 Lei
"""
UTILITY = """HIDROELECTRICA S.A.
Factura fiscala seria HE nr 26012345
Data facturii 02.06.2026
Data scadenta 02.07.2026
Cod fiscal furnizor RO13267213
Client: IONESCU MARIA
Cod client 1002345678
Energie activa 230 kWh  x 0,7300   167,90
Total fara TVA  167,90
TVA 21%  35,26
TOTAL DE PLATA  203,16 lei
"""
RESTAURANT = """SC LA MAMA REST SRL
C.U.I. 15234567
Str. Episcopiei 9, Bucuresti
2 x Ciorba de vacuta      2 x 22,00   44,00 B
1 x Limonada                          18,00 B
T0TAL                                 62,00
CARD                                  62,00
TVA B 11%                              6,14
Nr. bon: 00087  Data 12-06-2026 13:41
"""
ALTEX = """ALTEX ROMANIA S.R.L.
CIF RO2864518
Monitor LG 27"            1.299,90 A
TOTAL                     1.299,9O
CARD                      1.299,90
TVA A 21%                   225,60
CUI CLIENT RO38123456
BON FISCAL 0012 DATA 05.06.2026
"""
KAUFLAND = """Kaufland Romania SCS
CIF: RO15991149
Hartie copiator A4       24,99 A
Dosare plastic x10       12,50 A
DISCOUNT                 -2,50
SUBTOTAL                 34,99
TOTAL                    34,99
NUMERAR                  50,00
REST                     15,01
TVA A 21%                 6,07
DATA 03/06/2026  ORA 10:02  BON 0456
"""
MOL = """MOL ROMANIA PETROLEUM PRODUCTS SRL
C.I.F. RO7745470
EVO BENZINA 95   31,25 L X 7,45
T O T A L        232,81
CARD             232,81
TVA A 21,00%      40,41
BF 000321  1O.06.2026 07:55
CIF CLIENT: 40123456
"""
NO_TOTAL = """PROFI ROM FOOD SRL
CIF RO11607939
Apa plata 2L  3,49
Servetele     5,99
DATA 01.06.2026
"""
NO_DATE = """DEDEMAN SRL
CIF RO2816464
Vopsea lavabila 15L   189,90
TOTAL                 189,90
CARD                  189,90
"""
CONTRADICTION = """PENNY MARKET SRL
CIF RO10562600
Cafea  45,00
TOTAL  45,00
CARD   54,00
DATA 02.06.2026
"""
PHARMACY = """DR. MAX S.R.L.
C.I.F.: RO26663310
Paracetamol 500mg      8,90 B
Dezinfectant 500ml    19,90 A
TOTAL                 28,80
CARD                  28,80
TVA A 21%              3,45
TVA B 11%              0,88
DATA: 08.06.2026
BON NR 0099
"""
OLD_RATES = """MEGA IMAGE SRL
CIF RO6719278
Cafea  25,00 A
Paine   5,00 B
TOTAL  30,00
NUMERAR 30,00
TVA A 19% 3,99
TVA B 9%  0,41
10.03.2025 12:00 BF 0001
"""
TWO_COLUMNS = """FACTURA  Seria ABC  Nr. 0045   Data: 14.06.2026
Furnizor: WEB STUDIO SRL          Cumparator: POPESCU ION PFA
CIF: RO30111222                   CIF: 38123456
Servicii gazduire web   1 buc  100,00  21,00
Total  100,00  21,00  121,00
TVA 21%: 21,00
Total de plata 121,00 RON
"""
CHITANTA = """CHITANTA Nr. 17
Data: 01.06.2026
Furnizor: IMOBILIARE CENTRAL SRL  CUI 12345678
Am primit de la POPESCU ION PFA
suma de 1.500,00 lei reprezentand chirie birou iunie
TOTAL: 1.500,00 lei
"""
RIDE = """Bolt Operations OU
VAT number: EE102090374
Receipt
Date: 2026-06-11
Ride fare  24.50
Total  24.50 RON
Payment: Visa ****1234
"""
NOISY_TOTAL = """CARTURESTI SRL
CIF RO12345674
Carte management   45,00
TOTAL              4S,00
DATA 09.06.2026
"""
GARBAGE = "~~ ;; .. ||| \n  ---  \n"

# name, text, expected fields of the single entry
GOOD = [
    ("lidl", LIDL, {"amount": D("66.47"), "date": date(2026, 6, 15), "payment": "bank",
                        "vat": D("10.68"), "tax_id": "RO22891860", "doc_type": "bon", "number": "0123",
                        "seller": "LIDL", "buyer": False}),
    ("omv", OMV, {"amount": D("300.07"), "date": date(2026, 6, 17), "payment": "cash",
                      "vat": D("52.08"), "tax_id": "RO11201891", "doc_type": "bon", "number": "0457",
                      "seller": "OMV PETROM", "buyer": True}),
    ("emag_invoice", EMAG, {"amount": D("4066.21"), "date": date(2026, 6, 10), "vat": D("705.71"),
                                "tax_id": "RO14399840", "doc_type": "factura", "number": "EMG 1234567",
                                "seller": "DANTE INTERNATIONAL", "buyer": True}),
    ("utility_invoice", UTILITY, {"amount": D("203.16"), "date": date(2026, 6, 2),
                                      "vat": D("35.26"), "tax_id": "RO13267213", "doc_type": "factura",
                                      "number": "HE 26012345", "seller": "HIDROELECTRICA",
                                      "buyer": False}),
    ("restaurant", RESTAURANT, {"amount": D("62.00"), "date": date(2026, 6, 12), "payment": "bank",
                                    "vat": D("6.14"), "tax_id": "15234567", "doc_type": "bon",
                                    "number": "00087", "seller": "LA MAMA", "buyer": False}),
    ("altex_noisy_total_confirmed_by_card", ALTEX,
     {"amount": D("1299.90"), "date": date(2026, 6, 5), "payment": "bank", "vat": D("225.60"),
          "tax_id": "RO2864518", "doc_type": "bon", "number": "0012", "seller": "ALTEX", "buyer": True}),
    ("kaufland_cash_and_change", KAUFLAND,
     {"amount": D("34.99"), "date": date(2026, 6, 3), "payment": "cash", "vat": D("6.07"),
          "tax_id": "RO15991149", "doc_type": "bon", "number": "0456", "seller": "Kaufland", "buyer": False}),
    ("mol_spaced_total_and_letter_o_in_date", MOL,
     {"amount": D("232.81"), "date": date(2026, 6, 10), "payment": "bank", "vat": D("40.41"),
          "tax_id": "RO7745470", "doc_type": "bon", "number": "000321", "seller": "MOL", "buyer": True}),
    ("pharmacy_two_rates_summed", PHARMACY,
     {"amount": D("28.80"), "date": date(2026, 6, 8), "payment": "bank", "vat": D("4.33"),
          "tax_id": "RO26663310", "doc_type": "bon", "number": "0099", "seller": "DR. MAX", "buyer": False}),
    ("old_rates_before_august_2025", OLD_RATES,
     {"amount": D("30.00"), "date": date(2025, 3, 10), "payment": "cash", "vat": D("4.40"),
          "tax_id": "RO6719278", "doc_type": "bon", "number": "0001", "seller": "MEGA IMAGE", "buyer": False}),
    ("invoice_two_columns", TWO_COLUMNS,
     {"amount": D("121.00"), "date": date(2026, 6, 14), "vat": D("21.00"), "tax_id": "RO30111222",
          "doc_type": "factura", "number": "ABC 0045", "seller": "WEB STUDIO SRL", "buyer": True}),
    ("chitanta", CHITANTA, {"amount": D("1500.00"), "date": date(2026, 6, 1),
                                "tax_id": "12345678", "doc_type": "chitanta", "number": "17",
                                "seller": "IMOBILIARE CENTRAL SRL"}),
    ("ride_receipt_english", RIDE, {"amount": D("24.50"), "date": date(2026, 6, 11),
                                        "payment": "bank", "seller": "Bolt", "buyer": False}),
]

# name, text, best-guess amount (or None when nothing can be offered)
UNSURE = [
    ("no_total_line", NO_TOTAL, None),
    ("no_date", NO_DATE, D("189.90")),
    ("card_line_contradicts_total", CONTRADICTION, D("45.00")),
    ("letter_in_total_and_nothing_to_confirm", NOISY_TOTAL, D("45.00")),
    ("garbage", GARBAGE, None),
    ("empty", "", None),
]


@pytest.mark.parametrize(("name", "text", "want"), GOOD, ids=[g[0] for g in GOOD])
def test_receipt_is_read(name, text, want):
    result = read_receipt_text(text, TODAY)
    assert result.status == "entries", result
    (entry,) = result.entries
    assert entry.kind == "expense"
    assert entry.amount == want["amount"]
    assert entry.currency == "RON"
    assert entry.date == want["date"]
    assert entry.raw == text
    if "payment" in want:
        assert entry.payment == want["payment"]
    if "vat" in want:
        assert entry.vat_amount == want["vat"]
    if "tax_id" in want:
        assert entry.counterparty_tax_id == want["tax_id"]
    if "doc_type" in want:
        assert entry.doc_type == want["doc_type"]
    if "number" in want:
        assert entry.doc_number == want["number"]
    assert want["seller"].lower() in (entry.counterparty or "").lower()
    if "buyer" in want:
        assert buyer_code_printed(text) is want["buyer"]
        if entry.doc_type == "bon":
            assert ("fără CIF" in entry.description) is (not want["buyer"])


@pytest.mark.parametrize(("name", "text", "guess"), UNSURE, ids=[u[0] for u in UNSURE])
def test_receipt_unsure_asks(name, text, guess):
    result = read_receipt_text(text, TODAY)
    assert result.status == "unsure", result
    assert result.question_ro and result.question_en
    if guess is None:
        assert result.entries == ()
    else:
        assert result.entries[0].amount == guess


def test_total_is_never_subtotal_change_or_cash_handed_over():
    result = read_receipt_text(KAUFLAND, TODAY)
    amount = result.entries[0].amount
    assert amount not in (D("50.00"), D("15.01"), D("6.07"))
    assert amount == D("34.99")


def test_future_or_very_old_date_is_not_trusted():
    text = NO_DATE + "DATA 01.01.2031\n"
    assert read_receipt_text(text, TODAY).status == "unsure"
    text = NO_DATE + "DATA 01.01.2012\n"
    assert read_receipt_text(text, TODAY).status == "unsure"


def test_due_date_is_not_the_document_date():
    text = EMAG.replace("Data emiterii: 10.06.2026\n", "")
    result = read_receipt_text(text, TODAY)
    assert result.status == "unsure"
    assert result.entries[0].date is None


def test_at_least_fifteen_receipt_texts():
    assert len(GOOD) + len(UNSURE) >= 15
