"""Fakes for the public PFA bot: a Telegram that records calls and a scripted core."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.pfa.types import Entry, ReadResult, Treatment
from app.services.pfa.billing import StarsCheckout
from app.services.pfa.bot_service import PfaBotConfig, PfaBotService
from app.services.pfa.core import PfaCore
from app.services.pfa.rate_limit import ChatRateLimiter
from app.services.pfa.storage import DocumentStorage
from app.services.pfa.telegram_client import PfaTelegramError

NOW = datetime(2026, 3, 14, 10, 0, tzinfo=UTC)
TODAY = date(2026, 3, 14)


class FakeTelegram:
    """Records every Bot API call the service makes."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.files: dict[str, bytes] = {}
        self.fail: set[str] = set()

    def _record(self, method: str, **payload: Any) -> None:
        self.calls.append((method, payload))
        if method in self.fail:
            raise PfaTelegramError(method)

    async def send_message(self, chat_id, text, reply_markup=None) -> None:
        self._record("sendMessage", chat_id=chat_id, text=text, reply_markup=reply_markup)

    async def answer_callback_query(self, callback_query_id, text=None) -> None:
        self._record("answerCallbackQuery", id=callback_query_id, text=text)

    async def get_file(self, file_id):
        self._record("getFile", file_id=file_id)
        return {"file_path": f"path/{file_id}", "file_size": len(self.files[file_id])}

    async def download_file(self, file_path, max_bytes) -> bytes:
        self._record("download", file_path=file_path)
        return self.files[file_path.removeprefix("path/")]

    async def send_document(self, chat_id, filename, data, mime="", caption=None) -> None:
        self._record("sendDocument", chat_id=chat_id, filename=filename, data=data, mime=mime)

    async def send_invoice(self, chat_id, **payload: Any) -> None:
        self._record("sendInvoice", chat_id=chat_id, **payload)

    async def create_invoice_link(self, **payload: Any) -> str:
        self._record("createInvoiceLink", **payload)
        return "https://t.me/$fake-invoice"

    async def answer_pre_checkout_query(self, pre_checkout_query_id, ok, error_message=None):
        self._record("answerPreCheckoutQuery", id=pre_checkout_query_id, ok=ok, error=error_message)

    # --- helpers for assertions
    def of(self, method: str, chat_id: int | None = None) -> list[dict[str, Any]]:
        return [
            payload
            for name, payload in self.calls
            if name == method and (chat_id is None or payload.get("chat_id") == chat_id)
        ]

    def texts(self, chat_id: int | None = None) -> list[str]:
        return [payload["text"] for payload in self.of("sendMessage", chat_id)]

    def last_text(self, chat_id: int | None = None) -> str:
        return self.texts(chat_id)[-1]

    def last_buttons(self, chat_id: int | None = None) -> list[dict[str, str]]:
        markup = self.of("sendMessage", chat_id)[-1]["reply_markup"] or {}
        return [button for row in markup.get("inline_keyboard", []) for button in row]


def fake_read_message(text: str, today: date, default_currency: str = "RON") -> ReadResult:
    """Scripted reader: "laptop 4200 factura 1234", "hartie 45; toner 120", "? ceva 10"."""
    if text.startswith("boom"):
        raise ValueError(f"reader failed on: {text}")
    if not any(char.isdigit() for char in text):
        return ReadResult(status="not_an_entry")
    unsure = text.startswith("?")
    entries = []
    for chunk in text.lstrip("? ").split(";"):
        words = chunk.split()
        amount = next(Decimal(w) for w in words if w.replace(".", "", 1).isdigit())
        currency = next((w for w in words if w in ("EUR", "USD", "CHF")), "RON")
        number = words[words.index("factura") + 1] if "factura" in words else None
        entries.append(
            Entry(
                kind="income" if words[0] == "incasat" else "expense",
                amount=amount,
                currency=currency,
                description=words[0],
                doc_type="factura" if number else None,
                doc_number=number,
                raw=chunk.strip(),
            )
        )
    if unsure:
        return ReadResult(
            status="unsure",
            entries=tuple(entries),
            question_ro="Este o cheltuială a PFA-ului?",
            question_en="Is this a business expense?",
        )
    return ReadResult(status="entries", entries=tuple(entries))


def fake_classify(entry: Entry, profile: Any) -> Treatment:
    if entry.description == "telefon":
        return Treatment(
            category="telefonie",
            label_ro="telefonie",
            deductibility="full",
            share=Decimal(1),
            question_ro="Folosești telefonul doar pentru activitate?",
            question_en="Do you use the phone only for the business?",
        )
    return Treatment(
        category="echipamente", label_ro="echipamente", deductibility="full", share=Decimal(1)
    )


async def fake_rate(currency: str, on_date: date) -> Decimal | None:
    return {"EUR": Decimal("5.0000")}.get(currency)


async def fake_read_receipt_image(data: bytes, mime: str, today: date) -> ReadResult:
    if data.startswith(b"blank"):
        return ReadResult(status="not_an_entry")
    return ReadResult(
        status="entries",
        entries=(
            Entry(
                kind="expense",
                amount=Decimal("45.50"),
                description="bon",
                doc_type="bon",
                doc_number="77",
                date=date(2026, 3, 10),
            ),
        ),
    )


def make_core(**overrides: Any) -> PfaCore:
    parts: dict[str, Any] = {
        "read_message": fake_read_message,
        "read_receipt_image": fake_read_receipt_image,
        "rate_to_ron": fake_rate,
        "classify": fake_classify,
        "build_journal": lambda records, year: ("journal", year, list(records)),
        "build_fiscal_register": lambda records, profile: ("register", list(records), profile),
        "estimate_taxes": lambda register, profile: ("taxes", profile),
        "export_xlsx": lambda journal, register, taxes, holder: (
            f"XLSX {holder} {[r.id for r in journal[2]]}".encode()
        ),
        "export_pdf": lambda journal, register, taxes, holder: (
            f"PDF {holder} {[r.id for r in journal[2]]}".encode()
        ),
        "year_summary_text": lambda register, taxes, lang: (
            f"SUMMARY {lang} {register[2].tax_year} ids={[r.id for r in register[1]]}"
        ),
    }
    parts.update(overrides)
    return PfaCore(**parts)


class Bot:
    """Drives the service the way Telegram would, one update per call."""

    def __init__(self, db: Session, storage_dir: Path, **service_kwargs: Any) -> None:
        self.db = db
        self.telegram = FakeTelegram()
        self.now = NOW
        self.storage = DocumentStorage(storage_dir)
        self.checkout = service_kwargs.pop("checkout", StarsCheckout(price_stars=600))
        self.service = PfaBotService(
            db=db,
            client=self.telegram,
            core=service_kwargs.pop("core", make_core()),
            storage=self.storage,
            checkout=self.checkout,
            rate_limiter=service_kwargs.pop("rate_limiter", ChatRateLimiter(per_minute=10_000)),
            config=service_kwargs.pop("config", PfaBotConfig()),
            now=lambda: self.now,
        )
        self.update_id = 0
        self.updates_sent = 0

    def _sender(self, chat_id: int, lang: str) -> dict[str, Any]:
        return {"id": chat_id, "first_name": "Ana", "last_name": "Pop", "language_code": lang}

    def message_update(self, chat_id: int, lang: str = "ro", **fields: Any) -> dict[str, Any]:
        self.update_id += 1
        return {
            "update_id": self.update_id,
            "message": {
                "message_id": self.update_id,
                "chat": {"id": chat_id, "type": "private"},
                "from": self._sender(chat_id, lang),
                **fields,
            },
        }

    async def send(self, update: dict[str, Any]):
        self.updates_sent += 1
        return await self.service.handle_update(update)

    async def text(self, chat_id: int, text: str, lang: str = "ro"):
        return await self.send(self.message_update(chat_id, lang, text=text))

    async def tap(self, chat_id: int, data: str, lang: str = "ro"):
        self.update_id += 1
        return await self.send(
            {
                "update_id": self.update_id,
                "callback_query": {
                    "id": f"cb{self.update_id}",
                    "from": self._sender(chat_id, lang),
                    "message": {"message_id": 1, "chat": {"id": chat_id, "type": "private"}},
                    "data": data,
                },
            }
        )

    async def photo(self, chat_id: int, data: bytes, file_id: str = "photo1"):
        self.telegram.files[file_id] = data
        sizes = [
            {"file_id": f"{file_id}-small", "file_size": 1, "width": 90},
            {"file_id": file_id, "file_size": len(data), "width": 1280},
        ]
        return await self.send(self.message_update(chat_id, photo=sizes))

    async def document(self, chat_id: int, data: bytes, mime: str, file_id: str = "doc1"):
        self.telegram.files[file_id] = data
        meta = {"file_id": file_id, "file_size": len(data), "mime_type": mime}
        return await self.send(self.message_update(chat_id, document=meta))

    async def pay(self, chat_id: int, charge_id: str = "charge-1", **extra: Any):
        payment = {
            "currency": "XTR",
            "total_amount": 600,
            "invoice_payload": "pfa-monthly-v1",
            "telegram_payment_charge_id": charge_id,
            "provider_payment_charge_id": "",
            **extra,
        }
        return await self.send(self.message_update(chat_id, successful_payment=payment))

    async def onboard(self, chat_id: int, lang: str = "ro") -> None:
        await self.text(chat_id, "/start", lang)
        await self.tap(chat_id, "ob:regime:sistem_real", lang)
        await self.tap(chat_id, "ob:vat:0", lang)
        await self.tap(chat_id, "ob:insurance:0", lang)


@pytest.fixture()
def bot(db_session: Session, tmp_path: Path) -> Bot:
    return Bot(db_session, tmp_path / "pfa")
