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
USD_RATE = Decimal("4.4016")  # tests/pfa/fixtures/nbrfxrates2026.xml, 16.06.2026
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
        elif cells[3] == "Total":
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

    # --- sign-up: /start and three taps (one country registered: no country question)
    await chat.say("/start")
    assert "1/3 · Cum este impozitat PFA-ul tău?" in chat.last_reply()
    await chat.tap("ob:regime:sistem_real", "Sistem real")
    await chat.tap("ob:vat:0", "Nu (TVA)")
    response = await chat.tap("ob:insurance:0", "Nu (angajat sau pensionar)")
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
    response = await chat.say("domeniu 55 lei factura 89 card\ncurs online 120 lei factura 90 card")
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

    # --- a USD expense, converted with the BNR rate of the day (fixture)
    await chat.say("hosting 20 USD invoice 77 card")
    hosting = records()[-1]
    assert (hosting.original_amount, hosting.original_currency) == (D("20.00"), "USD")
    assert hosting.fx_rate == USD_RATE
    assert hosting.amount == D("88.03")  # 20 × 4.4016 = 88.032
    assert "88,03 lei" in chat.last_reply() and "20,00 USD × 4,4016" in chat.last_reply()

    # --- a receipt photo (LIDL, 66,47 lei, card, 15.06.2026)
    image = b"synthetic receipt"
    if receipt_reader == "tesseract":
        image = render_receipt(LIDL, angle=1.0, blur=0.6)
    response = await chat.photo(image, f"[photo of a LIDL receipt, read by: {receipt_reader}]")
    # Whatever the bot asks about the receipt, the user answers with one tap each time:
    # "yes, file it" when the reader was unsure, "personal" for the groceries.
    for _ in range(3):
        if response.action != "question":
            break
        callbacks = chat.last_callbacks()
        receipt = records()[-1]
        if f"rc:{receipt.seq}:ok" in callbacks:
            response = await chat.tap(f"rc:{receipt.seq}:ok", "Da, trece în registru")
        else:
            response = await chat.tap(f"rc:{receipt.seq}:personal", "Personal")
    assert response.action == "saved"
    receipt = records()[-1]
    assert (receipt.amount, receipt.date, receipt.doc_type) == (D("66.47"), date(2026, 6, 15), "bon")
    assert (receipt.payment, receipt.source) == ("bank", "photo")
    assert receipt.buyer_code_on_receipt is False
    assert db_session.scalar(select(PfaDocument)) is not None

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
    assert [(row[0], *row[2:]) for row in rows] == [
        (date(2026, 6, 15), zero, zero, zero, D("66.47")),  # LIDL receipt, card
        (TODAY, zero, zero, D("245.50"), zero),  # toner, cash
        (TODAY, zero, zero, D("45.00"), zero),  # printer paper, cash
        (TODAY, zero, zero, zero, D("55.00")),  # domain, card
        (TODAY, zero, zero, zero, D("120.00")),  # course, card
        (TODAY, zero, zero, D("300.00"), zero),  # utilities, cash after the fix
        (TODAY, zero, D("1500.00"), zero, zero),  # income, bank
        (TODAY, zero, zero, zero, D("88.03")),  # hosting, 20 USD
    ]
    assert "FF-1234" in rows[1][1] and "0123" in rows[0][1]
    assert totals == (zero, D("1500.00"), D("590.50"), D("329.50"))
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
    # Utilities count at 30%; the personal groceries not at all.
    by_seq = {r.seq: r for r in records()}
    assert by_seq[utilities.seq].share == D("0.3000")
    assert by_seq[receipt.seq].deductibility == "none"
    assert fiscal.total_deductible + fiscal.non_deductible == D("920")  # every lei paid out
    assert fiscal.non_deductible >= D("66") + D("210")  # groceries + 70% of the utilities

    # --- the user's data and deleting the account
    response = await chat.say("/datele_mele")
    assert response.action == "my_data"
    mine = json.loads(bot.telegram.of("sendDocument", ANA)[-1]["data"])
    assert mine["user"]["holder_name"] == "Ana Popescu"
    assert (mine["user"]["country"], mine["user"]["regime"]) == ("RO", "sistem_real")
    assert len(mine["records"]) == 8 and len(mine["documents"]) == 1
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
        "fx": f"BNR fixture, 1 USD = {USD_RATE} RON on {TODAY.isoformat()}",
        "from_start_to_export": {
            "user_messages": sum(s["user"]["kind"] == "message" for s in to_export),
            "user_taps": sum(s["user"]["kind"] == "tap" for s in to_export),
            "user_photos": sum(s["user"]["kind"] == "photo" for s in to_export),
            "user_actions_total": steps_to_export,
            "entries_filed": 8,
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
