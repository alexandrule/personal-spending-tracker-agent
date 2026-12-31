"""One whole Moldovan conversation with the REAL bookkeeping core and a fake Telegram.

A brand-new user in the Republic of Moldova (antreprenor independent) goes from /start
to the exported journal. Nothing in the core is faked except the network and the camera:
BNM exchange rates come from a saved document, and the receipt photo's text is handed to
the real receipt parser through the real ``read_receipt_image``.

The transcript is written as JSON (to ``PFA_E2E_TRANSCRIPT_MD`` when that environment
variable is set, otherwise into pytest's temporary folder), in the same shape as the
Romanian one.
"""

from __future__ import annotations

import io
import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_document import PfaDocument
from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.pfa import fx, ocr
from app.services.pfa.bot_service import to_core_record
from app.services.pfa.core import PfaCore, load_core
from tests.pfa_e2e.test_real_core_conversation import ANA as ION
from tests.pfa_e2e.test_real_core_conversation import Conversation
from tests.pfa_md.test_md_reader import RECEIPT, TextEngine
from tests.pfa_platform.conftest import Bot

TODAY = date(2026, 12, 30)  # the day of the saved BNM document
NOW = datetime(2026, 12, 30, 9, 30, tzinfo=UTC)
FIXTURE = Path(__file__).parents[1] / "pfa_md" / "fixtures" / "bnm_2026-12-30.xml"
EUR, USD, RON = Decimal("20.0250"), Decimal("18.7518"), Decimal("3.7427")
D = Decimal


@pytest.fixture()
def real_core(monkeypatch: pytest.MonkeyPatch) -> PfaCore:
    """The real core with BNM served from the saved document and no vision model."""
    asked: list[str] = []

    async def bnm_fetcher(url: str) -> str:
        asked.append(url)
        return FIXTURE.read_text(encoding="utf-8")

    async def no_bnr(url: str) -> None:
        raise AssertionError("a Moldovan user's amounts must never be converted through BNR")

    monkeypatch.setattr(fx, "_bnm_default", fx.BnmRates(bnm_fetcher, today=lambda: TODAY))
    monkeypatch.setattr(fx, "_default", fx.BnrRates(no_bnr, today=lambda: TODAY))
    monkeypatch.delenv("PFA_VISION_API_KEY", raising=False)
    core = load_core()

    async def typed_receipt(data: bytes, mime: str, today: date, lei_means: str):
        # The camera is the only fake: the receipt's text goes through the real reader.
        return await ocr.read_receipt_image(
            data, mime, today, engines=[TextEngine(RECEIPT)], lei_means=lei_means
        )

    return PfaCore(
        read_message=core.read_message,
        read_receipt_image=typed_receipt,
        rate=core.rate,
        countries=core.countries,
    )


async def test_moldova_from_start_to_exported_journal_with_the_real_core(
    db_session: Session, tmp_path: Path, real_core: PfaCore
) -> None:
    bot = Bot(db_session, tmp_path / "pfa", core=real_core)
    bot.now = NOW
    chat = Conversation(bot)

    def records() -> list[PfaRecord]:
        return list(db_session.scalars(select(PfaRecord).order_by(PfaRecord.seq)))

    # --- sign-up: /start, the country, "Nu știu" (a description, not advice), the regime
    await chat.say("/start")
    assert "\n1 · În ce țară îți desfășori activitatea?" in chat.last_reply()
    await chat.tap("ob:country:MD", "Moldova")
    assert chat.last_reply() == "2 · Sub ce formă lucrezi?"
    assert len(chat.last_callbacks()) == 6  # five regimes and "Nu știu"
    response = await chat.tap("ob:regime:unknown", "Nu știu")
    assert response.action == "onboarding_help"
    assert "descriere, nu sfat" in chat.last_reply() and "CET18" in chat.last_reply()
    response = await chat.tap("ob:regime:antreprenor", "Antreprenor independent (freelancer)")
    assert response.action == "onboarding_done"  # no further question: none changes a figure
    assert chat.last_reply().startswith("Gata! Trimite prima încasare")  # not an expense
    assert "impozit unic pe venitul brut" in chat.last_reply()
    assert "evidență de lucru" in chat.last_reply()
    await chat.say("/nume Ion Rusu")

    # --- income in euro through Payoneer, converted at the BNM rate of the day
    await chat.say("am primit 500 EUR de la Acme prin Payoneer")
    reply = chat.last_reply()
    assert reply.startswith("Trecut în registru: încasare 10.012,50 lei")
    assert "500,00 EUR × 20,0250" in reply and "CF art. 21 alin. (4)" in reply
    assert "⚠ de verificat" in reply and "presupus" not in reply
    assert "UNCONFIRMED" not in reply and "[C" not in reply
    first = records()[-1]
    assert (first.kind, first.payment, first.counterparty) == ("income", "bank", "Acme")
    assert (first.book_currency, first.fx_rate) == ("MDL", EUR)

    # --- income in lei on a Moldovan bank account, with an invoice
    await chat.say("mi-au intrat 9500 lei pe MAIB de la Studio SRL factura 7")
    assert "încasare 9.500,00 lei" in chat.last_reply()

    # --- an English message, dollars through Wise
    await chat.say("received 800 USD from Globex via Wise")
    assert "15.001,44 lei" in chat.last_reply()  # 800 × 18.7518

    # --- expenses: recorded, and the bot says they do not change the tax
    await chat.say("hosting 20 USD invoice 77 card")
    reply = chat.last_reply()
    assert reply.startswith("Trecut în registru: 375,04 lei")  # 20 × 18.7518 = 375.036
    assert "nu schimbă impozitul" in reply and "Temei: CF art. 69^22, 69^24\n" in reply
    assert "[C1]" not in reply
    await chat.say("abonament internet 250 lei 50 bani bon numerar")
    assert "250,50 lei" in chat.last_reply()
    internet = records()[-1]
    assert (internet.amount, internet.payment, internet.deductibility) == (
        D("250.50"),
        "cash",
        "none",
    )

    # --- Romanian lei stay RON and are converted to MDL
    await chat.say("taxi București 80 lei românești bon numerar")
    taxi = records()[-1]
    assert (taxi.original_amount, taxi.original_currency, taxi.fx_rate) == (D("80.00"), "RON", RON)
    assert taxi.amount == D("299.42")  # 80 × 3.7427 = 299.416

    # --- a salary is not business income: the bot asks, the user drops it
    response = await chat.say("salariu 12000 lei")
    assert response.action == "question"
    salary = records()[-1]
    assert salary.status == "pending"
    response = await chat.tap(f"rc:{salary.seq}:no", "Renunță")
    assert response.action == "dropped"

    # --- money moved between the user's own accounts is not an entry: asked, then dropped
    response = await chat.say("mi-am trimis 800 lei de pe MAIB pe Victoriabank")
    assert response.action == "question"
    assert "între conturile tale" in chat.last_reply()
    moved = records()[-1]
    response = await chat.tap(f"rc:{moved.seq}:no", "Renunță")
    assert response.action == "dropped"

    # --- a receipt photo in lei (Linella, 145,50, card, 29.12.2026)
    response = await chat.photo(b"photo of a receipt", "[photo of a Linella receipt, typed OCR]")
    for _ in range(2):
        if response.action != "question":
            break
        receipt = records()[-1]
        response = await chat.tap(f"rc:{receipt.seq}:ok", "Da, trece în registru")
    assert response.action == "saved"
    receipt = records()[-1]
    assert (receipt.amount, receipt.book_currency, receipt.date) == (
        D("145.50"),
        "MDL",
        date(2026, 12, 29),
    )
    assert receipt.original_amount is None and receipt.doc_type == "bon"

    # --- the books: summary, dates, export
    await chat.say("/registru")
    summary = chat.last_reply()
    assert "Moldova 2026 · Antreprenor independent" in summary
    assert "Venit brut încasat: 34.513,94 lei" in summary
    assert "Impozit unic, de la începutul anului: 5.177,09 lei" in summary
    assert "\n   CF art. 69^25\n" in summary and "1.165.486,06 lei" in summary
    assert "Total estimat pe an (parțial: fără diferența AOAM până la prima fixă" in summary
    for tag in ("[C1]", "[C2]", "UNCONFIRMED"):
        assert tag not in summary
    assert "de plătit până la 25 ianuarie 2027" in summary
    assert "Nu schimbă impozitul" in summary and "⚠ de verificat" in summary
    for romanian_only in ("CASS", "D212", "RON", "Declarația unică"):
        assert romanian_only not in summary
    response = await chat.say("/scadente")
    assert response.action == "deadlines"
    dates = chat.last_reply()
    assert "25 ianuarie 2027" in dates and "5.177,09 lei" in dates and "12.2026" in dates
    response = await chat.say("/export")
    assert response.action == "export"
    steps_to_export = len(chat.steps)
    seconds_to_export = chat.seconds
    xlsx, pdf = (d["data"] for d in bot.telegram.of("sendDocument", ION))
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000

    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(xlsx))
    assert workbook.sheetnames == ["Jurnal", "Estimare", "Reguli"]
    rows = [row for row in workbook["Jurnal"].iter_rows(values_only=True)]
    header = " ".join(str(c) for row in rows[:6] for c in row if c is not None)
    assert "Ion Rusu" in header and "Republica Moldova" in header
    assert "nu formular oficial" in header
    entries = [row for row in rows if isinstance(row[1], datetime | date)]
    money = [(D(str(r[6])).quantize(D("0.01")), D(str(r[7])).quantize(D("0.01"))) for r in entries]
    zero = D("0.00")
    assert money == [
        (zero, D("145.50")),  # the receipt, dated the 29th
        (D("10012.50"), zero),  # 500 EUR
        (D("9500.00"), zero),
        (D("15001.44"), zero),  # 800 USD
        (zero, D("375.04")),  # 20 USD
        (zero, D("250.50")),
        (zero, D("299.42")),  # 80 RON
    ]
    assert [r[5] for r in entries].count("numerar / cash") == 2
    assert entries[1][3] == "Acme" and "500.00 EUR × 20.025" in entries[1][8]

    # The figures behind the summary, computed by Moldova's rules from the saved records.
    country = real_core.country("MD")
    user = db_session.scalar(select(PfaUser))
    profile = bot.service._profile(user, 2026)
    core_records = [to_core_record(r) for r in records() if r.status == "active"]
    book = country.build_fiscal_register(core_records, profile)
    taxes = country.estimate_taxes(book, profile)
    assert book.gross_income == D("34513.94") and book.expenses_total == D("1070.46")
    assert taxes.total == D("5177.09") and book.expenses_deducted == 0

    # --- the user's data and deleting the account
    response = await chat.say("/datele_mele")
    mine = json.loads(bot.telegram.of("sendDocument", ION)[-1]["data"])
    assert (mine["user"]["country"], mine["user"]["regime"]) == ("MD", "antreprenor")
    assert {r["book_currency"] for r in mine["records"]} == {"MDL"}
    await chat.say("/sterge_cont")
    response = await chat.tap("del:yes", "Da, șterge tot")
    assert response.action == "account_deleted"
    assert db_session.scalar(select(PfaUser)) is None
    assert db_session.scalar(select(PfaRecord)) is None
    assert db_session.scalar(select(PfaDocument)) is None

    # --- what it took
    to_export = chat.steps[:steps_to_export]
    report = {
        "what": "PFA bot, Moldova (antreprenor independent), real core, fake Telegram: "
        "from /start to the exported journal",
        "receipt_photo_read_by": "receipt text through the real receipt parser (no camera)",
        "fx": f"BNM saved document, 1 EUR = {EUR} MDL, 1 USD = {USD} MDL, 1 RON = {RON} MDL "
        f"on {TODAY.isoformat()}",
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
                "receipts_cash": "0.00",
                "receipts_bank": str(book.gross_income),
                "payments_cash": "549.92",
                "payments_bank": "520.54",
            },
            "gross_income": str(book.gross_income),
            "expenses_recorded_not_changing_tax": str(book.expenses_total),
            "single_tax_year_to_date": str(taxes.total),
            "left_before_ceiling": str(taxes.figure("ceiling_left").amount),
            "estimated_total_to_pay": str(taxes.total),
            "open_flags": len(taxes.flags),
            "summary_sent_by_the_bot": summary,
            "deadlines_sent_by_the_bot": dates,
        },
        "transcript": chat.steps,
    }
    journal = country.build_journal(core_records, 2026)
    assert (journal.payments_cash, journal.payments_bank) == (D("549.92"), D("520.54"))
    target = Path(os.environ.get("PFA_E2E_TRANSCRIPT_MD") or tmp_path / "e2e_transcript_md.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    assert steps_to_export <= 20
    assert seconds_to_export < 30
