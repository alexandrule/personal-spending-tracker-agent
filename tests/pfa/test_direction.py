"""Direction of the money: the reader never guesses whether an amount came in or went out.

A message with a recognised paying context (a pay verb, a known expense word, a till
receipt, a shop) is a payment; one with a recognised receiving verb is income; anything
else that is built on a verb, and every message whose signals conflict, is ``unsure`` with
``ask == "direction"`` so the bot can offer its three one-tap answers.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.pfa.reader import read_message

TODAY = date(2026, 12, 30)
COUNTRIES = [("RON", "RON"), ("MDL", "MDL")]


def read(text: str, currency: str = "RON", lei: str = "RON"):
    return read_message(text, TODAY, currency, lei)


EVERYDAY = [
    ("metrou 5 lei bon", "5"),
    ("domeniu .ro 60 lei factura 9", "60"),
    ("toner 180 lei bon fiscal", "180"),
    ("am plătit 240 lei contabila", "240"),
    ("am platit 240 lei contabila", "240"),
    ("am cumpărat un monitor cu 900 lei", "900"),
    ("covrigi 4 lei", "4"),
    ("frizerie 70 lei", "70"),
    ("parking 12 lei receipt", "12"),
    ("bought a keyboard for 300 lei", "300"),
    ("server rental 25 EUR invoice 14", "25"),
    ("am dat 35 lei pe un cablu", "35"),
]


@pytest.mark.parametrize(("text", "amount"), EVERYDAY)
@pytest.mark.parametrize(("currency", "lei"), COUNTRIES)
def test_everyday_expenses_are_filed_without_a_question(text, amount, currency, lei):
    result = read(text, currency, lei)
    assert result.status == "entries", text
    assert result.ask is None
    assert [e.kind for e in result.entries] == ["expense"]
    assert result.entries[0].amount == Decimal(amount)


UNKNOWN_VERB_TOWARD_ME = [
    "mi-au pus 450 lei pe card",
    "mi-a lăsat 300 lei pe masă",
    "mi-a lasat 300 lei pe masa",
    "ne-au eliberat 900 lei",
    "au venit 1200 lei în cont",
    "au picat 800 lei pe card",
    "s-au creditat 640 lei în cont",
    "they zelled me 150 usd",
    "he venmoed me 90 usd",
    "300 eur landed on my card",
    "Andrei forwarded me 500 lei",
]


@pytest.mark.parametrize("text", UNKNOWN_VERB_TOWARD_ME)
@pytest.mark.parametrize(("currency", "lei"), COUNTRIES)
def test_money_moved_toward_the_user_with_an_unknown_verb_is_asked(text, currency, lei):
    result = read(text, currency, lei)
    assert result.status == "unsure", text
    assert result.ask == "direction", text
    assert result.question_ro and result.question_en


TOOK_FROM_SOMEONE = [
    "am luat 700 lei de la clientul din Brașov",
    "am luat 700 lei de la clientul din Brasov",
    "am ridicat banii de la Mihaela, 350 lei",
    "am luat 1500 de lei de la firma pentru care lucrez",
    "took 400 lei from the customer",
    "got 250 eur from a client",
    "900 lei de la Cristina",
    "600 lei from Daniel",
]


@pytest.mark.parametrize("text", TOOK_FROM_SOMEONE)
@pytest.mark.parametrize(("currency", "lei"), COUNTRIES)
def test_money_taken_from_someone_else_is_never_filed_as_an_expense(text, currency, lei):
    result = read(text, currency, lei)
    filed_expense = result.status == "entries" and any(e.kind == "expense" for e in result.entries)
    assert not filed_expense, text
    if result.status == "unsure":
        assert result.ask == "direction", text


@pytest.mark.parametrize(
    "text",
    [
        "mi-au aruncat 500 lei pe card de la client",
        "mi-a aruncat 2000 de lei pe card clientul pentru proiect",
        "clientul mi-a băgat 900 lei pe card pentru site",
        "clientul mi-a bagat 900 lei pe card pentru site",
    ],
)
def test_a_known_giving_verb_with_a_dative_and_a_client_is_income(text):
    result = read(text, "MDL", "MDL")
    assert result.status == "entries", text
    assert [e.kind for e in result.entries] == ["income"]


@pytest.mark.parametrize(
    "text",
    [
        "am aruncat 200 lei pe cardul lui Vasile",
        "am trimis 1300 lei către Delta SRL",
        "am virat 450 lei lui Sergiu pentru logo",
        "sent 80 EUR to the designer",
        "mi-a luat 15 lei banca, comision",
        "banca mi-a taxat 12 lei administrare cont",
        "it cost me 45 lei at the print shop",
    ],
)
@pytest.mark.parametrize(("currency", "lei"), COUNTRIES)
def test_money_the_user_sent_or_was_charged_stays_a_payment(text, currency, lei):
    result = read(text, currency, lei)
    assert result.status == "entries", text
    assert [e.kind for e in result.entries] == ["expense"]


@pytest.mark.parametrize(
    "text",
    [
        "mi-au rezolvat ceva, 320 lei",
        "am rezolvat cu Vlad, 260 lei",
        "we settled up, 140 lei",
        "avans 800 lei",
        "onorariu 1500 lei",
        "proiect broșură 2200 lei",
        "milestone 2 600 usd",
    ],
)
def test_an_amount_with_no_paying_or_receiving_context_is_asked(text):
    result = read(text)
    assert result.status == "unsure", text
    assert result.ask == "direction", text


# ------------------------------------------------------------------ interest and loans


@pytest.mark.parametrize(
    "text",
    [
        "dobândă primită 14 lei",
        "dobanda primita 14 lei",
        "am încasat dobânda la depozit, 37 lei",
        "banca mi-a dat dobândă 9 lei",
        "interest received on the account 11 lei",
        "got 6 lei interest from the bank",
        "dobândă 21 lei",
        "dobânzi 21 lei",
    ],
)
def test_interest_received_is_asked_never_filed_as_an_expense(text):
    result = read(text)
    assert result.status == "unsure", text
    assert result.ask == "direction"
    assert "pct. 7" in result.question_ro  # the rule the answer rests on is named


@pytest.mark.parametrize(
    "text",
    [
        "dobândă la credit 310 lei",
        "dobanda la credit 310 lei",
        "am plătit dobânda creditului, 310 lei",
        "dobânzi la împrumutul bancar 95 lei",
        "interest on the loan 120 lei",
        "paid mortgage interest 410 lei",
    ],
)
def test_interest_paid_on_a_loan_is_a_payment_not_income(text):
    result = read(text)
    assert result.status == "entries", text
    assert [e.kind for e in result.entries] == ["expense"]


@pytest.mark.parametrize(
    ("text", "principal", "interest"),
    [
        ("rată credit 1400 lei din care dobândă 350 lei", "1050", "350"),
        ("rata credit 1400 lei din care dobanda 350 lei", "1050", "350"),
        ("am plătit rata la credit 2000 lei, dobânda 480 lei", "1520", "480"),
        ("loan instalment 900 lei of which interest 200 lei", "700", "200"),
        ("rată credit: principal 1000 lei, dobândă 250 lei", "1000", "250"),
        ("dobândă 130 lei din rata de 800 lei la credit", "670", "130"),
    ],
)
def test_an_instalment_with_its_interest_is_split_into_principal_and_interest(
    text, principal, interest
):
    result = read(text)
    assert result.status == "entries", text
    assert [e.kind for e in result.entries] == ["expense", "expense"]
    amounts = sorted(e.amount for e in result.entries)
    assert amounts == sorted([Decimal(principal), Decimal(interest)])
    by_amount = {e.amount: e.description for e in result.entries}
    assert "Dobândă" in by_amount[Decimal(interest)]
    assert "principal" in by_amount[Decimal(principal)]


@pytest.mark.parametrize(
    "text",
    [
        "am luat un împrumut de 6000 lei",
        "am luat un imprumut de 6000 lei",
        "am primit împrumut 3000 lei de la fratele meu",
        "borrowed 2500 lei",
        "am luat un credit de 20000 lei",
        "took a loan 4000 lei",
    ],
)
def test_a_loan_received_is_asked_and_never_an_expense(text):
    result = read(text)
    assert result.status == "unsure", text
    assert result.ask == "direction"
    assert "art. 68" in result.question_ro


# ------------------------------------------------------------------ own money, pension


@pytest.mark.parametrize(
    "text",
    [
        "am pus 3000 lei din banii mei în contul PFA",
        "am pus 3000 lei din banii mei in contul PFA",
        "am depus 1500 lei bani proprii în contul firmei",
        "am virat 800 lei din economiile mele în contul de activitate",
        "aport 5000 lei",
        "put 700 lei of my own money into the business account",
        "deposited 900 lei from my savings to my business account",
    ],
)
def test_own_money_put_into_the_business_is_asked_with_its_own_question(text):
    result = read(text)
    assert result.status == "unsure", text
    assert result.ask == "direction"
    assert "art. 68 alin. (3) lit. a)" in result.question_ro


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("pensie facultativă 250 lei", "250"),
        ("pensie facultativa 250 lei", "250"),
        ("contribuție pilon 3 180 lei", "180"),
        ("contributie pilonul 3 180 lei", "180"),
        ("am plătit pilonul 3, 220 lei", "220"),
        ("pilon 3 400 lei", "400"),
        ("pillar 3 contribution 90 lei", "90"),
        ("voluntary pension 310 lei", "310"),
        ("PEPP 125 lei", "125"),
    ],
)
def test_a_voluntary_pension_contribution_is_a_payment_and_the_pillar_is_not_an_amount(
    text, amount
):
    result = read(text)
    assert result.status == "entries", text
    assert [e.kind for e in result.entries] == ["expense"]
    assert result.entries[0].amount == Decimal(amount)


@pytest.mark.parametrize("text", ["am primit pensia 1800 lei", "pensie 1800 lei", "pension 400 eur"])
def test_a_pension_received_is_still_asked_about(text):
    result = read(text)
    assert result.status == "unsure", text
    assert result.entries[0].kind == "income"


# ------------------------------------------------------------------ share, bonus, phone


@pytest.mark.parametrize(
    ("text", "share"),
    [
        ("masa de echipă 480 lei, partea mea 120 lei", "120"),
        ("masa de echipa 480 lei, partea mea 120 lei", "120"),
        ("cazare 900 lei în total, am dat eu 300 lei", "300"),
        ("taxi 60 lei din care partea mea 20 lei", "20"),
        ("the bill came to 360 lei, my share 90 lei", "90"),
        ("airbnb 1200 lei, I paid 400 lei", "400"),
        ("eu am dat 150 lei din 600 lei la chirie sala", "150"),
    ],
)
def test_a_total_and_my_share_is_one_expense_of_the_share(text, share):
    result = read(text)
    assert [e.amount for e in result.entries] == [Decimal(share)], text
    assert result.entries[0].kind == "expense"


@pytest.mark.parametrize("text", ["bonus 700 lei", "bonus de Crăciun 1200 lei", "got a bonus 300 eur"])
def test_a_bonus_is_asked_about_not_filed_as_an_expense(text):
    result = read(text)
    assert result.status == "unsure", text
    assert result.entries[0].kind == "income"


@pytest.mark.parametrize(
    "text",
    [
        "numărul meu e 0744 555 111",
        "sună-mă pe 0744.555.111",
        "tel +40 744 555 111",
        "my number is +373 69 123 456",
        "scrie-mi pe whatsapp 069 123 456",
    ],
)
def test_a_phone_number_is_not_an_amount(text):
    assert read(text).status == "not_an_entry", text


def test_an_amount_beside_a_phone_number_is_still_read():
    result = read("am plătit 85 lei curierul, tel 0744 555 111")
    assert result.status == "entries"
    assert [e.amount for e in result.entries] == [Decimal(85)]


@pytest.mark.parametrize("text", ["am spart 4 sute pe scule", "am tocat două sute pe reclame"])
def test_slang_spend_verbs_with_a_hundreds_amount_are_read(text):
    result = read(text)
    assert result.status == "entries", text
    assert result.entries[0].kind == "expense"
    assert result.entries[0].amount in (Decimal(400), Decimal(200))


@pytest.mark.parametrize(
    "text",
    ["traducere 300 lei fără contract", "reparație 150 lei n-am bon", "cleaning 90 lei no invoice"],
)
def test_a_negated_document_is_not_read_as_a_document(text):
    result = read(text)
    assert result.entries and result.entries[0].doc_type is None, text


# ------------------------------------------------------------------ cash withdrawals

WITHDRAWALS = [
    "am scos bani, 600 lei",
    "am retras numerar 400 lei",
    "am ridicat numerar 250 lei",
    "am luat 1000 lei cash de pe card",
    "am ridicat 700 lei numerar de pe cardul meu",
    "cash out 300 lei",
    "withdrew 500 lei",
    "took 200 lei in cash off my card",
]


@pytest.mark.parametrize("text", WITHDRAWALS)
@pytest.mark.parametrize(("currency", "lei"), COUNTRIES)
def test_a_cash_withdrawal_without_the_word_atm_is_never_filed(text, currency, lei):
    result = read(text, currency, lei)
    assert result.status == "unsure", text
    assert "între conturile tale" in result.question_ro


@pytest.mark.parametrize(
    "text",
    ["comision retragere numerar 8 lei", "fee for the cash withdrawal 2 eur"],
)
def test_the_fee_for_a_withdrawal_is_an_ordinary_expense(text):
    result = read(text, "MDL", "MDL")
    assert result.status == "entries", text
    assert result.entries[0].kind == "expense"
