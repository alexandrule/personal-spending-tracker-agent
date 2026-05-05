from enum import StrEnum


class ExpenseSource(StrEnum):
    CHAT = "chat"
    VOICE = "voice"
    CARD = "card"
    CASH = "cash"
    IMPORT = "import"
