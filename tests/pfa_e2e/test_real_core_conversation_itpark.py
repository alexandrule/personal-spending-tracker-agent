"""One whole conversation of a Moldova IT Park resident with the REAL bookkeeping core
and a fake Telegram: the owner of a resident company goes from /start to the exports.

Nothing in the core is faked except the network: BNM exchange rates come from a saved
document. The transcript is written as JSON (to ``PFA_E2E_TRANSCRIPT_ITPARK`` when that
environment variable is set, otherwise into pytest's temporary folder), in the same shape
as the other two conversations.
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

from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.pfa import fx
from app.services.pfa.bot_service import to_core_record
from app.services.pfa.core import PfaCore, load_core
from tests.pfa_e2e.test_real_core_conversation import ANA as OWNER
from tests.pfa_e2e.test_real_core_conversation import Conversation
from tests.pfa_platform.conftest import Bot

TODAY = date(2026, 12, 30)  # the day of the saved BNM document
NOW = datetime(2026, 12, 30, 9, 30, tzinfo=UTC)
FIXTURE = Path(__file__).parents[1] / "pfa_md" / "fixtures" / "bnm_2026-12-30.xml"
EUR, USD = Decimal("20.0250"), Decimal("18.7518")
D = Decimal


@pytest.fixture()
def real_core(monkeypatch: pytest.MonkeyPatch) -> PfaCore:
    async def bnm_fetcher(url: str) -> str:
        return FIXTURE.read_text(encoding="utf-8")

    async def no_bnr(url: str) -> None:
        raise AssertionError("a Moldovan user's amounts must never be converted through BNR")

    monkeypatch.setattr(fx, "_bnm_default", fx.BnmRates(bnm_fetcher, today=lambda: TODAY))
    monkeypatch.setattr(fx, "_default", fx.BnrRates(no_bnr, today=lambda: TODAY))
    monkeypatch.delenv("PFA_VISION_API_KEY", raising=False)
    return load_core()


async def test_it_park_owner_from_start_to_exports_with_the_real_core(
    db_session: Session, tmp_path: Path, real_core: PfaCore
) -> None:
    bot = Bot(db_session, tmp_path / "pfa", core=real_core)
    bot.now = NOW
    chat = Conversation(bot)

    def records() -> list[PfaRecord]:
        return list(db_session.scalars(select(PfaRecord).order_by(PfaRecord.seq)))

    # --- sign-up: country, the regime, how many employees this month
    await chat.say("/start")
    await chat.tap("ob:country:MD", "Moldova")
    assert "ob:regime:rezident_it_park" in chat.last_callbacks()
    response = await chat.tap("ob:regime:rezident_it_park", "Rezident Moldova IT Park")
    assert response.action == "onboarding"
    assert "3/3 · Câți angajați au lucrat cel puțin o zi luna aceasta" in chat.last_reply()
    response = await chat.tap("ob:employees:2", "2")
    assert response.action == "onboarding_done"
    done = chat.last_reply()
    assert done.startswith("Gata! Trimite prima factură emisă") and done.count("IU17") == 1
    assert "își ține în continuare contabilitatea și depune singură IU17" in done
    await chat.say("/nume Codru Soft SRL")

    # --- an invoice issued in euro: revenue of the invoice's month, no question
    response = await chat.say("am facturat 5000 EUR către Acme")
    assert response.action == "saved"
    reply = chat.last_reply()
    assert reply.startswith("Trecut în registru: venit din vânzări 100.125,00 lei")
    assert "5.000,00 EUR × 20,0250" in reply and "SNC „Diferențe de curs" in reply
    assert "⚠ de verificat" in reply and "presupus" not in reply
    assert "UNCONFIRMED" not in reply and "[C" not in reply

    # --- an invoice in lei dated last month
    await chat.say("factura 12 către Globex 30000 lei pe 15 noiembrie")
    assert "venit din vânzări 30.000,00 lei · factură 12 · 15.11.2026" in chat.last_reply()

    # --- the client pays the first invoice: one tap, and it is not counted again
    response = await chat.say("am primit 5000 EUR de la Acme prin Payoneer")
    assert response.action == "question"
    assert chat.last_reply().startswith("Ce este această sumă?")
    receipt = records()[-1]
    response = await chat.tap(
        f"rc:{receipt.seq}:c1", "Încasarea unei facturi deja trecute (nu schimbă impozitul)"
    )
    assert response.action == "saved" and "nu se mai adună" in chat.last_reply()

    # --- a payment that names an invoice already recorded: filed with no question
    response = await chat.say("am încasat factura 12 de la Globex 30000 lei")
    assert response.action == "saved"
    assert "Factura 12 este deja trecută ca venit" in chat.last_reply()

    # --- an English message: an invoice in dollars
    await chat.say("invoice #14 to Initech 2500 USD")
    assert "venit din vânzări 46.879,50 lei · factură 14" in chat.last_reply()  # 2500 × 18.7518

    # --- salaries and an expense: notes that do not change the single tax
    await chat.say("am plătit salariile 40000 lei")
    assert "salarii plătite: notă, nu schimbă impozitul unic" in chat.last_reply()
    await chat.say("hosting AWS 120 USD factura 77")
    reply = chat.last_reply()
    assert reply.startswith("Trecut în registru: 2.250,22 lei")  # 120 × 18.7518 = 2250.216
    assert "plată notată, nu schimbă impozitul unic" in reply

    # --- a dividend: kept apart, with the 2026 withholding, never in the single tax
    await chat.say("am scos dividende 50000 lei")
    reply = chat.last_reply()
    assert "dividende (în afara impozitului unic)" in reply
    assert "Impozit reținut la dividende: 6% = 3.000,00 lei" in reply and "CF art. 90^1" in reply

    # --- revenue that is not from IT activities: one optional word
    await chat.say("factura 20 către Beta SRL 10000 lei altă activitate")
    assert "venit din vânzări (altă activitate) 10.000,00 lei" in chat.last_reply()

    # --- November had one employee only
    response = await chat.say("/angajati 2026-11 1")
    assert response.action == "employees_set"

    # --- the books: summary, dates, exports
    await chat.say("/registru")
    summary = chat.last_reply()
    assert "Moldova 2026 · Rezident Moldova IT Park" in summary
    assert "Venit din vânzări (facturat), de la începutul anului: 187.004,50 lei" in summary
    assert (
        "noiembrie: venit 30.000,00 · 7% = 2.100,00 · minim 1 ang. = 5.220,00 → 5.220,00 lei "
        "(se aplică minimul), până la 25.12.2026"
    ) in summary
    assert (
        "decembrie: venit 157.004,50 · 7% = 10.990,32 · minim 2 ang. = 10.440,00 → 10.990,32 lei "
        "(se aplică cota), până la 25.01.2027"
    ) in summary
    assert (
        "Impozit unic, total pe lunile arătate (parțial: fără lunile dinaintea primei "
        "înregistrări): 16.210,32 lei"
    ) in summary
    assert "30.12.2026: 50.000,00 lei → impozit reținut 6% = 3.000,00 lei" in summary
    assert "2 încasări de facturi deja trecute, 130.125,00 lei: nu se adună la venit." in summary
    assert "depune singură IU17 la Serviciul Fiscal de Stat (SFS)" in summary
    assert "suma trecută este luată ca brută" in summary
    assert "salarii 40.000,00 lei, alte plăți 2.250,22 lei" in summary
    assert "depune singură IU17" in summary and "⚠ de verificat" in summary
    for tag in ("[C1]", "[C2]", "UNCONFIRMED", "presupus"):
        assert tag not in summary
    for other in ("CASS", "D212", "RON", "CET18", "AOAM", "Declarația unică"):
        assert other not in summary
    response = await chat.say("/scadente")
    assert response.action == "deadlines"
    dates = chat.last_reply()
    assert "25 ianuarie 2027" in dates and "luna 12.2026" in dates and "— 10.990,32 lei" in dates
    assert "dividendele plătite în 12.2026 (IPC21)" in dates and "— 3.000,00 lei" in dates
    response = await chat.say("/export")
    assert response.action == "export"
    steps_to_export = len(chat.steps)
    seconds_to_export = chat.seconds
    xlsx, pdf, csv_file = (d["data"] for d in bot.telegram.of("sendDocument", OWNER))
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000
    csv_text = csv_file.decode("utf-8-sig")
    assert "Impozit unic pe luni / Single tax by month" in csv_text
    assert "12.2026;157004,50;10000,00;10990,32;2;10440,00;10990,32" in csv_text

    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(xlsx))
    assert workbook.sheetnames == ["Jurnal", "Estimare", "Reguli"]
    rows = [row for row in workbook["Jurnal"].iter_rows(values_only=True)]
    header = " ".join(str(c) for row in rows[:6] for c in row if c is not None)
    assert "Codru Soft SRL" in header and "Rezident Moldova IT Park" in header
    assert "depune singur IU17" in header
    entries = [row for row in rows if isinstance(row[1], datetime | date)]
    money = [(D(str(r[6])).quantize(D("0.01")), D(str(r[7])).quantize(D("0.01"))) for r in entries]
    zero = D("0.00")
    assert money == [
        (D("30000.00"), zero),  # invoice 12, dated 15 November
        (D("100125.00"), zero),  # 5000 EUR invoiced
        (zero, zero),  # the same 5000 EUR received: shown, not added
        (zero, zero),  # invoice 12 paid: shown, not added
        (D("46879.50"), zero),  # 2500 USD invoiced
        (zero, D("40000.00")),  # salaries
        (zero, D("2250.22")),  # hosting
        (zero, D("50000.00")),  # dividend
        (D("10000.00"), zero),  # other activity
    ]
    assert "nu se adună" in entries[2][4] and "[dividende / dividends]" in entries[7][4]
    assert entries[1][4] == "[venit din vânzări (facturat) / sales revenue (invoiced)] Factură Acme"
    headings = next(row for row in rows if row[0] == "Nr. / No.")
    assert headings[6] == "Venit din vânzări, facturat (lei) / Sales revenue, invoiced (MDL)"
    estimate = " ".join(
        str(c) for row in workbook["Estimare"].iter_rows(values_only=True) for c in row if c
    )
    assert "Impozit unic pe luni / Single tax by month" in estimate
    assert "Dividende: în afara impozitului unic" in estimate

    # The figures behind the summary, computed by Moldova's rules from the saved records.
    country = real_core.country("MD")
    user = db_session.scalar(select(PfaUser))
    profile = bot.service._profile(user, 2026)
    core_records = [to_core_record(r) for r in records() if r.status == "active"]
    book = country.build_fiscal_register(core_records, profile)
    taxes = country.estimate_taxes(book, profile)
    assert book.gross_income == D("187004.50") and taxes.total == D("16210.32")
    assert [(m.month, m.tax, m.applies) for m in taxes.itp_months] == [
        (11, D("5220.00"), "minimum"),
        (12, D("10990.32"), "percent"),
    ]
    assert taxes.figure("dividend_withholding").amount == D("3000.00")
    assert not taxes.figure("dividend_withholding").in_total

    # --- the user's data and deleting the account
    await chat.say("/datele_mele")
    mine = json.loads(bot.telegram.of("sendDocument", OWNER)[-1]["data"])
    assert (mine["user"]["country"], mine["user"]["regime"]) == ("MD", "rezident_it_park")
    assert mine["user"]["employees"] == {"2026-12": 2, "=2026-11": 1}
    await chat.say("/sterge_cont")
    response = await chat.tap("del:yes", "Da, șterge tot")
    assert response.action == "account_deleted"
    assert db_session.scalar(select(PfaUser)) is None
    assert db_session.scalar(select(PfaRecord)) is None

    # --- what it took
    to_export = chat.steps[:steps_to_export]
    journal = country.build_journal(core_records, 2026)
    report = {
        "what": "PFA bot, Moldova (rezident Moldova IT Park), real core, fake Telegram: "
        "from /start to the exported journal and month-by-month single tax",
        "receipt_photo_read_by": "no photo in this conversation",
        "fx": f"BNM saved document, 1 EUR = {EUR} MDL, 1 USD = {USD} MDL on {TODAY.isoformat()}",
        "from_start_to_export": {
            "user_messages": sum(s["user"]["kind"] == "message" for s in to_export),
            "user_taps": sum(s["user"]["kind"] == "tap" for s in to_export),
            "user_photos": 0,
            "user_actions_total": steps_to_export,
            "entries_filed": 9,
            "bot_processing_seconds": round(seconds_to_export, 3),
            "slowest_step_ms": max(s["ms"] for s in to_export),
        },
        "whole_conversation": {
            "user_actions_total": len(chat.steps),
            "bot_processing_seconds": round(chat.seconds, 3),
        },
        "final_register": {
            "journal_totals": {
                "receipts_cash": str(journal.receipts_cash),
                "receipts_bank": str(journal.receipts_bank),
                "payments_cash": str(journal.payments_cash),
                "payments_bank": str(journal.payments_bank),
            },
            "sales_revenue": str(book.gross_income),
            "receipts_of_recorded_invoices_not_added": str(book.itp.receipts),
            "notes_not_changing_tax": str(book.expenses_total),
            "months": [
                {
                    "month": f"{m.month:02d}.2026",
                    "revenue": str(m.revenue),
                    "seven_percent": str(m.percent_tax),
                    "employees": m.employees,
                    "minimum": str(m.minimum),
                    "tax_due": str(m.tax),
                    "applies": m.applies,
                    "due": m.due.isoformat(),
                }
                for m in taxes.itp_months
            ],
            "single_tax_year_to_date": str(taxes.total),
            "dividends": "50000.00",
            "dividend_withholding_outside_the_single_tax": "3000.00",
            "estimated_total_to_pay": str(taxes.total),
            "open_flags": len(taxes.flags),
            "summary_sent_by_the_bot": summary,
            "deadlines_sent_by_the_bot": dates,
        },
        "transcript": chat.steps,
    }
    assert journal.total_income == D("187004.50")
    target = Path(
        os.environ.get("PFA_E2E_TRANSCRIPT_ITPARK") or tmp_path / "e2e_transcript_itpark.json"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    assert steps_to_export <= 20
    assert seconds_to_export < 30
