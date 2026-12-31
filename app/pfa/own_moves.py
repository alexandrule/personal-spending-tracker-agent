"""Is a message about money moved between the user's own accounts?

The rule: a movement whose source and destination both belong to the user is neither an
expense nor income. That covers a transfer between the user's cards, accounts, wallets or
banks, a top-up of the user's own Payoneer / Wise / Revolut, a payout from such a wallet
to the user's bank, cash deposited into or withdrawn from the user's account, money put
into savings and currency exchanged for oneself.

The message is read in three steps, on text already lower-cased and stripped of
diacritics (``app.pfa.reader.normalize``):

1. *Certain* wording, which names both ends as the user's own: "între conturile mele",
   "to myself", "mi-am transferat", "from one account to another".
2. *Likely* wording: a verb of moving money together with a destination, or a source and a
   destination, that reads as the user's own ("pe cardul meu", "to my Wise", "from
   Revolut to ING", "top-up Payoneer", "payout from Wise").
3. *Someone else at the other end*: a client, a supplier, a named person or company, an
   invoice, a fee, a verb in the third person ("mi-au transferat", "paid me"). This
   cancels step 2, never step 1.

The caller asks the user before filing such a message; it never files it silently.
"""

from __future__ import annotations

import re

# Banks and money wallets a freelancer in Romania or Moldova holds in their own name.
_WALLET = r"(?:payoneer|wise|transferwise|revolut|paypal|skrill|paysera|n26|monobank|binance)"
_BANK = (
    r"(?:maib|micb|victoriabank|moldindconbank|moldova agroindbank|paynet|eximbank|fincombank"
    r"|procredit|energbank|comertbank|otp|bt|banca transilvania|bcr|brd|ing|raiffeisen"
    r"|unicredit|cec|libra|alpha bank|garanti|first bank|salt bank|privatbank)"
)
_HOLDER = rf"(?:{_WALLET}|{_BANK})"
# What money sits in.
_CONT_RO = r"(?:cont(?:ul|ului)?|card(?:ul|ului)?|portofel(?:ul|ului)?|iban(?:ul)?|depozit(?:ul)?)"
_CONT_EN = r"(?:account|card|wallet|balance|iban)"
_MINE_RO = (
    r"(?:meu|mea|mele|al meu|a mea|personal\w*|propriu|proprie|de economii|curent|de salariu)"
)
_MINE_EN = r"(?:my|own)"
_EXTRA_EN = r"(?:(?:own|other|personal|business|main|second|savings|current|checking|bank)\s+)*"

# A noun phrase that reads as one of the user's own places for money:
# "contul meu", "cardul MAIB", "Revolut", "my Wise account", "my savings", "my bank".
_OWN_PLACE = (
    rf"(?:{_CONT_RO}(?:\s+{_MINE_RO})?(?:\s+(?:de la\s+|de pe\s+|din\s+|la\s+)?{_HOLDER})?"
    rf"|(?:{_MINE_EN}\s+)?{_EXTRA_EN}(?:{_HOLDER}\s+)?(?:{_CONT_EN}|savings|bank)"
    rf"|(?:{_MINE_EN}\s+)?{_HOLDER}(?:\s+(?:{_CONT_RO}|{_CONT_EN}))?"
    r"|economii|savings|checking)"
)
# A place that is the user's own beyond doubt (a possessive, or savings).
_MY_PLACE = (
    rf"(?:{_CONT_RO}\s+(?:{_MINE_RO})(?:\s+(?:de la\s+|de pe\s+|din\s+|la\s+)?{_HOLDER})?"
    r"|(?:cont|card|portofel)\s+(?:personal\w*|propriu|proprie)"
    # "celălalt card", "al doilea cont": another one of the user's own
    r"|(?:celalalt|cealalta|al doilea|alt)\s+(?:cont|card|portofel)(?:\s+(?:al meu|meu))?"
    rf"|{_MINE_EN}\s+{_EXTRA_EN}(?:{_HOLDER}\s+)?(?:{_CONT_EN}|savings|bank|{_HOLDER})"
    r"|(?:contul de\s+)?economii|savings|checking)"
)
_FROM = r"(?:de pe|din|de la|dintr[- ]un|dintr[- ]o|from|out of|off)"
_TO = r"(?:pe|in|la|catre|spre|to|into|onto)"
_GAP = r"(?:\s+\S+){0,4}?"  # an amount and a currency may sit between the two ends

# Verbs and nouns of moving money (not of buying or paying for something).
_MOVE = (
    r"(?:transfer\w*|virament\w*|virat\w*|mutat\w*|trimis\w*|alimentat\w*|alimentare"
    r"|incarcat\w*|incarcare|reincarcat\w*|reincarcare|completat\w*|completare|suplinit\w*"
    r"|suplinire|depus\w*|depunere|pus|bagat|adaugat|trecut"
    r"|retras\w*|retragere|scos|convertit\w*|schimbat\w*|moved?|moving|sent|send|wired?"
    r"|topped|top[- ]?up|loaded|funded|deposited|deposit|put|added|withdrew|withdrawn"
    r"|withdrawal|payout|paid out|cashed out|cash out|converted|exchanged)"
)
_TOP_UP = (
    r"(?:alimentat\w*|alimentare|incarcat\w*|incarcare|reincarcat\w*|reincarcare"
    r"|completat\w*|completare|suplinit\w*|suplinire"
    r"|top[- ]?up|topped up|loaded|funded|added (?:money|funds|cash) to)"
)
_PAY_OUT = (
    r"(?:retras\w*|retragere|scos|scoatere|withdrew|withdrawn|withdrawal|withdraw|payout"
    r"|paid out|cashed out|cash out)"
)


# Taking cash out: the verb, the cash, and a few words (the amount) in between.
_TAKE = (
    r"(?:luat|ridicat|scos|retras|tras|took|taken|pulled|lifted|got|drew|withdrew|withdrawn"
    r"|grabbed)"
)
_CASH = r"(?:cash|numerar|bani gheata|bani lichizi|lichizi|bani)"
_ANY = r"(?:\s+\S+){0,5}?\s+"


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern)


# 1. Certain: both ends are named as the user's own.
_CERTAIN = _rx(
    r"\b(?:"
    r"intre (?:conturi\w*|carduri\w*|portofele\w*|banci\w*)"
    r"|between (?:(?:my|own|the|two|both)\s+)*(?:accounts|cards|wallets|banks)"
    r"|(?:dintr[- ]un|de pe un|din) (?:cont|card) (?:in|pe) (?:altul|celalalt)"
    r"|from one (?:account|card|wallet|bank) to (?:another|the other)"
    r"|mi[- ]am (?:transferat|virat|mutat)"
    r"|mi[- ]am trimis (?:bani\w*|suma|\d)"
    rf"|mi[- ]am (?:alimentat|incarcat|reincarcat) (?:{_CONT_RO}|{_HOLDER})"
    r"|to myself|(?:sent|paid|transferred|wired|moved) myself"
    r"|transfer intern|internal transfer|transfer propriu|self[- ]transfer|own transfer"
    r"|(?:conturi|carduri) proprii|own (?:accounts?|cards?)"
    # buying or selling foreign currency, an exchange office
    r"|(?:bought|purchased|sold|cumparat|vandut)\s+\d[\d.,]*\s*"
    r"(?:eur|euro|usd|dolari|dollars|gbp|lire|chf|franci)\b"
    r"|casa de schimb|exchange office|currency exchange|schimb valutar"
    r")\b"
)
# 2. Likely, unless someone else is at the other end.
_LIKELY = (
    # a movement into a place that is the user's own
    _rx(rf"\b{_MOVE}\b.*\b{_TO}\s+{_MY_PLACE}\b"),
    _rx(rf"\b{_TO}\s+{_MY_PLACE}\b.*\b{_MOVE}\b"),
    # a movement into a wallet or bank named without a possessive: "am mutat 500 pe Revolut"
    _rx(rf"\b{_MOVE}\b.*\b{_TO}\s+(?:{_MINE_EN}\s+)?{_HOLDER}\b"),
    # from one own place to another
    _rx(rf"\b{_FROM}\s+{_OWN_PLACE}{_GAP}\s+{_TO}\s+{_OWN_PLACE}\b"),
    # top-up of a wallet, card or account
    _rx(rf"\b{_TOP_UP}(?:\s+\S+){{0,3}}?\s+{_OWN_PLACE}\b"),
    _rx(rf"\b{_OWN_PLACE}\s+{_TOP_UP}\b"),
    # a payout or withdrawal from a wallet
    _rx(rf"\b{_PAY_OUT}\b.*\b{_FROM}\s+(?:{_MINE_EN}\s+)?(?:{_CONT_RO}\s+)?{_WALLET}\b"),
    _rx(rf"\b{_WALLET}\s+{_PAY_OUT}\b"),
    _rx(rf"\b{_PAY_OUT}\s+{_WALLET}\b"),
    # "am mutat bani", "moved money"
    _rx(r"\b(?:am mutat|mutat|moved|moving) (?:bani\w*|money|funds|cash|\d)"),
    # currency exchanged for oneself
    _rx(
        r"\b(?:convertit|schimbat|schimb|conversie|converted|exchanged|exchange|conversion"
        r"|swapped|swap)\b.*\b(?:in|to|into|pe)\s+"
        r"(?:lei|ron|mdl|eur|euro|usd|dolari|dollars|gbp|lire)\b"
    ),
    # straight from a wallet to an own place: "PayPal to bank transfer"
    _rx(rf"\b{_WALLET}\s+{_TO}\s+{_OWN_PLACE}\b"),
    # cash taken from the user's own card or account, with or without the word "ATM":
    # "am luat 500 lei cash de pe card", "took 200 in cash off my card"
    _rx(rf"\b{_TAKE}\b{_ANY}\b{_CASH}\b{_ANY}\b{_FROM}\s+{_OWN_PLACE}\b"),
    _rx(rf"\b{_TAKE}\b{_ANY}\b{_FROM}\s+{_OWN_PLACE}\b{_ANY}\b{_CASH}\b"),
    # "am scos bani", "am retras numerar", "cash out", "withdrew cash"
    _rx(rf"\b(?:scos|retras|ridicat|withdrew|withdrawn|took out|pulled out)\s+(?:niste\s+|some\s+)?{_CASH}\b"),
    _rx(r"\bcash(?:ed)? out\b"),
)
# 3. Someone else at the other end.
_OTHER_PARTY = _rx(
    r"\b(?:client\w*|customer\w*|furnizor\w*|supplier\w*|vendor\w*|contractor\w*|angajat\w*"
    r"|employee\w*|srl|s\.r\.l|pfa|ltd|llc|gmbh|inc|factur\w*|invoice\w*|chitant\w*"
    r"|comision\w*|fee|fees|taxa|abonament\w*|subscription|chirie|rent"
    r"|platit\w*|achitat\w*|cumparat\w*|paid(?! out)|bought|purchase\w*"
    r"|mi[- ]?a(?:u)?|ne[- ]?a(?:u)?|sent me|paid me|gave me|pays me)\b"
)
# "către Ion", "lui Andrei", "to Maria", "de la Acme", "from Globex": a name, unless the
# words that follow are one of the user's own places.
_TOWARD = _rx(r"\b(?:catre|lui|doamnei|domnului|to|de la|from)\s+")
_NOT_A_PARTY = _rx(
    r"(?:(?:my|the|a|an|own|other|another|one|un|o|alt|celalalt)\s+)*"
    rf"(?:{_OWN_PLACE}|myself|mine|bancomat\w*|atm|banca|bank|cash|numerar|another|the other"
    r"|altul|celalalt|lei|ron|mdl|eur|euro|usd|gbp|dolari|\d)\b"
)


# A bank or wallet name, for callers that must not take "de la Payoneer" for a person.
HOLDER_RE = _rx(rf"^{_HOLDER}$")


def _names_someone_else(text: str) -> bool:
    if _OTHER_PARTY.search(text):
        return True
    return any(not _NOT_A_PARTY.match(text, found.end()) for found in _TOWARD.finditer(text))


def is_own_move(normalized: str) -> bool:
    """True when the (normalized) message reads as money moved between the user's own
    accounts. See the module docstring for the rule."""
    text = " ".join(normalized.split())
    if _CERTAIN.search(text):
        return True
    if not any(pattern.search(text) for pattern in _LIKELY):
        return False
    return not _names_someone_else(text)
