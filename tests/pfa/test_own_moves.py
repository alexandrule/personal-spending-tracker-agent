"""Money moved between the user's own accounts is never filed as an expense or income.

The rule (``app.pfa.own_moves``): a movement whose source and destination are both the
user's own is not an entry. The phrasings below were written from the rule, half in
Romanian and half in English; each is read for a Romanian and for a Moldovan user.
"""

from datetime import date

import pytest

from app.pfa.own_moves import is_own_move
from app.pfa.reader import is_own_account_move, normalize, read_message

TODAY = date(2026, 12, 30)

OWN_RO = [
    "am mutat 1500 lei de pe cardul de salariu pe cardul de economii",
    "transfer de pe Revolut pe BT 2000 lei",
    "am alimentat Revolut cu 300 lei",
    "am încărcat cardul Wise 250 EUR",
    "mi-am virat 4000 lei în contul curent",
    "am mutat bani la economii 1000 lei",
    "am depus 3000 lei numerar în contul meu",
    "am retras 700 USD de pe Payoneer pe cardul MAIB",
    "am convertit 500 EUR în lei pe Wise",
    "virament între conturile proprii 900 lei",
    "transfer intern 650 lei",
    "am trimis 1200 lei din contul meu ING în contul meu Revolut",
    "retragere Payoneer 400 USD pe contul meu",
    "am pus 2000 lei pe cardul meu personal",
    "am trimis bani de pe un card pe altul 300 lei",
    "am făcut un transfer între carduri de 450 lei",
    "am scos 600 USD de pe Wise pe MAIB",
    "din Payoneer în contul meu MICB 1000 USD",
    "mutat 5000 lei din contul firmei în contul personal",
    "am transferat 800 lei pe celălalt card al meu",
    "alimentare card Revolut 100 EUR",
    "schimbat 200 euro în lei",
    "transfer 700 lei din economii pe cardul meu",
    "mi-am mutat banii de pe Victoriabank pe MAIB, 2500 lei",
    "retragere numerar 400 lei",
    "am completat cardul cu 500 lei",
    "suplinire card 300 lei",
    "am cumpărat 200 euro cu 4000 lei",
    "de pe card pe card 200 lei",
    "transfer pe cardul propriu 350 lei",
]
OWN_EN = [
    "moved 600 EUR from Wise to Revolut",
    "topped up my Payoneer with 150 USD",
    "Payoneer payout 800 USD to my bank account",
    "transferred 1000 lei to my savings",
    "sent 350 USD from my PayPal to my bank",
    "withdrew 900 EUR from Wise to my card",
    "put 2000 lei cash into my account",
    "internal transfer 400 EUR",
    "wired 500 USD to myself",
    "top-up Revolut 200 lei",
    "moved money between my cards, 750 lei",
    "converted 300 USD to lei",
    "added 120 EUR to my Revolut wallet",
    "transfer from one account to another 5000 lei",
    "cash out Payoneer 500 USD",
    "self-transfer 300 EUR",
    "sent 400 EUR to my own Revolut",
    "moved 250 USD to my other account",
    "from my business account to my personal account 2000 lei",
    "transferred 1500 lei from my card to my savings account",
    "loaded 80 EUR onto my Wise card",
    "Wise withdrawal 700 EUR to bank",
    "funded my Revolut with 300 lei from my BT card",
    "moved funds from PayPal to Wise 420 USD",
    "deposited 1000 lei into my own account",
    "PayPal to bank transfer 300 USD",
    "exchange 200 EUR into MDL",
    "sent myself 100 EUR",
    "moved 900 USD from savings to checking",
    "payout from Payoneer to MAIB 700 USD",
]
# Someone else is at the other end: these must still be filed, with the right kind.
FILED = [
    ("transfer către furnizorul Hetzner 300 lei factura 9", "expense"),
    ("am transferat 500 lei lui Andrei pentru design", "expense"),
    ("am trimis 1200 lei către Acme SRL prin MAIB", "expense"),
    ("clientul mi-a transferat 2500 lei pe cardul meu", "income"),
    ("mi-au virat 3000 lei de la Studio SRL factura 14", "income"),
    ("am plătit 300 lei din contul meu pentru hosting factura 3", "expense"),
    ("plată de pe cardul meu către Orange 120 lei factura 5", "expense"),
    ("transfer bancar 800 lei chirie birou factura 2", "expense"),
    ("am trimis 300 lei pe cardul lui Vasile pentru traducere", "expense"),
    ("am transferat 2000 lei către contabil, factura 7", "expense"),
    ("Acme a plătit 1500 EUR în contul meu Wise", "income"),
    ("am virat 640 lei către SFS impozit", "expense"),
    ("am achitat factura Moldtelecom 250 lei prin MAIB", "expense"),
    ("am primit 500 lei pe cardul meu de la client Ion", "income"),
    ("sent 250 USD to my designer via Wise", "expense"),
    ("transferred 900 EUR to Maria Popescu for translation, invoice 4", "expense"),
    ("received a transfer of 700 EUR from Globex, invoice 21", "income"),
    ("wire transfer to Hetzner 20 EUR invoice 5", "expense"),
    ("paid 15 USD Payoneer fee", "expense"),
    ("client paid 1200 EUR to my Wise account, invoice 8", "income"),
    ("sent 80 USD to John for the logo", "expense"),
    ("bank transfer to Adobe 60 EUR invoice 3", "expense"),
    ("got paid 2000 USD by Globex on Payoneer", "income"),
    ("transferred 300 EUR to the supplier", "expense"),
    ("am completat formularul la notar 150 lei chitanță", "expense"),
    ("am cumpărat laptop 5000 lei factura 3", "expense"),
    ("bought hosting 300 EUR invoice 4", "expense"),
    ("PayPal fee 12 USD", "expense"),
]
COUNTRIES = [("RON", "RON"), ("MDL", "MDL")]


@pytest.mark.parametrize("text", OWN_RO + OWN_EN)
@pytest.mark.parametrize(("currency", "lei_means"), COUNTRIES)
def test_a_movement_between_own_accounts_is_asked_about_never_filed(
    text: str, currency: str, lei_means: str
) -> None:
    result = read_message(text, TODAY, currency, lei_means)
    assert result.status in ("unsure", "not_an_entry"), text
    if result.status == "unsure":
        # The question already asked for an ATM withdrawal.
        assert "între conturile tale" in result.question_ro
        assert "between your own accounts" in result.question_en
    assert is_own_account_move(text)


@pytest.mark.parametrize(("text", "kind"), FILED)
@pytest.mark.parametrize(("currency", "lei_means"), COUNTRIES)
def test_a_payment_to_or_from_someone_else_is_still_filed(
    text: str, kind: str, currency: str, lei_means: str
) -> None:
    result = read_message(text, TODAY, currency, lei_means)
    assert result.status == "entries", (text, result.question_ro)
    (entry,) = result.entries
    assert entry.kind == kind
    assert not is_own_move(normalize(text))


def test_there_are_at_least_twenty_phrasings_half_in_each_language() -> None:
    assert len(OWN_RO) >= 10 and len(OWN_EN) >= 10 and len(OWN_RO + OWN_EN) >= 20


def test_one_own_move_among_several_lines_makes_the_bot_ask() -> None:
    result = read_message("hosting 55 lei factura 89 card\ntransfer intern 500 lei", TODAY)
    assert result.status == "unsure" and "între conturile tale" in result.question_ro
    plain = read_message("hosting 55 lei factura 89 card\ndomeniu 60 lei factura 90 card", TODAY)
    assert plain.status == "entries" and len(plain.entries) == 2


@pytest.mark.parametrize(
    "text",
    [
        "am alimentat mașina 300 lei motorină bon",  # fuel, not a wallet top-up
        "hârtie imprimantă 45 lei bon",
        "abonament Revolut premium 45 lei factura 3",
        "comision Wise 12 lei",
    ],
)
def test_ordinary_expenses_that_mention_a_wallet_or_a_top_up_word_are_filed(text: str) -> None:
    assert not is_own_move(normalize(text))
    result = read_message(text, TODAY)
    assert result.status == "entries" and result.entries[0].kind == "expense"


def test_a_clients_payment_arriving_on_a_wallet_is_income_for_a_moldovan() -> None:
    for text in (
        "am primit 500 EUR de la Acme prin Payoneer",
        "received 800 USD from Globex via Wise",
        "mi-au intrat 9500 lei pe MAIB de la Studio SRL",
    ):
        result = read_message(text, TODAY, "MDL", "MDL")
        assert result.status == "entries" and result.entries[0].kind == "income", text
    # The payout of that money from the wallet to the user's own bank is a transfer.
    for text in (
        "am retras 500 EUR de pe Payoneer în contul meu MAIB",
        "Wise payout 800 USD to my Victoriabank account",
    ):
        assert read_message(text, TODAY, "MDL", "MDL").status == "unsure", text
