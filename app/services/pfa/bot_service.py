"""The conversation of the public PFA bot: one Telegram update in, replies out.

Order of work for every update: claim the update id, do all database work in one
transaction, commit, and only then send the replies. A failure before the commit
rolls everything back and releases the claim so Telegram's retry is processed; after
the commit the update is never processed again, even when a reply could not be sent.

Log lines here carry update ids and exception types only: never message text,
amounts or file contents.
"""

from __future__ import annotations

import json
import logging
import traceback
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.repositories.pfa_document_repository import PfaDocumentRepository
from app.repositories.pfa_payment_repository import PfaPaymentRepository
from app.repositories.pfa_record_repository import PfaRecordRepository
from app.repositories.pfa_update_repository import PfaUpdateRepository
from app.repositories.pfa_user_repository import PfaUserRepository
from app.schemas.pfa_telegram import PfaWebhookResponse
from app.services.pfa import onboarding
from app.services.pfa.billing import (
    INVOICE_PAYLOAD,
    STARS_CURRENCY,
    StarsCheckout,
    access_state,
    aware,
    extended_paid_until,
    is_our_invoice,
)
from app.services.pfa.core import PfaCore
from app.services.pfa.rate_limit import ChatRateLimiter
from app.services.pfa.storage import DocumentStorage, sha256_hex
from app.services.pfa.telegram_client import PfaTelegramError
from app.services.pfa.texts import (
    deductibility_text,
    doc_text,
    fmt_date,
    fmt_money,
    fmt_number,
    lang_from_code,
    parse_amount,
    t,
)

if TYPE_CHECKING:
    from app.pfa.types import Entry, Profile, ReadResult, Record, Treatment

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")
DOC_TYPES = ("factura", "bon", "chitanta", "extras", "contract", "other")
# Stages a pending record waits on, always asked in this order.
STAGE_AMOUNT = "amount"  # no exchange rate: the user types the amount in lei
STAGE_CONFIRM = "confirm"  # the reader was unsure
STAGE_USE = "use"  # the classifier asks about business use
STAGE_SHARE = "share"  # mixed use: which part is for the business
SHARE_CHOICES = {"p25": Decimal("0.25"), "p50": Decimal("0.50"), "p75": Decimal("0.75")}

try:
    BUCHAREST: Any = ZoneInfo("Europe/Bucharest")
except ZoneInfoNotFoundError:  # pragma: no cover - depends on the host's tzdata
    BUCHAREST = UTC


class PfaUpdateFailed(RuntimeError):
    """Handling failed before anything was saved; the claim was released for a retry."""


class TelegramClient(Protocol):
    async def send_message(
        self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None
    ) -> None: ...

    async def answer_callback_query(
        self, callback_query_id: str, text: str | None = None
    ) -> None: ...

    async def get_file(self, file_id: str) -> dict[str, Any]: ...

    async def download_file(self, file_path: str, max_bytes: int) -> bytes: ...

    async def send_document(
        self,
        chat_id: int,
        filename: str,
        data: bytes,
        mime: str = ...,
        caption: str | None = None,
    ) -> None: ...

    async def send_invoice(
        self,
        chat_id: int,
        title: str,
        description: str,
        payload: str,
        prices: list[dict[str, Any]],
        currency: str = ...,
        subscription_period: int | None = None,
    ) -> None: ...

    async def create_invoice_link(
        self,
        title: str,
        description: str,
        payload: str,
        prices: list[dict[str, Any]],
        currency: str = ...,
        subscription_period: int | None = None,
    ) -> str: ...

    async def answer_pre_checkout_query(
        self, pre_checkout_query_id: str, ok: bool, error_message: str | None = None
    ) -> None: ...


@dataclass(frozen=True)
class PfaBotConfig:
    trial_days: int = 14
    max_file_bytes: int = 10 * 1024 * 1024


def utc_now() -> datetime:
    return datetime.now(UTC)


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _display_name(sender: dict[str, Any]) -> str | None:
    parts = [sender.get("first_name"), sender.get("last_name")]
    name = " ".join(part for part in parts if isinstance(part, str) and part).strip()
    return name[:255] or None


def _core_types() -> Any:
    # Imported on first use so the rest of the app starts without the bookkeeping core.
    from app.pfa import types

    return types


def to_core_record(record: PfaRecord) -> Record:
    return _core_types().Record(
        id=str(record.seq),
        kind=record.kind,  # type: ignore[arg-type]
        date=record.date,
        amount_ron=record.amount_ron,
        payment=record.payment,  # type: ignore[arg-type]
        doc_type=record.doc_type,
        doc_number=record.doc_number,
        description=record.description,
        counterparty=record.counterparty,
        vat_amount_ron=record.vat_amount_ron,
        category=record.category,
        deductibility=record.deductibility,  # type: ignore[arg-type]
        share=record.share,
        cap_key=record.cap_key,
        original_amount=record.original_amount,
        original_currency=record.original_currency,
        fx_rate=record.fx_rate,
    )


class PfaBotService:
    def __init__(
        self,
        db: Session,
        client: TelegramClient,
        core: PfaCore,
        storage: DocumentStorage,
        checkout: StarsCheckout,
        rate_limiter: ChatRateLimiter,
        config: PfaBotConfig | None = None,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self.db = db
        self.client = client
        self.core = core
        self.storage = storage
        self.checkout = checkout
        self.rate_limiter = rate_limiter
        self.config = config or PfaBotConfig()
        self.now = now
        self.users = PfaUserRepository(db)
        self.records = PfaRecordRepository(db)
        self.documents = PfaDocumentRepository(db)
        self.payments = PfaPaymentRepository(db)
        self.updates = PfaUpdateRepository(db)
        self._outbox: list[Callable[[], Awaitable[None]]] = []
        self._files_written: list[str] = []
        self._after_commit: list[Callable[[], None]] = []

    # ------------------------------------------------------------------ entry point

    async def handle_update(self, update: dict) -> PfaWebhookResponse:
        update_id = update.get("update_id")
        if not isinstance(update_id, int):
            return PfaWebhookResponse(ignored=True)
        kind, body, chat_id, sender = self._parse(update)
        if kind is None or chat_id is None:
            return PfaWebhookResponse(ignored=True)

        # Payments are never dropped by the flood guard.
        if kind not in ("pre_checkout", "payment"):
            verdict = self.rate_limiter.check(chat_id)
            if verdict != "ok":
                if verdict == "notify":
                    lang = lang_from_code(sender.get("language_code"))
                    await self._send_safely(
                        lambda: self.client.send_message(chat_id, t(lang, "rate_limited"))
                    )
                return PfaWebhookResponse(ignored=True, action="rate_limited")

        if not self.updates.claim(update_id):
            return PfaWebhookResponse(ignored=True, action="duplicate")

        self._outbox, self._files_written, self._after_commit = [], [], []
        try:
            action = await self._dispatch(kind, body, chat_id, sender)
            self.db.commit()
        except Exception as exc:  # noqa: BLE001 - anything unsaved must be retried
            # Only the exception type and code locations: the message of an exception
            # raised while reading an entry could contain what the user wrote.
            logger.error(
                "PFA update %s failed (%s); releasing claim\n%s",
                update_id,
                type(exc).__name__,
                "".join(traceback.format_tb(exc.__traceback__)),
            )
            self.db.rollback()
            for stored_path in self._files_written:
                self.storage.delete(stored_path)
            self.updates.release(update_id)
            raise PfaUpdateFailed(f"update {update_id} failed") from None

        for cleanup in self._after_commit:
            try:
                cleanup()
            except OSError:
                logger.warning("PFA update %s: file cleanup failed", update_id)
        for send in self._outbox:
            await self._send_safely(send, update_id)
        return PfaWebhookResponse(action=action)

    async def _send_safely(
        self, send: Callable[[], Awaitable[None]], update_id: int | None = None
    ) -> None:
        try:
            await send()
        except PfaTelegramError as exc:
            # Already handled and saved: a retry would duplicate it, so only log.
            logger.warning("PFA update %s: Telegram %s failed", update_id, exc.method)
        except Exception as exc:  # noqa: BLE001 - a reply must never undo saved work
            logger.warning("PFA update %s: reply failed (%s)", update_id, type(exc).__name__)

    @staticmethod
    def _parse(update: dict) -> tuple[str | None, dict, int | None, dict]:
        message = update.get("message")
        if isinstance(message, dict):
            chat = message.get("chat")
            if not isinstance(chat, dict) or not isinstance(chat.get("id"), int):
                return None, {}, None, {}
            if chat.get("type", "private") != "private":
                return None, {}, None, {}  # books are personal: no groups or channels
            sender = message.get("from") if isinstance(message.get("from"), dict) else {}
            if isinstance(message.get("successful_payment"), dict):
                kind = "payment"
            elif isinstance(message.get("text"), str) and message["text"].strip():
                kind = "text"
            elif message.get("photo") or isinstance(message.get("document"), dict):
                kind = "file"
            else:
                kind = "other"
            return kind, message, chat["id"], sender
        callback = update.get("callback_query")
        if isinstance(callback, dict):
            sender = callback.get("from") if isinstance(callback.get("from"), dict) else {}
            chat = (callback.get("message") or {}).get("chat") or {}
            if chat.get("type", "private") != "private":
                return None, {}, None, {}
            chat_id = chat.get("id", sender.get("id"))
            return "callback", callback, chat_id if isinstance(chat_id, int) else None, sender
        pre_checkout = update.get("pre_checkout_query")
        if isinstance(pre_checkout, dict):
            sender = pre_checkout.get("from") if isinstance(pre_checkout.get("from"), dict) else {}
            chat_id = sender.get("id")
            return "pre_checkout", pre_checkout, chat_id if isinstance(chat_id, int) else None, sender
        return None, {}, None, {}

    async def _dispatch(self, kind: str, body: dict, chat_id: int, sender: dict) -> str:
        if kind == "pre_checkout":
            return self._on_pre_checkout(body, sender)
        user = self.users.get_by_chat_id(chat_id)
        if kind == "payment":
            return self._on_payment(user or self._create_user(chat_id, sender), body)
        if kind == "callback":
            return await self._on_callback(user, chat_id, body, sender)
        if user is None:
            # Whatever a new person sends first, they get the welcome and question 1.
            user = self._create_user(chat_id, sender)
            return self._start(user, welcome=True)
        if kind == "text":
            text = body["text"].strip()
            if text.startswith("/"):
                return await self._on_command(user, text)
            return await self._on_entry_text(user, text)
        if kind == "file":
            return await self._on_file(user, body)
        self._say(user, t(user.language, "unsupported"))
        return "unsupported"

    # ------------------------------------------------------------------ helpers

    def _say(self, user: PfaUser, text: str, markup: dict[str, Any] | None = None) -> None:
        self._say_chat(user.telegram_chat_id, text, markup)

    def _say_chat(self, chat_id: int, text: str, markup: dict[str, Any] | None = None) -> None:
        self._outbox.append(lambda: self.client.send_message(chat_id, text, markup))

    def _today(self) -> date:
        return self.now().astimezone(BUCHAREST).date()

    def _profile(self, user: PfaUser, year: int) -> Profile:
        return _core_types().Profile(
            tax_year=year,
            vat_payer=user.vat_payer,
            has_other_insurance=user.has_other_insurance,
        )

    def _create_user(self, chat_id: int, sender: dict) -> PfaUser:
        now = self.now()
        return self.users.create(
            chat_id=chat_id,
            language=lang_from_code(sender.get("language_code")),
            display_name=_display_name(sender),
            trial_started_at=now,
            trial_ends_at=now + timedelta(days=self.config.trial_days),
        )

    def _start(self, user: PfaUser, welcome: bool = False) -> str:
        pending_question = onboarding.question(user)
        if pending_question is None:
            self._say(user, t(user.language, "welcome_back"))
            return "start"
        text, markup = pending_question
        prefix = t(user.language, "welcome" if welcome else "onboarding_first")
        self._say(user, f"{prefix}\n\n{text}", markup)
        return "onboarding"

    # ------------------------------------------------------------------ commands

    async def _on_command(self, user: PfaUser, text: str) -> str:
        command, _, argument = text.partition(" ")
        command = command.split("@", 1)[0].lower()
        argument = argument.strip()
        lang = user.language
        if command == "/start":
            return self._start(user, welcome=user.onboarding_state == onboarding.STATE_REGIME)
        if command in ("/ajutor", "/help"):
            self._say(user, t(lang, "help"))
            return "help"
        if command == "/limba":
            wanted = argument.lower()[:2]
            user.language = wanted if wanted in ("ro", "en") else ("en" if lang == "ro" else "ro")
            self._say(user, t(user.language, "language_set"))
            return "language"
        if command == "/abonament":
            return await self._plan(user)
        if command == "/datele_mele":
            return self._my_data(user)
        if command == "/sterge_cont":
            markup = {
                "inline_keyboard": [
                    [{"text": t(lang, "btn_delete_yes"), "callback_data": "del:yes"}],
                    [{"text": t(lang, "btn_delete_no"), "callback_data": "del:no"}],
                ]
            }
            self._say(user, t(lang, "delete_confirm"), markup)
            return "delete_confirm"
        if command == "/registru":
            return self._summary(user, argument)
        if command == "/export":
            return self._export(user, argument)
        if command in ("/anuleaza", "/undo"):
            record = self.records.last_live(user.id)
            if record is None:
                self._say(user, t(lang, "nothing_to_undo"))
                return "nothing_to_undo"
            return self._remove(user, record)
        if command == "/sterge":
            if not argument.isdigit():
                self._say(user, t(lang, "delete_usage"))
                return "delete_usage"
            record = self.records.get_by_seq(user.id, int(argument))
            if record is None or record.status == "deleted":
                self._say(user, t(lang, "record_missing", n=argument))
                return "record_missing"
            return self._remove(user, record)
        self._say(user, t(lang, "unknown_command"))
        return "unknown_command"

    def _year(self, user: PfaUser, argument: str, command: str) -> int | None:
        if not argument:
            return self._today().year
        if argument.isdigit() and len(argument) == 4:
            return int(argument)
        self._say(user, t(user.language, "year_usage", command=command))
        return None

    def _books(self, user: PfaUser, year: int) -> tuple[list[Record], Any, Any, Profile]:
        records = [to_core_record(r) for r in self.records.list_active(user.id, year)]
        profile = self._profile(user, year)
        register = self.core.build_fiscal_register(records, profile)
        taxes = self.core.estimate_taxes(register, profile)
        return records, register, taxes, profile

    def _summary(self, user: PfaUser, argument: str) -> str:
        year = self._year(user, argument, "/registru")
        if year is None:
            return "year_usage"
        _, register, taxes, _ = self._books(user, year)
        self._say(user, self.core.year_summary_text(register, taxes, user.language))
        return "summary"

    def _export(self, user: PfaUser, argument: str) -> str:
        year = self._year(user, argument, "/export")
        if year is None:
            return "year_usage"
        records, register, taxes, _ = self._books(user, year)
        if not records:
            self._say(user, t(user.language, "no_records", year=year))
            return "no_records"
        journal = self.core.build_journal(records, year)
        holder = user.holder_name or user.display_name or ""
        xlsx = self.core.export_xlsx(journal, register, taxes, holder)
        pdf = self.core.export_pdf(journal, register, taxes, holder)
        chat_id = user.telegram_chat_id
        caption = t(user.language, "export_caption", year=year)
        xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        self._outbox.append(
            lambda: self.client.send_document(
                chat_id, f"registre-{year}.xlsx", xlsx, xlsx_mime, caption
            )
        )
        self._outbox.append(
            lambda: self.client.send_document(
                chat_id, f"registre-{year}.pdf", pdf, "application/pdf", caption
            )
        )
        return "export"

    def _remove(self, user: PfaUser, record: PfaRecord) -> str:
        brief = self._brief(user.language, record)
        self._drop_record(user, record)
        self._say(user, t(user.language, "removed", n=record.seq, brief=brief))
        return "removed"

    def _drop_record(self, user: PfaUser, record: PfaRecord) -> None:
        """Mark one of the user's records deleted; forget its file when nothing else uses it."""
        record.status = "deleted"
        record.pending = None
        document_id = record.document_id
        record.document_id = None
        self.db.flush()
        if document_id is None or self.records.count_for_document(user.id, document_id):
            return
        document = next(
            (d for d in self.documents.list_all(user.id) if d.id == document_id), None
        )
        if document is not None:
            stored_path = document.stored_path
            self.documents.remove(user.id, document)
            self._after_commit.append(lambda: self.storage.delete(stored_path))

    def _my_data(self, user: PfaUser) -> str:
        def plain(value: Any) -> Any:
            if isinstance(value, datetime):
                return aware(value).isoformat()
            if isinstance(value, (date, Decimal, UUID)):
                return str(value)
            return value

        def row(obj: Any, skip: tuple[str, ...] = ()) -> dict[str, Any]:
            return {
                column.name: plain(getattr(obj, column.name))
                for column in obj.__table__.columns
                if column.name not in skip
            }

        payload = {
            "exported_at": self.now().isoformat(),
            "user": row(user),
            "records": [row(r, ("user_id",)) for r in self.records.list_all(user.id)],
            "documents": [row(d, ("user_id",)) for d in self.documents.list_all(user.id)],
            "payments": [row(p, ("user_id",)) for p in self.payments.list_all(user.id)],
        }
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        chat_id, caption = user.telegram_chat_id, t(user.language, "data_caption")
        self._outbox.append(
            lambda: self.client.send_document(
                chat_id, "datele-mele.json", data, "application/json", caption
            )
        )
        return "my_data"

    # ------------------------------------------------------------------ billing

    async def _plan(self, user: PfaUser) -> str:
        lang, now = user.language, self.now()
        state = access_state(user, now)
        if state == "paid":
            status = t(lang, "plan_paid", date=fmt_date(aware(user.paid_until).date(), lang))
        elif state == "trial":
            ends = aware(user.trial_ends_at)
            days = max(1, -(-(ends - now).total_seconds() // 86400))
            status = t(lang, "plan_trial", days=int(days), date=fmt_date(ends.date(), lang))
        else:
            status = t(lang, "plan_expired")
        price = t(lang, "plan_price", stars=self.checkout.price_stars)
        await self._say_with_pay_buttons(user, f"{status}\n{price}")
        return f"plan_{state}"

    async def _pay_prompt(self, user: PfaUser) -> str:
        text = t(user.language, "pay_prompt", stars=self.checkout.price_stars)
        await self._say_with_pay_buttons(user, text)
        return "payment_required"

    async def _say_with_pay_buttons(self, user: PfaUser, text: str) -> None:
        lang, chat_id = user.language, user.telegram_chat_id
        link = await self.checkout.subscription_link(self.client, lang)
        self._say(user, text, self.checkout.keyboard(lang, link))
        if link is None:
            # No subscription link right now: a plain 30-day invoice still lets them pay.
            self._outbox.append(
                lambda: self.client.send_invoice(
                    chat_id,
                    title=t(lang, "invoice_title"),
                    description=t(lang, "invoice_description"),
                    payload=INVOICE_PAYLOAD,
                    prices=self.checkout.prices(lang),
                    currency=STARS_CURRENCY,
                )
            )

    def _has_access(self, user: PfaUser) -> bool:
        return access_state(user, self.now()) != "expired"

    def _on_pre_checkout(self, query: dict, sender: dict) -> str:
        query_id = str(query.get("id", ""))
        ours = (
            is_our_invoice(query.get("invoice_payload"), query.get("currency"))
            and query.get("total_amount") == self.checkout.price_stars
        )
        error = None if ours else t(lang_from_code(sender.get("language_code")), "precheckout_error")
        self._outbox.append(
            lambda: self.client.answer_pre_checkout_query(query_id, ours, error)
        )
        return "pre_checkout_ok" if ours else "pre_checkout_rejected"

    def _on_payment(self, user: PfaUser, message: dict) -> str:
        payment = message["successful_payment"]
        charge_id = payment.get("telegram_payment_charge_id")
        if not is_our_invoice(payment.get("invoice_payload"), payment.get("currency")):
            logger.warning("PFA: ignored a payment with a payload that is not ours")
            return "payment_ignored"
        if not isinstance(charge_id, str) or not charge_id:
            return "payment_ignored"
        if self.payments.charge_exists(charge_id):
            return "payment_duplicate"
        now = self.now()
        user.paid_until = extended_paid_until(
            user.paid_until, now, payment.get("subscription_expiration_date")
        )
        self.payments.add(
            user.id,
            telegram_payment_charge_id=charge_id,
            stars_amount=int(payment.get("total_amount") or 0),
            paid_at=now,
            period_end=user.paid_until,
        )
        lang = user.language
        self._say(user, t(lang, "payment_thanks", date=fmt_date(user.paid_until.date(), lang)))
        return "payment_recorded"

    # ------------------------------------------------------------------ callbacks

    async def _on_callback(
        self, user: PfaUser | None, chat_id: int, callback: dict, sender: dict
    ) -> str:
        callback_id = str(callback.get("id", ""))
        data = callback.get("data") if isinstance(callback.get("data"), str) else ""
        notice: list[str] = []
        # Stop the button's spinner first; the notice (if any) is filled in below.
        self._outbox.append(
            lambda: self.client.answer_callback_query(callback_id, notice[0] if notice else None)
        )
        if user is None:
            self._say_chat(chat_id, t(lang_from_code(sender.get("language_code")), "start_first"))
            return "no_user"
        lang = user.language
        parts = data.split(":")
        if parts[0] == "ob" and len(parts) == 3:
            if not onboarding.apply_answer(user, parts[1], parts[2]):
                notice.append(t(lang, "question_stale"))
                return "stale"
            next_question = onboarding.question(user)
            if next_question is not None:
                self._say(user, *next_question)
                return "onboarding"
            self._say(user, onboarding.done_text(user, self.config.trial_days))
            return "onboarding_done"
        if parts[0] == "del" and len(parts) == 2:
            if parts[1] != "yes":
                self._say(user, t(lang, "delete_cancelled"))
                return "delete_cancelled"
            return self._delete_account(user)
        if parts[0] == "rc" and len(parts) == 3 and parts[1].isdigit():
            record = self.records.get_by_seq(user.id, int(parts[1]))
            stages = list((record.pending or {}).get("stages", [])) if record else []
            if record is None or record.status != "pending" or not stages:
                notice.append(t(lang, "question_stale"))
                return "stale"
            return await self._answer(user, record, stages[0], parts[2], notice)
        notice.append(t(lang, "question_stale"))
        return "stale"

    def _delete_account(self, user: PfaUser) -> str:
        lang, chat_id, user_id = user.language, user.telegram_chat_id, user.id
        self.users.delete_account(user_id)
        self._after_commit.append(lambda: self.storage.delete_user(user_id))
        self._say_chat(chat_id, t(lang, "delete_done"))
        return "account_deleted"

    async def _answer(
        self, user: PfaUser, record: PfaRecord, stage: str, answer: str, notice: list[str]
    ) -> str:
        lang = user.language
        if answer == "no":
            seq = record.seq
            self._drop_record(user, record)
            self._say(user, t(lang, "dropped", n=seq))
            return "dropped"
        if not self._has_access(user):
            return await self._pay_prompt(user)
        if stage == STAGE_CONFIRM and answer == "ok":
            return self._advance(user, record)
        if stage == STAGE_USE and answer == "full":
            return self._advance(user, record)  # the classifier's treatment stands
        if stage == STAGE_USE and answer == "personal":
            record.deductibility, record.share, record.cap_key = "none", Decimal(0), None
            return self._advance(user, record)
        if stage == STAGE_USE and answer == "mixed":
            state = dict(record.pending or {})
            state["stages"] = [STAGE_SHARE, *state.get("stages", [])[1:]]
            record.pending = state
            self._ask(user, record)
            return "question"
        if stage == STAGE_SHARE and answer in SHARE_CHOICES:
            # Only the part used for the business can be deducted; the user states the part.
            record.share = (record.share * SHARE_CHOICES[answer]).quantize(Decimal("0.0001"))
            if record.deductibility == "full":
                record.deductibility = "limited"
            return self._advance(user, record)
        notice.append(t(lang, "question_stale"))
        return "stale"

    # ------------------------------------------------------------------ entries

    async def _on_entry_text(self, user: PfaUser, text: str) -> str:
        if user.onboarding_state != onboarding.STATE_DONE:
            return self._start(user)
        if not self._has_access(user):
            return await self._pay_prompt(user)
        amount = parse_amount(text)
        if amount is not None:
            for record in self.records.list_pending(user.id):
                if (record.pending or {}).get("stages", [None])[0] == STAGE_AMOUNT:
                    return self._amount_given(user, record, amount)
        result = self.core.read_message(text, self._today())
        if result.status == "not_an_entry" or not result.entries:
            self._say(user, t(user.language, "not_understood"))
            return "not_an_entry"
        return await self._file(user, result, raw_text=text, source="text", document_id=None)

    async def _on_file(self, user: PfaUser, message: dict) -> str:
        lang = user.language
        if user.onboarding_state != onboarding.STATE_DONE:
            return self._start(user)
        if not self._has_access(user):
            return await self._pay_prompt(user)
        if message.get("photo"):
            sizes = [s for s in message["photo"] if isinstance(s, dict)]
            meta = max(sizes, key=lambda s: s.get("file_size") or s.get("width") or 0)
            mime, source = "image/jpeg", "photo"
        else:
            meta = message["document"]
            mime, source = str(meta.get("mime_type") or ""), "file"
            if not (mime.startswith("image/") or mime == "application/pdf"):
                self._say(user, t(lang, "file_type"))
                return "file_type"
        limit = self.config.max_file_bytes
        too_big = t(lang, "file_too_big", mb=limit // (1024 * 1024))
        if (meta.get("file_size") or 0) > limit or not isinstance(meta.get("file_id"), str):
            self._say(user, too_big)
            return "file_too_big"
        info = await self.client.get_file(meta["file_id"])
        if (info.get("file_size") or 0) > limit:
            self._say(user, too_big)
            return "file_too_big"
        try:
            data = await self.client.download_file(info["file_path"], limit)
        except PfaTelegramError as exc:
            if exc.description != "file too large":
                raise
            self._say(user, too_big)
            return "file_too_big"
        if len(data) > limit:
            self._say(user, too_big)
            return "file_too_big"
        digest = sha256_hex(data)
        if self.documents.find_by_sha256(user.id, digest) is not None:
            self._say(user, t(lang, "file_duplicate"))
            return "file_duplicate"
        stored_path = self.storage.save(user.id, data, mime)
        self._files_written.append(stored_path)
        document = self.documents.add(user.id, digest, mime[:64], len(data), stored_path)
        result = await self.core.read_receipt_image(data, mime, self._today())
        if result.status == "not_an_entry" or not result.entries:
            # Nothing filed: forget the file so the user can try the same photo again.
            self.documents.remove(user.id, document)
            self._after_commit.append(lambda: self.storage.delete(stored_path))
            self._say(user, t(lang, "file_unreadable"))
            return "file_unreadable"
        return await self._file(user, result, raw_text=None, source=source, document_id=document.id)

    async def _file(
        self,
        user: PfaUser,
        result: ReadResult,
        raw_text: str | None,
        source: str,
        document_id: Any,
    ) -> str:
        lang = user.language
        saved: list[str] = []
        waiting: list[PfaRecord] = []
        for entry in result.entries:
            record, label = await self._save_entry(user, entry, result, raw_text, source, document_id)
            if record.status == "active":
                saved.append(self._saved_line(lang, record, label))
            else:
                waiting.append(record)
        if len(saved) == 1:
            self._say(user, f"{t(lang, 'saved')}: {saved[0]}")
        elif saved:
            lines = "\n".join(f"• {line}" for line in saved)
            self._say(user, f"{t(lang, 'saved')} ({len(saved)}):\n{lines}")
        for record in waiting:
            self._ask(user, record)
        return "question" if waiting else "saved"

    async def _save_entry(
        self,
        user: PfaUser,
        entry: Entry,
        result: ReadResult,
        raw_text: str | None,
        source: str,
        document_id: Any,
    ) -> tuple[PfaRecord, str | None]:
        entry_date = entry.date or self._today()
        currency = (entry.currency or "RON").upper()
        stages: list[str] = []
        state: dict[str, Any] = {"questions": {}}
        original_amount = original_currency = fx_rate = None
        vat_ron = _money(entry.vat_amount) if entry.vat_amount is not None else None
        if currency == "RON":
            amount_ron = _money(entry.amount)
        else:
            original_amount, original_currency = _money(entry.amount), currency[:3]
            rate = await self.core.rate_to_ron(currency, entry_date)
            if rate is None or rate <= 0:
                # No rate: never guess one. Ask for the amount in lei.
                stages.append(STAGE_AMOUNT)
                amount_ron = Decimal("0.00")
                if entry.vat_amount is not None:
                    state["vat_original"] = str(entry.vat_amount)
                vat_ron = None
            else:
                fx_rate = rate
                amount_ron = _money(entry.amount * rate)
                vat_ron = _money(entry.vat_amount * rate) if entry.vat_amount is not None else None
        if result.status == "unsure":
            stages.append(STAGE_CONFIRM)
            state["questions"][STAGE_CONFIRM] = {"ro": result.question_ro, "en": result.question_en}

        record = self.records.add(
            user.id,
            kind=entry.kind,
            date=entry_date,
            amount_ron=amount_ron,
            # The journal needs cash or bank; when the message does not say, bank is assumed.
            payment=entry.payment or "bank",
            doc_type=entry.doc_type if entry.doc_type in DOC_TYPES else "other",
            doc_number=(entry.doc_number or "")[:64],
            description=entry.description or "",
            counterparty=(entry.counterparty or None) and entry.counterparty[:255],
            vat_amount_ron=vat_ron,
            original_amount=original_amount,
            original_currency=original_currency,
            fx_rate=fx_rate,
            raw_text=entry.raw or raw_text,
            source=source,
            document_id=document_id,
            status="active",
        )
        label: str | None = None
        if entry.kind == "expense" and STAGE_AMOUNT not in stages:
            ron_entry = replace(
                entry, amount=amount_ron, currency="RON", vat_amount=vat_ron, date=entry_date
            )
            label = self._classify(user, record, ron_entry, stages, state)
        if stages:
            state["stages"], state["label"] = stages, label
            record.status, record.pending = "pending", state
        self.db.flush()
        return record, label

    def _classify(
        self, user: PfaUser, record: PfaRecord, entry: Entry, stages: list[str], state: dict
    ) -> str:
        treatment: Treatment = self.core.classify(entry, self._profile(user, record.date.year))
        record.category = treatment.category[:64]
        record.deductibility = treatment.deductibility
        record.share = treatment.share
        record.cap_key = treatment.cap_key
        if treatment.question_ro or treatment.question_en:
            stages.append(STAGE_USE)
            state.setdefault("questions", {})[STAGE_USE] = {
                "ro": treatment.question_ro,
                "en": treatment.question_en,
            }
        return treatment.label_ro

    def _amount_given(self, user: PfaUser, record: PfaRecord, amount: Decimal) -> str:
        state = dict(record.pending or {})
        stages = list(state.get("stages", []))[1:]
        record.amount_ron = _money(amount)
        if record.original_amount:
            record.fx_rate = (record.amount_ron / record.original_amount).quantize(
                Decimal("0.000001")
            )
            if state.get("vat_original"):
                record.vat_amount_ron = _money(Decimal(state["vat_original"]) * record.fx_rate)
        if record.kind == "expense":
            entry = _core_types().Entry(
                kind="expense",
                amount=record.amount_ron,
                currency="RON",
                date=record.date,
                description=record.description,
                counterparty=record.counterparty,
                payment=record.payment,  # type: ignore[arg-type]
                doc_type=record.doc_type,  # type: ignore[arg-type]
                doc_number=record.doc_number or None,
                vat_amount=record.vat_amount_ron,
                raw=record.raw_text or "",
            )
            state["label"] = self._classify(user, record, entry, stages, state)
        state["stages"] = [STAGE_AMOUNT, *stages]
        record.pending = state
        return self._advance(user, record)

    def _advance(self, user: PfaUser, record: PfaRecord) -> str:
        """The current question is answered: ask the next one, or file the record."""
        state = dict(record.pending or {})
        stages = list(state.get("stages", []))[1:]
        if stages:
            state["stages"] = stages
            record.pending = state
            self._ask(user, record)
            return "question"
        record.status, record.pending = "active", None
        line = self._saved_line(user.language, record, state.get("label"))
        self._say(user, f"{t(user.language, 'saved')}: {line}")
        return "saved"

    def _ask(self, user: PfaUser, record: PfaRecord) -> None:
        lang = user.language
        state = record.pending or {}
        stage = state["stages"][0]
        asked = (state.get("questions") or {}).get(stage) or {}
        seq = record.seq

        def button(key: str, answer: str) -> dict[str, str]:
            return {"text": t(lang, key), "callback_data": f"rc:{seq}:{answer}"}

        cancel = [button("btn_cancel", "no")]
        if stage == STAGE_AMOUNT:
            text = t(
                lang,
                "ask_amount",
                currency=record.original_currency,
                date=fmt_date(record.date, lang),
            )
            rows = [cancel]
        elif stage == STAGE_CONFIRM:
            text = asked.get(lang) or asked.get("ro") or t(lang, "ask_confirm_default")
            rows = [[button("btn_confirm", "ok")], cancel]
        elif stage == STAGE_USE:
            text = asked.get(lang) or asked.get("ro") or t(lang, "ask_use_default")
            rows = [
                [button("btn_use_full", "full")],
                [button("btn_use_mixed", "mixed"), button("btn_use_personal", "personal")],
            ]
        else:
            text = t(lang, "ask_share")
            rows = [
                [
                    {"text": f"{int(share * 100)}%", "callback_data": f"rc:{seq}:{answer}"}
                    for answer, share in SHARE_CHOICES.items()
                ]
            ]
        self._say(user, f"{text}\n\n{self._brief(lang, record)}", {"inline_keyboard": rows})

    def _amount_text(self, lang: str, record: PfaRecord) -> str:
        if record.amount_ron == 0 and record.original_amount is not None:
            return fmt_money(record.original_amount, lang, record.original_currency or "")
        return fmt_money(record.amount_ron, lang)

    def _brief(self, lang: str, record: PfaRecord) -> str:
        parts = [t(lang, "record_no", n=record.seq), self._amount_text(lang, record)]
        if record.description:
            parts.append(record.description[:80])
        return " · ".join(parts)

    def _saved_line(self, lang: str, record: PfaRecord, label: str | None) -> str:
        amount = fmt_money(record.amount_ron, lang)
        if record.kind == "income":
            parts = [f"{t(lang, 'income')} {amount}"]
        else:
            parts = [amount]
            if label or record.category:
                parts.append(label or record.category)
            parts.append(deductibility_text(record.deductibility, record.share, lang))
        document = doc_text(record.doc_type, record.doc_number, lang)
        if document:
            parts.append(document)
        parts.append(fmt_date(record.date, lang))
        if record.original_amount is not None and record.fx_rate is not None:
            original = fmt_money(record.original_amount, lang, record.original_currency or "")
            parts.append(f"{original} × {fmt_number(record.fx_rate, lang, 4)}")
        parts.append(t(lang, "record_no", n=record.seq))
        return " · ".join(parts)
