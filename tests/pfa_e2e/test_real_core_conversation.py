"""One whole conversation with the REAL bookkeeping core and a fake Telegram.

A brand-new user goes from /start to the exported registers. Nothing in the core is
faked except the network: exchange rates come from the BNR fixture files, and the receipt
photo goes through the real Tesseract when the binary is installed (otherwise the photo's
text is handed to the real receipt parser).

The test also counts the user's messages and taps up to the export, measures the bot's
processing time, and writes the full transcript as JSON (to ``PFA_E2E_TRANSCRIPT`` when
that environment variable is set, otherwise into pytest's temporary folder).
"""

from __future__ import annotations

import io
import json
import os
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_document import PfaDocument
from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.pfa import fx, ocr, receipts
from app.services.pfa.bot_service import to_core_record
from app.services.pfa.core import PfaCore, load_core
from tests.pfa.test_ocr import render_receipt
from tests.pfa.test_receipts import LIDL
from tests.pfa_platform.conftest import Bot

ANA = 4242
TODAY = date(2026, 6, 16)  # a Tuesday with a published BNR rate in the fixture
NOW = datetime(2026, 6, 16, 9, 30, tzinfo=UTC)
# OMFP 170/2015 cap. II pct. 18: the BNR rate of the last banking day BEFORE the operation,
# so an operation of 16.06.2026 uses the rate published on 15.06.2026 (4.4015), not the
# rate of the day itself (4.4016). tests/pfa/fixtures/nbrfxrates2026.xml
USD_RATE = Decimal("4.4015")
USD_RATE_SAME_DAY = Decimal("4.4016")
FIXTURE = Path(__file__).parents[1] / "pfa" / "fixtures" / "nbrfxrates2026.xml"
D = Decimal


class Conversation:
    """Sends what the user does, records every bot reply and how long the bot took."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot
        self.steps: list[dict[str, Any]] = []
        self.seconds = 0.0
        self._seen = 0

    async def _do(self, kind: str, shown: str, send) -> Any:
        started = time.perf_counter()
        response = await send()
        elapsed = time.perf_counter() - started
        self.seconds += elapsed
        replies = []
        for method, payload in self.bot.telegram.calls[self._seen :]:
            if method == "sendMessage":
                markup = payload["reply_markup"] or {}
                buttons = [b["text"] for row in markup.get("inline_keyboard", []) for b in row]
                replies.append({"text": payload["text"], "buttons": buttons})
            elif method == "sendDocument":
                replies.append({"document": payload["filename"], "bytes": len(payload["data"])})
        self._seen = len(self.bot.telegram.calls)
        self.steps.append(
            {
                "n": len(self.steps) + 1,
                "user": {"kind": kind, "sent": shown},
                "bot": replies,
                "action": response.action,
                "ms": round(elapsed * 1000, 1),
            }
        )
        return response

    async def say(self, text: str, lang: str = "ro") -> Any:
        return await self._do("message", text, lambda: self.bot.text(ANA, text, lang))

    async def tap(self, data: str, label: str) -> Any:
        return await self._do("tap", label, lambda: self.bot.tap(ANA, data))

    async def photo(self, data: bytes, shown: str) -> Any:
        return await self._do("photo", shown, lambda: self.bot.photo(ANA, data))

    def last_reply(self) -> str:
        return self.bot.telegram.last_text(ANA)

    def last_callbacks(self) -> list[str]:
        return [b["callback_data"] for b in self.bot.telegram.last_buttons(ANA)]


@pytest.fixture()
def real_core(monkeypatch: pytest.MonkeyPatch) -> tuple[PfaCore, str]:
    """The real core, with BNR served from the fixture file and a known receipt reader."""

    async def fixture_fetcher(url: str) -> str:
        return FIXTURE.read_text(encoding="utf-8")

    monkeypatch.setattr(fx, "_default", fx.BnrRates(fixture_fetcher, today=lambda: TODAY))
    monkeypatch.delenv("PFA_VISION_API_KEY", raising=False)  # never call a vision model here
    core = load_core()
    engine = ocr.TesseractEngine()
    try:
        import PIL  # noqa: F401

        has_pillow = True
    except ImportError:
        has_pillow = False
    if engine.available() and has_pillow:
        return core, "tesseract"

    async def typed_receipt(data: bytes, mime: str, today: date, lei_means: str = "RON"):
        # No Tesseract here: the receipt's text goes straight to the real receipt parser.
        return receipts.read_receipt_text(LIDL, today)

    return (
        PfaCore(
            read_message=core.read_message,
            read_receipt_image=typed_receipt,
            rate=core.rate,
            countries=core.countries,
        ),
        "receipt text (tesseract not installed)",
    )


def journal_rows(xlsx: bytes) -> tuple[list[tuple], tuple]:
    """(date, document, receipts cash, receipts bank, payments cash, payments bank) rows and
    the totals row, read back from the exported workbook."""
    from openpyxl import load_workbook

    sheet = load_workbook(io.BytesIO(xlsx))["Registru jurnal"]
    rows, totals = [], None

    def money(cells) -> tuple:
        return tuple(D(str(cell or 0)).quantize(D("0.01")) for cell in cells)

    for cells in sheet.iter_rows(values_only=True):
        if isinstance(cells[1], datetime | date):
            day = cells[1].date() if isinstance(cells[1], datetime) else cells[1]
            rows.append((day, cells[2], *money(cells[4:8])))
        elif cells[3] == "Total an":
            totals = money(cells[4:8])
    return rows, totals


async def test_from_start_to_exported_registers_with_the_real_core(
    db_session: Session, tmp_path: Path, real_core: tuple[PfaCore, str]
) -> None:
    core, receipt_reader = real_core
    bot = Bot(db_session, tmp_path / "pfa", core=core)
    bot.now = NOW
    chat = Conversation(bot)

    def records() -> list[PfaRecord]:
        return list(db_session.scalars(select(PfaRecord).order_by(PfaRecord.seq)))

    # --- sign-up: /start, the country (Romania and Moldova are registered) and three taps
    await chat.say("/start")
    assert "1 · În ce țară îți desfășori activitatea?" in chat.last_reply()
    await chat.tap("ob:country:RO", "România")
    assert chat.last_reply() == "2/4 · Cum este impozitat PFA-ul tău?"
    await chat.tap("ob:regime:sistem_real", "Sistem real")
    await chat.tap("ob:vat:0", "Nu (TVA)")
    assert "Ești și angajat sau pensionar?" in chat.last_reply()
    assert [b["text"] for b in bot.telegram.last_buttons(ANA)] == ["Nu", "Angajat", "Pensionar"]
    response = await chat.tap("ob:insurance:none", "Nu (angajat sau pensionar)")
    assert response.action == "onboarding_done"
    assert "/nume" in chat.last_reply()
    await chat.say("/nume Ana Popescu")

    # --- a Romanian expense with an invoice number, paid in cash
    await chat.say("toner imprimantă 245,50 lei factura FF-1234 numerar")
    assert chat.last_reply().startswith("Trecut în registru: 245,50 lei")
    assert "factură FF-1234" in chat.last_reply() and "Temei: " in chat.last_reply()
    assert "presupus" not in chat.last_reply()

    # --- an English expense
    await chat.say("bought printer paper for 45 lei, receipt, cash")
    assert "45,00 lei" in chat.last_reply()

    # --- one message with two entries
    response = await chat.say("domeniu 55 lei factura 89 card\ncontabil 120 lei factura 90 card")
    assert response.action == "saved"
    assert chat.last_reply().startswith("Trecut în registru (2):")

    # --- a mixed-use expense: the rules ask, the user taps "Uz mixt" and types the percentage
    response = await chat.say("curent 300 lei factura 9")
    assert response.action == "question"
    assert chat.last_reply().startswith("Utilitățile sunt pentru un spațiu folosit doar")
    utilities = records()[-1]
    assert utilities.status == "pending"
    response = await chat.tap(f"rc:{utilities.seq}:mixed", "Uz mixt")
    assert response.action == "question"  # no statutory percentage: the core asks for it
    assert "Legea nu dă un procent fix" in chat.last_reply()
    assert records()[-1].share == 0  # nothing is deducted before the user answers
    response = await chat.say("30%")
    assert response.action == "saved"
    utilities = records()[-1]
    assert (utilities.status, utilities.deductibility, utilities.share) == (
        "active",
        "limited",
        D("0.3000"),
    )
    assert "deductibil 30%" in chat.last_reply()
    # The message did not say how it was paid: bank is assumed, said, and fixed by a reply.
    assert chat.last_reply().endswith("Dacă ai plătit cash, răspunde „numerar”.")
    assert (utilities.payment, utilities.payment_assumed) == ("bank", True)
    response = await chat.say("numerar")
    assert response.action == "payment_set"
    assert (records()[-1].payment, records()[-1].payment_assumed) == ("cash", False)

    # --- an income
    await chat.say("încasat 1500 lei factura 12 de la Client SRL prin bancă")
    assert chat.last_reply().startswith("Trecut în registru: încasare 1.500,00 lei")

    # --- a USD expense, converted with the BNR rate of the last banking day before it
    await chat.say("hosting 20 USD invoice 77 card")
    hosting = records()[-1]
    assert (hosting.original_amount, hosting.original_currency) == (D("20.00"), "USD")
    assert hosting.fx_rate == USD_RATE and hosting.fx_rate != USD_RATE_SAME_DAY
    assert hosting.amount == D("88.03")  # 20 × 4.4015 = 88.03
    assert "88,03 lei" in chat.last_reply() and "20,00 USD × 4,4015" in chat.last_reply()

    # --- a receipt photo (LIDL, 66,47 lei, card, 15.06.2026)
    image = b"synthetic receipt"
    if receipt_reader == "tesseract":
        image = render_receipt(LIDL, angle=1.0, blur=0.6)
    response = await chat.photo(image, f"[photo of a LIDL receipt, read by: {receipt_reader}]")
    # Whatever the bot asks about the receipt, the user answers with one tap each time:
    # "yes, file it" when the reader was unsure, then "paid from my own money": groceries are
    # personal spending, which is not an operation of the business and is not filed.
    for _ in range(3):
        if response.action != "question":
            break
        callbacks = chat.last_callbacks()
        receipt = records()[-1]
        if f"rc:{receipt.seq}:ok" in callbacks:
            response = await chat.tap(f"rc:{receipt.seq}:ok", "Da, trece în registru")
        else:
            assert "Pare o cheltuială personală" in chat.last_reply()
            labels = [b["text"] for b in bot.telegram.last_buttons(ANA)]
            assert labels == [
                "E pentru activitate",
                "Personală, plătită din banii PFA",
                "Personală, plătită din bani personali",
            ]
            response = await chat.tap(
                f"rc:{receipt.seq}:c2", "Personală, plătită din bani personali"
            )
    assert response.action == "personal_not_filed"
    assert "Nu am trecut-o în registru" in chat.last_reply()
    receipt = records()[-1]
    assert (receipt.amount, receipt.date, receipt.doc_type) == (D("66.47"), date(2026, 6, 15), "bon")
    assert (receipt.status, receipt.source) == ("deleted", "photo")
    assert db_session.scalar(select(PfaDocument)) is None  # the photo is not kept either

    # --- the books
    await chat.say("/registru")
    summary = chat.last_reply()
    assert "2026" in summary and "1.500,00" in summary
    response = await chat.say("/export")
    assert response.action == "export"
    steps_to_export = len(chat.steps)
    seconds_to_export = chat.seconds
    xlsx, pdf = (d["data"] for d in bot.telegram.of("sendDocument", ANA))

    rows, totals = journal_rows(xlsx)
    # Exactly what was sent, in date order: receipts cash/bank, payments cash/bank.
    zero = D("0.00")
    # The personal groceries (LIDL, 66,47 lei) are not in the journal.
    assert [(row[0], *row[2:]) for row in rows] == [
        (TODAY, zero, zero, D("245.50"), zero),  # toner, cash
        (TODAY, zero, zero, D("45.00"), zero),  # printer paper, cash
        (TODAY, zero, zero, zero, D("55.00")),  # domain, card
        (TODAY, zero, zero, zero, D("120.00")),  # accountant, card
        (TODAY, zero, zero, D("300.00"), zero),  # utilities, cash after the fix
        (TODAY, zero, D("1500.00"), zero, zero),  # income, bank
        (TODAY, zero, zero, zero, D("88.03")),  # hosting, 20 USD
    ]
    assert "FF-1234" in rows[0][1]
    assert totals == (zero, D("1500.00"), D("590.50"), D("263.03"))
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000
    from openpyxl import load_workbook

    first_sheet = load_workbook(io.BytesIO(xlsx))["Registru jurnal"]
    header = " ".join(str(c.value) for row in first_sheet.iter_rows(max_row=6) for c in row)
    assert "Ana Popescu" in header  # the holder's real name, from /nume

    # The figures behind the summary, computed by Romania's rules from the saved records.
    country = core.country("RO")
    user = db_session.scalar(select(PfaUser))
    profile = bot.service._profile(user, 2026)
    core_records = [to_core_record(r) for r in records() if r.status == "active"]
    fiscal = country.build_fiscal_register(core_records, profile)
    taxes = country.estimate_taxes(fiscal, profile)
    assert fiscal.gross_income == D("1500")
    # Utilities count at 30%; the personal groceries are not in the books at all.
    by_seq = {r.seq: r for r in records()}
    assert by_seq[utilities.seq].share == D("0.3000")
    assert by_seq[receipt.seq].status == "deleted"
    assert fiscal.total_deductible + fiscal.non_deductible == D("853.53")  # every lei filed
    assert fiscal.non_deductible == D("210")  # 70% of the utilities
    # No internal confidence tag reaches the user, in any reply.
    for step in chat.steps:
        for reply in step["bot"]:
            for tag in ("[C1]", "[C2]", "[UNCONFIRMED]", "[CONFIRMED]"):
                assert tag not in reply.get("text", "")

    # --- the user's data and deleting the account
    response = await chat.say("/datele_mele")
    assert response.action == "my_data"
    mine = json.loads(bot.telegram.of("sendDocument", ANA)[-1]["data"])
    assert mine["user"]["holder_name"] == "Ana Popescu"
    assert (mine["user"]["country"], mine["user"]["regime"]) == ("RO", "sistem_real")
    # Seven filed records and the receipt that was not filed (kept as "deleted", shown to
    # the user as their data); its photo was removed.
    assert len(mine["records"]) == 8 and len(mine["documents"]) == 0
    assert [r["status"] for r in mine["records"]].count("deleted") == 1
    assert {r["book_currency"] for r in mine["records"]} == {"RON"}
    await chat.say("/sterge_cont")
    response = await chat.tap("del:yes", "Da, șterge tot")
    assert response.action == "account_deleted"
    assert db_session.scalar(select(PfaUser)) is None
    assert db_session.scalar(select(PfaRecord)) is None
    assert db_session.scalar(select(PfaDocument)) is None
    assert not [p for p in (tmp_path / "pfa").rglob("*") if p.is_file()]

    # --- what it took
    to_export = chat.steps[:steps_to_export]
    report = {
        "what": "PFA bot, real core, fake Telegram: from /start to the exported registers",
        "receipt_photo_read_by": receipt_reader,
        "fx": f"BNR fixture, 1 USD = {USD_RATE} RON (rate of the banking day before "
        f"{TODAY.isoformat()})",
        "from_start_to_export": {
            "user_messages": sum(s["user"]["kind"] == "message" for s in to_export),
            "user_taps": sum(s["user"]["kind"] == "tap" for s in to_export),
            "user_photos": sum(s["user"]["kind"] == "photo" for s in to_export),
            "user_actions_total": steps_to_export,
            "entries_filed": 7,
            "bot_processing_seconds": round(seconds_to_export, 3),
            "slowest_step_ms": max(s["ms"] for s in to_export),
        },
        "whole_conversation": {
            "user_actions_total": len(chat.steps),
            "bot_processing_seconds": round(chat.seconds, 3),
        },
        "final_register": {
            "journal_totals": {
                "receipts_cash": str(totals[0]),
                "receipts_bank": str(totals[1]),
                "payments_cash": str(totals[2]),
                "payments_bank": str(totals[3]),
            },
            "gross_income": str(fiscal.gross_income),
            "deductible_expenses": str(fiscal.total_deductible),
            "non_deductible_expenses": str(fiscal.non_deductible),
            "net_income": str(fiscal.net_income),
            "cas": str(taxes.cas),
            "cass": str(taxes.cass),
            "income_tax": str(taxes.income_tax),
            "estimated_total_to_pay": str(taxes.total),
            "open_flags": len(taxes.flags),
            "summary_sent_by_the_bot": summary,
        },
        "transcript": chat.steps,
    }
    target = Path(os.environ.get("PFA_E2E_TRANSCRIPT") or tmp_path / "e2e_transcript.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    assert steps_to_export <= 20
    assert seconds_to_export < 30


async def test_rules_reach_the_user_through_the_bot_with_the_real_core(
    db_session: Session, tmp_path: Path, real_core: tuple[PfaCore, str]
) -> None:
    """The verified rules, end to end: pensioner (no CAS), the share and the fixed-asset
    life read from the message or asked with one tap, client gifts as protocol, and an
    unrecognised item over 5.000 lei that is not expensed in full without a question."""
    core, _ = real_core
    bot = Bot(db_session, tmp_path / "pfa", core=core)
    bot.now = NOW
    chat = Conversation(bot)

    def records() -> list[PfaRecord]:
        return list(db_session.scalars(select(PfaRecord).order_by(PfaRecord.seq)))

    await chat.say("/start")
    await chat.tap("ob:country:RO", "România")
    await chat.tap("ob:regime:sistem_real", "Sistem real")
    await chat.tap("ob:vat:0", "Nu (TVA)")
    response = await chat.tap("ob:insurance:emp", "Angajat")
    assert "24.300 lei" in chat.last_reply()  # 6 × 4.050 lei, in plain words
    response = await chat.tap("ob:salary:1", "Da, cel puțin 24.300 lei")
    assert response.action == "onboarding_done"

    await chat.say("încasat 60000 lei factura 1 prin bancă")

    # The share is in the message: filed at 30% with no question (art. 68 alin. (5) lit. i)).
    response = await chat.say("factura telefonului 100 lei factura 7 card, 30% pentru activitate")
    assert response.action == "saved"
    assert (records()[-1].deductibility, records()[-1].share) == ("limited", D("0.3000"))

    # Fuel also used privately: 50% (art. 68 alin. (7) lit. k)), not "personal".
    response = await chat.say("motorină 200 lei bon 12 card, mașina e folosită și personal")
    assert response.action == "saved"
    assert records()[-1].share == D("0.5000")

    # Gifts for clients are protocol within its cap, not personal spending.
    response = await chat.say("cadouri pentru clienți 300 lei factura 8 card")
    assert response.action == "saved"
    assert (records()[-1].category, records()[-1].cap_key) == ("protocol", "protocol")

    # A laptop over the threshold: the life is asked with one tap and stored.
    response = await chat.say("laptop Dell 6500 lei factura 9 card")
    assert response.action == "question"
    assert "amortizezi" in chat.last_reply()
    laptop = records()[-1]
    life_buttons = [b for b in bot.telegram.last_buttons(ANA) if "ani" in b["text"]]
    assert [b["text"] for b in life_buttons] == ["2 ani", "3 ani", "4 ani"]
    response = await chat.tap(life_buttons[1]["callback_data"], "3 ani")
    assert response.action == "saved"
    laptop = records()[-1]
    assert (laptop.deductibility, laptop.useful_life_years) == ("depreciation", 3)

    # The life and the commissioning date stated in the message: no question at all.
    response = await chat.say(
        "mobilier birou 7200 lei factura 10 card, amortizare 9 ani, pus în funcțiune 10.06.2026"
    )
    assert response.action == "saved"
    desk = records()[-1]
    assert (desk.useful_life_years, desk.put_into_use) == (9, date(2026, 6, 10))
    assert desk.date == TODAY  # the commissioning date is not the payment date

    # Something the rules do not recognise, 8.000 lei: "for the activity" is not enough.
    response = await chat.say("strung industrial 8000 lei factura 11 card")
    assert response.action == "question"
    lathe = records()[-1]
    response = await chat.tap(f"rc:{lathe.seq}:full", "100% activitate")
    assert response.action == "question"
    assert [b["text"] for b in bot.telegram.last_buttons(ANA)][:2] == [
        "Bun durabil (se amortizează)",
        "Serviciu sau consumabile",
    ]
    assert records()[-1].status == "pending" and records()[-1].deductibility != "full"
    response = await chat.tap(f"rc:{lathe.seq}:c0", "Bun durabil (se amortizează)")
    assert response.action == "saved"
    assert records()[-1].deductibility == "depreciation"
    assert "⚠ de verificat" in chat.last_reply()

    # No document: nothing is deducted, and the reply says why.
    response = await chat.say("consumabile birou 90 lei numerar, n-am factură")
    assert response.action == "saved"
    assert records()[-1].deductibility == "none"
    assert records()[-1].doc_type == "other"  # "n-am factură" is not an invoice
    assert "Fără document justificativ nu se deduce" in chat.last_reply()
    assert "· factură ·" not in chat.last_reply()

    await chat.say("/registru")
    summary = chat.last_reply()
    assert "Deduceri care depind de reguli încă de verificat:" in summary
    for tag in ("[C1]", "[C2]", "[UNCONFIRMED]"):
        assert tag not in summary

    # /profil: the user becomes a pensioner; the estimate then has no CAS (art. 150 alin. (1)).
    before = chat.last_reply()
    assert "CAS (pensie): 12.150,00 lei" in before
    await chat.say("/profil")
    assert "angajat, salariu brut de cel puțin 24.300 lei pe an" in chat.last_reply()
    response = await chat.tap("pf:ins:pen", "Pensionar")
    assert response.action == "profile_saved"
    await chat.say("/registru")
    assert "CAS (pensie): 0,00 lei (nu se datorează: pensionar)" in chat.last_reply()


async def test_business_money_used_personally_stays_in_the_journal_with_the_real_core(
    db_session: Session, tmp_path: Path, real_core: tuple[PfaCore, str]
) -> None:
    """Round 2 of the scoring: owner withdrawals and personal payments from the PFA's money
    are journal payments that are never deducted (OMFP 170/2015 cap. V; Cod fiscal art. 68
    alin. (7) lit. a)); "for the activity" keeps the category's rules; mandatory dues, the
    sports membership and VAT for a VAT payer."""
    core, _ = real_core
    bot = Bot(db_session, tmp_path / "pfa", core=core)
    bot.now = NOW
    chat = Conversation(bot)

    def records() -> list[PfaRecord]:
        return list(db_session.scalars(select(PfaRecord).order_by(PfaRecord.seq)))

    def buttons() -> list[str]:
        return [b["text"] for b in bot.telegram.last_buttons(ANA)]

    await chat.say("/start")
    await chat.tap("ob:country:RO", "România")
    await chat.tap("ob:regime:sistem_real", "Sistem real")
    await chat.tap("ob:vat:0", "Nu (TVA)")
    await chat.tap("ob:insurance:none", "Nu")
    await chat.say("încasat 50000 lei factura 1 prin bancă")

    # An explicit owner withdrawal: filed as non-deductible, no question.
    response = await chat.say("am scos 500 lei din cont pentru mine")
    assert response.action == "saved"
    withdrawal = records()[-1]
    assert (withdrawal.status, withdrawal.category, withdrawal.deductibility) == (
        "active",
        "in_afara_cheltuielilor",
        "none",
    )

    # Groceries paid with the PFA's card: personal, but the money left the business.
    response = await chat.say("cumpărături Lidl 80 lei bon 3 card")
    assert response.action == "question"
    groceries = records()[-1]
    assert buttons()[:3] == [
        "E pentru activitate",
        "Personală, plătită din banii PFA",
        "Personală, plătită din bani personali",
    ]
    response = await chat.tap(f"rc:{groceries.seq}:c1", "Personală, plătită din banii PFA")
    assert response.action == "saved"
    groceries = records()[-1]
    assert (groceries.status, groceries.deductibility) == ("active", "none")
    assert "nedeductibil" in chat.last_reply() and "Registrul-jurnal" in chat.last_reply()

    # A car cost that "looks personal": "for the activity" is not 100%: the vehicle question
    # follows, and mixed use gives 50% (art. 68 alin. (7) lit. k)).
    response = await chat.say("RCA mașină personală 900 lei factura 4 card")
    assert response.action == "question"
    car = records()[-1]
    response = await chat.tap(f"rc:{car.seq}:c0", "E pentru activitate")
    assert response.action == "question"
    assert "Mașina este folosită exclusiv" in chat.last_reply()
    assert records()[-1].status == "pending"
    response = await chat.tap(f"rc:{car.seq}:mixed", "Uz mixt")
    assert response.action == "saved"
    assert (records()[-1].deductibility, records()[-1].share) == ("limited", D("0.5000"))

    # "Personal" to a category question, then "from my own money": not filed.
    response = await chat.say("benzină 200 lei bon 5 card")
    fuel = records()[-1]
    response = await chat.tap(f"rc:{fuel.seq}:personal", "Personal")
    assert response.action == "question"
    assert buttons()[:2] == [
        "Personală, plătită din banii PFA",
        "Personală, plătită din bani personali",
    ]
    response = await chat.tap(f"rc:{fuel.seq}:c1", "Personală, plătită din bani personali")
    assert response.action == "personal_not_filed"
    assert records()[-1].status == "deleted"

    # Mandatory dues to a professional body: 5% of gross income, not the 4,000 euro cap.
    response = await chat.say("cotizație CECCAR 300 lei chitanță 6 card")
    assert response.action == "saved"
    assert records()[-1].cap_key == "contributie_profesionala"
    # Dues that say neither: one tap.
    response = await chat.say("cotizație anuală 250 lei chitanță 7 card")
    assert response.action == "question"
    dues = records()[-1]
    assert buttons()[:2] == ["Obligatorie prin lege", "Asociație voluntară"]
    response = await chat.tap(f"rc:{dues.seq}:c1", "Asociație voluntară")
    assert response.action == "saved"
    assert records()[-1].cap_key == "cotizatii_profesionale"

    # The taxpayer's sports membership goes to its cap although it is "personal".
    response = await chat.say("abonament sală 200 lei bon 8 card, personal")
    assert response.action == "saved"
    assert records()[-1].cap_key == "abonament_sportiv"

    # The journal has the withdrawal and the personal payment; the fiscal register does not
    # deduct them.
    country = core.country("RO")
    user = db_session.scalar(select(PfaUser))
    profile = bot.service._profile(user, 2026)
    active = [to_core_record(r) for r in records() if r.status == "active"]
    journal = country.build_journal(active, 2026)
    paid = {row.record_id: row.payments_bank for row in journal.rows}
    assert paid[str(withdrawal.seq)] == D("500.00") and paid[str(groceries.seq)] == D("80.00")
    assert str(fuel.seq) not in paid
    fiscal = country.build_fiscal_register(active, profile)
    assert fiscal.non_deductible >= D("580")

    # A VAT payer: "cu TVA" takes the VAT out at the standard rate and says so.
    await chat.say("/profil")
    await chat.tap("pf:vat:1", "TVA: sunt plătitor")
    response = await chat.say("hosting 121 lei factura 20 card cu TVA")
    assert response.action == "saved"
    hosting = records()[-1]
    assert (hosting.amount, hosting.vat_amount) == (D("121.00"), D("21.00"))
    reply = chat.last_reply()
    assert "TVA 21,00 lei" in reply and "100,00 lei" in reply and "⚠ de verificat" in reply
    response = await chat.say("domeniu 60 lei factura 21 card")
    assert records()[-1].vat_amount is None
    assert "plătitor de TVA" in chat.last_reply() and "⚠ de verificat" in chat.last_reply()
