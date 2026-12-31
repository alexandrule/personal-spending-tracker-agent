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
from app.services.pfa import employees, onboarding, profile
from app.services.pfa.billing import (
    INVOICE_PAYLOAD,
    STARS_CURRENCY,
    StarsCheckout,
    access_state,
    aware,
    extended_paid_until,
    is_our_invoice,
)
from app.services.pfa.core import PfaCore, UnknownCountry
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
    parse_payment_word,
    parse_share_text,
    payment_text,
    t,
)

if TYPE_CHECKING:
    from app.pfa.countries import Country
    from app.pfa.types import Entry, Profile, ReadResult, Record, Treatment

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")
DOC_TYPES = ("factura", "bon", "chitanta", "extras", "contract", "other")
# Stages a pending record waits on, always asked in this order.
STAGE_AMOUNT = "amount"  # no exchange rate: the user types the amount in the book currency
STAGE_CONFIRM = "confirm"  # the reader was unsure
STAGE_USE = "use"  # the classifier asks about business use
STAGE_SHARE = "share"  # mixed use and no statutory percentage: the user states the part
# The rules offer their own one-tap answers (``Treatment.choices``): "E pentru activitate /
# Nu trece în registru" for personal spending, the useful life of a fixed asset, ...
STAGE_CHOICE = "choice"
CHOICE_DROP = "drop"  # the choice that means "do not file this record"
# "This is not an expense" (own money, a loan, a transfer): not filed, said as such.
CHOICE_NOT_EXPENSE = "not_expense"
# The reader could not tell whether money came in or went out (``ReadResult.ask``): one
# tap settles it. The kind guessed by the reader is never used.
STAGE_DIRECTION = "direction"
DIRECTION_ANSWERS = {"inc": "income", "exp": "expense", "none": None}
# One-tap answers to the share question; any other percentage can be typed ("30%").
SHARE_CHOICES = {"p25": Decimal("0.25"), "p50": Decimal("0.50"), "p75": Decimal("0.75")}
# Button answers to the business-use question -> the answer the core understands.
USE_ANSWERS = {"full": "business", "mixed": "mixed", "personal": "personal"}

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
        amount=record.amount,
        payment=record.payment,  # type: ignore[arg-type]
        doc_type=record.doc_type,
        doc_number=record.doc_number,
        description=record.description,
        counterparty=record.counterparty,
        vat_amount=record.vat_amount,
        category=record.category,
        deductibility=record.deductibility,  # type: ignore[arg-type]
        share=record.share,
        cap_key=record.cap_key,
        original_amount=record.original_amount,
        original_currency=record.original_currency,
        fx_rate=record.fx_rate,
        useful_life_years=record.useful_life_years,
        put_into_use=record.put_into_use,
        buyer_code_on_receipt=record.buyer_code_on_receipt,
    )


def to_core_entry(record: PfaRecord) -> Entry:
    """The entry a filed record stands for, in the book currency (used to classify again)."""
    return _core_types().Entry(
        kind=record.kind,  # type: ignore[arg-type]
        amount=record.amount,
        currency=record.book_currency,
        date=record.date,
        description=record.description,
        counterparty=record.counterparty,
        payment=None if record.payment_assumed else record.payment,  # type: ignore[arg-type]
        doc_type=record.doc_type,  # type: ignore[arg-type]
        doc_number=record.doc_number or None,
        vat_amount=record.vat_amount,
        raw=record.raw_text or "",
        buyer_code_on_receipt=record.buyer_code_on_receipt,
    )


def treatment_info(treatment: Treatment) -> dict[str, Any]:
    """What the reply shows about a treatment: label, legal reference, "de verificat"."""
    return {
        "label": {"ro": treatment.label_ro, "en": treatment.label_en or treatment.label_ro},
        "source": treatment.source,
        "review": bool(treatment.needs_review),
        # The user said there is no document for it ("fără factură", "no receipt").
        "no_document": bool(getattr(treatment, "no_document", False)),
        # Short lines the country's rules want under the record (VAT taken out, a personal
        # payment made from the business's money...).
        "notes": {
            "ro": list(getattr(treatment, "reply_notes_ro", ())),
            "en": list(getattr(treatment, "reply_notes_en", ())),
        },
    }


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
        try:
            return await self._route(kind, body, chat_id, sender)
        except UnknownCountry:
            # The user's country has no rules loaded. Every handler resolves the country
            # before it writes anything, so nothing was filed; never use another country's.
            lang = lang_from_code(sender.get("language_code"))
            self._say_chat(chat_id, t(lang, "country_unavailable"))
            return "country_unavailable"

    async def _route(self, kind: str, body: dict, chat_id: int, sender: dict) -> str:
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

    def _country(self, user: PfaUser) -> Country:
        """The rules of the user's own country; raises UnknownCountry, never falls back."""
        return self.core.country(user.country)

    def _profile(self, user: PfaUser, year: int) -> Profile:
        return _core_types().Profile(
            tax_year=year,
            vat_payer=user.vat_payer,
            has_other_insurance=user.has_other_insurance,
            country=user.country,
            regime=user.regime,
            salary_at_least_6_min_wages=user.salary_at_least_6_min_wages,
            exemption_used_at_work=user.exemption_used_at_work,
            pensioner=user.pensioner,
            carried_losses=user.carried_losses or Decimal(0),
            headcount=employees.headcount(user),
            today=self._today(),
        )

    def _regime_text(self, user: PfaUser, key: str) -> str | None:
        """A text the user's regime words for itself ("help", "not_understood", ...)."""
        by_regime = getattr(self._country(user), "texts_by_regime", None) or {}
        own = (by_regime.get(user.regime) or {}).get(key)
        return own[1 if user.language == "en" else 0] if own else None

    def _asks_employees(self, user: PfaUser) -> bool:
        """Whether the user's regime has a minimum per employee (it asks the headcount)."""
        by_regime = self._country(user).onboarding_by_regime or {}
        return onboarding.STATE_EMPLOYEES in by_regime.get(user.regime, ())

    def _book_money(self, user: PfaUser, value: Decimal, currency: str | None = None) -> str:
        """An amount in a book currency, named the way that country names it."""
        country = self._country(user)
        if currency is None or currency == country.book_currency:
            return f"{fmt_number(value, user.language)} {country.currency_label(user.language)}"
        return fmt_money(value, user.language, currency)

    def _create_user(self, chat_id: int, sender: dict) -> PfaUser:
        now = self.now()
        return self.users.create(
            chat_id=chat_id,
            language=lang_from_code(sender.get("language_code")),
            display_name=_display_name(sender),
            trial_started_at=now,
            trial_ends_at=now + timedelta(days=self.config.trial_days),
            country=self.core.default_country,
            onboarding_state=onboarding.first_state(self.core),
        )

    def _start(self, user: PfaUser, welcome: bool = False) -> str:
        pending_question = onboarding.question(user, self.core)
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
            return self._start(user, welcome=onboarding.is_first_question(user, self.core))
        if command in ("/ajutor", "/help"):
            text = t(lang, "help")
            if user.onboarding_state == onboarding.STATE_DONE:
                own = self._regime_text(user, "help")
                if own:
                    text = own  # a regime's own help (a company owner is not a sole trader)
                elif self._asks_employees(user):
                    text += "\n" + t(lang, "help_employees")
            self._say(user, text)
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
        if command in ("/nume", "/name"):
            return self._set_name(user, argument)
        if command in ("/plata", "/payment"):
            return self._payment_command(user, argument)
        if command in ("/profil", "/profile"):
            return self._profile_command(user, argument)
        if command == "/registru":
            return self._summary(user, argument)
        if command == "/export":
            return self._export(user, argument)
        if command in ("/scadente", "/deadlines"):
            return self._deadlines(user)
        if command in ("/regim", "/regime"):
            return self._change_regime(user)
        if command in ("/angajati", "/employees"):
            return self._employees_command(user, argument)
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
        """The year's records, fiscal register and tax estimate, by the user's country."""
        country = self._country(user)
        # The register gets every year: assets bought earlier are still depreciated.
        everything = [to_core_record(r) for r in self.records.list_active(user.id)]
        records = [r for r in everything if r.date.year == year]
        profile = self._profile(user, year)
        register = country.build_fiscal_register(everything, profile)
        taxes = country.estimate_taxes(register, profile)
        return records, register, taxes, profile

    def _summary(self, user: PfaUser, argument: str) -> str:
        country = self._country(user)
        year = self._year(user, argument, "/registru")
        if year is None:
            return "year_usage"
        _, register, taxes, _ = self._books(user, year)
        text = country.year_summary_text(register, taxes, user.language)
        assumed = self.records.count_payment_assumed(user.id, year)
        if assumed:
            text += "\n\n" + t(user.language, "summary_payment_assumed", n=assumed)
        self._say(user, text)
        return "summary"

    def _export(self, user: PfaUser, argument: str) -> str:
        country = self._country(user)
        year = self._year(user, argument, "/export")
        if year is None:
            return "year_usage"
        records, register, taxes, _ = self._books(user, year)
        if not records:
            self._say(user, t(user.language, "no_records", year=year))
            return "no_records"
        journal = country.build_journal(records, year)
        holder = user.holder_name or user.display_name or ""
        xlsx = country.export_xlsx(journal, register, taxes, holder)
        pdf = country.export_pdf(journal, register, taxes, holder)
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
        if user.regime in getattr(country, "csv_regimes", ()):
            # Regimes with a month-by-month table also get it as CSV, after the journal.
            csv_data = country.export_csv(journal, holder, taxes)
            self._outbox.append(
                lambda: self.client.send_document(
                    chat_id, f"registre-{year}.csv", csv_data, "text/csv", caption
                )
            )
        return "export"

    def _deadlines(self, user: PfaUser) -> str:
        """/scadente: the next payment and filing dates, by the user's country and regime."""
        country = self._country(user)
        if country.deadlines_text is None:
            self._say(user, t(user.language, "deadlines_unavailable"))
            return "deadlines_unavailable"
        today = self._today()
        everything = [to_core_record(r) for r in self.records.list_active(user.id)]
        profile = self._profile(user, today.year)
        self._say(user, country.deadlines_text(everything, profile, today, user.language))
        return "deadlines"

    def _change_regime(self, user: PfaUser) -> str:
        """/regim: ask the regime question again (and the questions that depend on it)."""
        country = self._country(user)
        if user.onboarding_state != onboarding.STATE_DONE:
            return self._start(user)
        if onboarding.STATE_REGIME not in country.onboarding:
            self._say(user, t(user.language, "unknown_command"))
            return "unknown_command"
        user.onboarding_state = onboarding.STATE_REGIME
        self._say(user, *onboarding.question(user, self.core))
        return "onboarding"

    def _employees_command(self, user: PfaUser, argument: str) -> str:
        """/angajati 2 · /angajati 2026-03 2: the employees counted for the monthly minimum."""
        lang = user.language
        if user.onboarding_state != onboarding.STATE_DONE:
            return self._start(user)
        if not self._asks_employees(user):
            self._say(user, t(lang, "unknown_command"))
            return "unknown_command"
        if not argument:
            self._say(user, employees.view_text(user, lang))
            return "employees"
        parsed = employees.parse_command(argument, self._today())
        if parsed is None:
            self._say(user, employees.usage(lang))
            return "employees_usage"
        count, month, only = parsed
        employees.store(user, count, month, only)
        text = employees.set_text(lang, count, month, only)
        zero = self._regime_text(user, "zero_headcount") if count == 0 else None
        self._say(user, f"{text}\n{zero}" if zero else text)
        return "employees_set"

    def _profile_command(self, user: PfaUser, argument: str) -> str:
        """/profil: the tax facts given at sign-up, with buttons to change them;
        "/profil pierderi 1234,50" sets the fiscal losses carried from earlier years."""
        lang = user.language
        if user.onboarding_state != onboarding.STATE_DONE:
            return self._start(user)
        country = self._country(user)
        if argument:
            losses = profile.parse_losses(argument)
            if losses is None:
                self._say(user, profile.losses_usage(lang))
                return "profile_usage"
            user.carried_losses = losses
        floor = self.core.salary_floor(user.country, self._today().year)
        text, markup = profile.profile_view(
            user,
            lang,
            floor,
            self._book_money(user, user.carried_losses or Decimal(0)),
            asks_vat=onboarding.STATE_VAT in country.onboarding,
        )
        if argument:
            text = f"{profile.saved_text(lang)}\n\n{text}"
        self._say(user, text, markup)
        return "profile_saved" if argument else "profile"

    def _profile_callback(self, user: PfaUser, key: str, value: str, notice: list[str]) -> str:
        """A tap on a /profil button."""
        lang = user.language
        outcome = profile.apply_callback(user, key, value)
        if outcome is None or user.onboarding_state != onboarding.STATE_DONE:
            notice.append(t(lang, "question_stale"))
            return "stale"
        floor = self.core.salary_floor(user.country, self._today().year)
        if outcome == "ask_salary" and floor is not None:
            self._say(user, *profile.salary_question(lang, floor, "pf:sal"))
            return "profile_question"
        text, markup = profile.profile_view(
            user,
            lang,
            floor,
            self._book_money(user, user.carried_losses or Decimal(0)),
            asks_vat=onboarding.STATE_VAT in self._country(user).onboarding,
        )
        self._say(user, f"{profile.saved_text(lang)}\n\n{text}", markup)
        return "profile_saved"

    def _set_name(self, user: PfaUser, argument: str) -> str:
        """/nume Prenume Nume: the holder's name printed on the registers."""
        lang = user.language
        name = " ".join(argument.split())[:255]
        if not name:
            current = user.holder_name or user.display_name or t(lang, "name_none")
            self._say(user, t(lang, "name_usage", name=current))
            return "name_usage"
        user.holder_name = name
        self._say(user, t(lang, "name_set", name=name))
        return "name_set"

    def _payment_command(self, user: PfaUser, argument: str) -> str:
        """/plata numerar · /plata 7 banca: fix how a record was paid."""
        lang = user.language
        words = argument.split()
        record: PfaRecord | None = None
        if words and words[0].isdigit():
            record = self.records.get_by_seq(user.id, int(words[0]))
            if record is None or record.status == "deleted":
                self._say(user, t(lang, "record_missing", n=words[0]))
                return "record_missing"
            words = words[1:]
        method = parse_payment_word(" ".join(words))
        if method is None:
            self._say(user, t(lang, "payment_usage"))
            return "payment_usage"
        return self._set_payment(user, record or self.records.last_live(user.id), method)

    def _set_payment(self, user: PfaUser, record: PfaRecord | None, method: str) -> str:
        lang = user.language
        if record is None:
            self._say(user, t(lang, "payment_nothing"))
            return "payment_nothing"
        record.payment, record.payment_assumed = method, False
        self._say(
            user,
            t(lang, "payment_set", brief=self._brief(user, record), method=payment_text(method, lang)),
        )
        return "payment_set"

    def _remove(self, user: PfaUser, record: PfaRecord) -> str:
        brief = self._brief(user, record)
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
            described = onboarding.regime_help(user, self.core, parts[1], parts[2])
            if described is not None:
                # "Nu știu": describe the regimes and ask again; nothing is stored yet.
                self._say(user, *described)
                return "onboarding_help"
            if not onboarding.apply_answer(user, self.core, parts[1], parts[2], self._today()):
                notice.append(t(lang, "question_stale"))
                return "stale"
            return self._after_onboarding_answer(user)
        if parts[0] == "pf" and len(parts) == 3:
            return self._profile_callback(user, parts[1], parts[2], notice)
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

    def _after_onboarding_answer(self, user: PfaUser) -> str:
        next_question = onboarding.question(user, self.core)
        if next_question is not None:
            self._say(user, *next_question)
            return "onboarding"
        text = onboarding.done_text(user, self.core, self.config.trial_days)
        stated = employees.headcount(user)
        zero = self._regime_text(user, "zero_headcount")
        if zero and stated and all(count == 0 for _, count in stated):
            text = f"{text}\n\n{zero}"
        self._say(user, text)
        return "onboarding_done"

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
        if stage == STAGE_DIRECTION and answer in DIRECTION_ANSWERS:
            return self._direction_given(user, record, DIRECTION_ANSWERS[answer])
        if stage == STAGE_USE and answer in USE_ANSWERS:
            return self._use_answered(user, record, USE_ANSWERS[answer])
        if stage == STAGE_SHARE and answer in SHARE_CHOICES:
            return self._share_given(user, record, SHARE_CHOICES[answer])
        if stage == STAGE_CHOICE:
            offered = [choice[0] for choice in (record.pending or {}).get("choices", [])]
            if answer[:1] == "c" and answer[1:].isdigit() and int(answer[1:]) < len(offered):
                return self._choice_made(user, record, offered[int(answer[1:])])
        notice.append(t(lang, "question_stale"))
        return "stale"

    def _treat(self, user: PfaUser, record: PfaRecord, state: dict) -> Treatment:
        """Classify the record again and replay the answers given so far, in order."""
        country = self._country(user)
        tax_profile = self._profile(user, record.date.year)
        treatment = self._first_treatment(user, record)
        for answer, share in state.get("answers", []):
            part = Decimal(share) if share is not None else None
            treatment = country.apply_answer(treatment, answer, part, profile=tax_profile)
        return treatment

    def _first_treatment(self, user: PfaUser, record: PfaRecord) -> Treatment | None:
        """The rules' treatment of a record before any answer. An expense always has one;
        income has one only where the country's regime treats income (None otherwise)."""
        country = self._country(user)
        tax_profile = self._profile(user, record.date.year)
        if record.kind == "income":
            classify_income = getattr(country, "classify_income", None)
            if classify_income is None:
                return None
            if record.doc_number:
                # Lets the regime see that the invoice a receipt names is already filed.
                filed = tuple(
                    (other.doc_number, other.category or "")
                    for other in self.records.list_active(user.id)
                    if other.kind == "income" and other.doc_number and other.id != record.id
                )
                tax_profile = replace(tax_profile, documents=filed)
            return classify_income(to_core_entry(record), tax_profile)
        return country.classify(to_core_entry(record), tax_profile)

    def _answered(self, user: PfaUser, record: PfaRecord, answer: str, share: Decimal | None) -> str:
        """Store one answer, apply the rules again and ask what they still need, if anything."""
        state = dict(record.pending or {})
        answers = [list(item) for item in state.get("answers", [])]
        if share is not None and answers and answers[-1] == ["mixed", None]:
            answers.pop()  # the percentage completes the "mixed" answer given before
        answers.append([answer, None if share is None else str(share)])
        state["answers"] = answers
        result = self._treat(user, record, state)
        if getattr(result, "personal_use", False) and not result.question_ro:
            # Personal spending is not an operation of the business: it is not filed.
            seq = record.seq
            self._drop_record(user, record)
            self._say(user, t(user.language, "personal_not_filed", n=seq))
            return "personal_not_filed"
        self._apply_treatment(record, result, state)
        follow_up = self._question_stage(result, state)
        if follow_up is not None:
            state["stages"] = [follow_up, *state.get("stages", [])[1:]]
            record.pending = state
            self._ask(user, record)
            return "question"
        record.pending = state
        return self._advance(user, record)

    @staticmethod
    def _question_stage(treatment: Treatment, state: dict) -> str | None:
        """The stage that asks the question a treatment still carries; None when it has none."""
        if not (treatment.question_ro or treatment.question_en):
            return None
        choices = getattr(treatment, "choices", ())
        # A loan instalment: a typed amount answers "how much of it is interest?".
        state["asks_interest"] = bool(getattr(treatment, "asks_interest", False))
        if choices:
            stage = STAGE_CHOICE
            state["choices"] = [list(choice) for choice in choices]
        elif treatment.needs_share:
            # No statutory percentage: nothing is deducted until the user states the part.
            stage = STAGE_SHARE
        else:
            stage = STAGE_USE
        questions = dict(state.get("questions") or {})
        questions[stage] = {"ro": treatment.question_ro, "en": treatment.question_en}
        state["questions"] = questions
        return stage

    def _use_answered(self, user: PfaUser, record: PfaRecord, answer: str) -> str:
        """Business, mixed or personal: the country's rules decide what that means."""
        return self._answered(user, record, answer, None)

    def _share_given(self, user: PfaUser, record: PfaRecord, share: Decimal) -> str:
        """The business part of a mixed-use expense, tapped (25/50/75%) or typed ("30%")."""
        return self._answered(user, record, "mixed", share)

    def _direction_given(self, user: PfaUser, record: PfaRecord, kind: str | None) -> str:
        """Income from the activity, a payment, or not an operation of the activity."""
        if kind is None:
            seq = record.seq
            self._drop_record(user, record)
            self._say(user, t(user.language, "not_operation", n=seq))
            return "not_an_operation"
        state = dict(record.pending or {})
        stages = list(state.get("stages", []))[1:]
        record.kind = kind
        if STAGE_AMOUNT not in stages:
            # Only now is the direction known: the rules classify it.
            self._classify(user, record, stages, state)
        state["stages"] = [STAGE_DIRECTION, *stages]
        record.pending = state
        return self._advance(user, record)

    def _choice_made(self, user: PfaUser, record: PfaRecord, answer: str) -> str:
        """One of the answers the rules offered (``Treatment.choices``)."""
        if answer == CHOICE_NOT_EXPENSE:
            seq = record.seq
            self._drop_record(user, record)
            self._say(user, t(user.language, "not_operation", n=seq))
            return "not_an_operation"
        if answer == CHOICE_DROP:
            seq = record.seq
            self._drop_record(user, record)
            self._say(user, t(user.language, "personal_not_filed", n=seq))
            return "personal_not_filed"
        return self._answered(user, record, answer, None)

    def _apply_treatment(self, record: PfaRecord, treatment: Treatment, state: dict) -> None:
        record.category = treatment.category[:64]
        record.deductibility = treatment.deductibility
        record.share = treatment.share
        record.cap_key = treatment.cap_key
        # Fixed assets: the life and commissioning date stated in the message or chosen.
        life = getattr(treatment, "useful_life_years", None)
        if life:
            record.useful_life_years = life
        in_use = getattr(treatment, "put_into_use", None)
        if in_use:
            record.put_into_use = in_use
        if getattr(treatment, "no_document", False):
            # "n-am factură": the word names the missing document, not one that exists.
            record.doc_type = "other"
            record.doc_number = ""
        # VAT payer: the VAT the rules took out of an amount stated "cu TVA".
        vat = getattr(treatment, "vat_amount", None)
        if vat is not None and record.vat_amount is None:
            record.vat_amount = vat
        if getattr(treatment, "payment_irrelevant", False):
            # Cash or bank changes nothing under this regime: "bank" is not flagged as assumed.
            record.payment_assumed = False
        state["info"] = treatment_info(treatment)

    # ------------------------------------------------------------------ entries

    async def _on_entry_text(self, user: PfaUser, text: str) -> str:
        if user.onboarding_state == onboarding.STATE_EMPLOYEES and onboarding.apply_answer(
            user, self.core, onboarding.STATE_EMPLOYEES, text.strip(), self._today()
        ):
            # The number of employees, typed instead of tapped.
            return self._after_onboarding_answer(user)
        if user.onboarding_state != onboarding.STATE_DONE:
            return self._start(user)
        if not self._has_access(user):
            return await self._pay_prompt(user)
        country = self._country(user)
        pending = self.records.list_pending(user.id)

        def waiting_on(stage: str) -> PfaRecord | None:
            return next(
                (r for r in pending if (r.pending or {}).get("stages", [None])[0] == stage), None
            )

        # A bare percentage answers the open "which part is for the business?" question.
        share = parse_share_text(text, country.parse_share)
        share_record = waiting_on(STAGE_SHARE)
        amount_record = waiting_on(STAGE_AMOUNT)
        # A bare number goes to an open "amount in lei?" question first, unless it has a "%".
        answers_share = share is not None and share_record is not None
        if answers_share and ("%" in text or amount_record is None):
            return self._share_given(user, share_record, share)
        amount = parse_amount(text)
        if amount is not None and amount_record is not None:
            return self._amount_given(user, amount_record, amount)
        interest_record = next(
            (
                r
                for r in pending
                if (r.pending or {}).get("asks_interest")
                and (r.pending or {}).get("stages", [None])[0] == STAGE_CHOICE
                and r.original_amount is None
            ),
            None,
        )
        if amount is not None and interest_record is not None and amount < interest_record.amount:
            return self._interest_given(user, interest_record, _money(amount))
        # "numerar" / "cash" / "bancă" right after an entry fixes how it was paid.
        method = parse_payment_word(text)
        if method is not None:
            return self._set_payment(user, self.records.last_live(user.id), method)
        result = self.core.read_message(
            text, self._today(), country.book_currency, country.lei_means
        )
        reread = getattr(country, "reread", None)
        if reread is not None:
            # The user's regime may mean a message differently (a company's invoice issued).
            result = reread(text, result, self._profile(user, self._today().year))
        if result.status == "not_an_entry" or not result.entries:
            # A reader that found nothing to file may still say why (for example a
            # message in an alphabet it does not read): pass that on instead of the
            # generic reply.
            why = result.question_en if user.language == "en" else result.question_ro
            unread = result.status == "unsure" and not result.entries and why
            generic = self._regime_text(user, "not_understood") or t(
                user.language, "not_understood"
            )
            self._say(user, why if unread else generic)
            return "not_an_entry"
        return await self._file(user, result, raw_text=text, source="text", document_id=None)

    async def _on_file(self, user: PfaUser, message: dict) -> str:
        lang = user.language
        if user.onboarding_state != onboarding.STATE_DONE:
            return self._start(user)
        if not self._has_access(user):
            return await self._pay_prompt(user)
        country = self._country(user)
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
        result = await self.core.read_receipt_image(data, mime, self._today(), country.lei_means)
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
        saved: list[PfaRecord] = []
        lines: list[str] = []
        waiting: list[PfaRecord] = []
        for entry in result.entries:
            record, info = await self._save_entry(user, entry, result, raw_text, source, document_id)
            if record.status == "active":
                saved.append(record)
                lines.append(self._saved_line(user, record, info))
            else:
                waiting.append(record)
        if len(saved) == 1:
            text = f"{t(lang, 'saved')}: {lines[0]}"
        elif saved:
            text = f"{t(lang, 'saved')} ({len(saved)}):\n" + "\n".join(f"• {ln}" for ln in lines)
        if saved:
            note = self._payment_note(lang, saved)
            self._say(user, f"{text}\n{note}" if note else text)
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
    ) -> tuple[PfaRecord, dict[str, Any] | None]:
        country = self._country(user)
        book = country.book_currency
        entry_date = entry.date or self._today()
        currency = (entry.currency or book).upper()
        if currency == "LEI":
            currency = country.lei_means
        stages: list[str] = []
        state: dict[str, Any] = {"questions": {}}
        original_amount = original_currency = fx_rate = None
        vat = _money(entry.vat_amount) if entry.vat_amount is not None else None
        if currency == book:
            amount = _money(entry.amount)
        else:
            original_amount, original_currency = _money(entry.amount), currency[:3]
            # The country says which day's official rate applies (Romania: the last banking
            # day before the operation, OMFP 170/2015 pct. 18); otherwise the entry date.
            fx_day = getattr(country, "fx_day", None)
            rate_date = fx_day(entry_date) if fx_day is not None else entry_date
            rate = await self.core.rate(currency, rate_date, country.fx_base)
            if rate is None or rate <= 0:
                # No rate: never guess one. Ask for the amount in the book currency.
                stages.append(STAGE_AMOUNT)
                amount = Decimal("0.00")
                if entry.vat_amount is not None:
                    state["vat_original"] = str(entry.vat_amount)
                vat = None
            else:
                fx_rate = rate
                amount = _money(entry.amount * rate)
                vat = _money(entry.vat_amount * rate) if entry.vat_amount is not None else None
        direction_asked = result.status == "unsure" and getattr(result, "ask", None) == "direction"
        if result.status == "unsure":
            stage = STAGE_DIRECTION if direction_asked else STAGE_CONFIRM
            stages.append(stage)
            state["questions"][stage] = {"ro": result.question_ro, "en": result.question_en}

        record = self.records.add(
            user.id,
            kind=entry.kind,
            date=entry_date,
            amount=amount,
            book_currency=book,
            # The journal needs cash or bank. When the message does not say, bank is
            # assumed, marked as assumed and said in the reply so the user can fix it.
            payment=entry.payment or "bank",
            payment_assumed=entry.payment is None,
            doc_type=entry.doc_type if entry.doc_type in DOC_TYPES else "other",
            doc_number=(entry.doc_number or "")[:64],
            description=entry.description or "",
            counterparty=(entry.counterparty or None) and entry.counterparty[:255],
            vat_amount=vat,
            original_amount=original_amount,
            original_currency=original_currency,
            fx_rate=fx_rate,
            buyer_code_on_receipt=entry.buyer_code_on_receipt,
            raw_text=entry.raw or raw_text,
            source=source,
            document_id=document_id,
            status="active",
        )
        if STAGE_AMOUNT not in stages and not direction_asked:
            self._classify(user, record, stages, state)
        if stages:
            state["stages"] = stages
            record.status, record.pending = "pending", state
        self.db.flush()
        return record, state.get("info")

    def _classify(self, user: PfaUser, record: PfaRecord, stages: list[str], state: dict) -> None:
        """First treatment of a record; a question from the rules becomes a stage. Income
        is treated only where the country's regime treats income."""
        treatment = self._first_treatment(user, record)
        if treatment is None:
            return
        self._apply_treatment(record, treatment, state)
        state.pop("answers", None)
        stage = self._question_stage(treatment, state)
        if stage is not None:
            stages.append(stage)

    def _interest_given(self, user: PfaUser, record: PfaRecord, interest: Decimal) -> str:
        """The interest part of a loan instalment: filed as its own payment (the rules treat
        interest on a bank loan as an expense); the rest of the instalment is the principal,
        which is not an expense."""
        lang = user.language
        record.amount = _money(record.amount - interest)
        record.description = f"{record.description or t(lang, 'instalment')} ({t(lang, 'principal_only')})"[:255]
        part = self.records.add(
            user.id,
            kind="expense",
            date=record.date,
            amount=interest,
            book_currency=record.book_currency,
            payment=record.payment,
            payment_assumed=record.payment_assumed,
            doc_type=record.doc_type,
            doc_number=record.doc_number,
            description=t(lang, "interest_part"),
            counterparty=record.counterparty,
            vat_amount=None,
            original_amount=None,
            original_currency=None,
            fx_rate=None,
            buyer_code_on_receipt=None,
            raw_text=t(lang, "interest_part"),
            source=record.source,
            document_id=record.document_id,
            status="active",
        )
        stages: list[str] = []
        state: dict[str, Any] = {"questions": {}}
        self._classify(user, part, stages, state)
        if stages:
            state["stages"] = stages
            part.status, part.pending = "pending", state
            self._ask(user, part)
        else:
            self._say(user, f"{t(lang, 'saved')}: {self._saved_line(user, part, state.get('info'))}")
        self.db.flush()
        return self._choice_made(user, record, "no_interest")

    def _amount_given(self, user: PfaUser, record: PfaRecord, amount: Decimal) -> str:
        state = dict(record.pending or {})
        stages = list(state.get("stages", []))[1:]
        record.amount = _money(amount)
        if record.original_amount:
            record.fx_rate = (record.amount / record.original_amount).quantize(
                Decimal("0.000001")
            )
            if state.get("vat_original"):
                record.vat_amount = _money(Decimal(state["vat_original"]) * record.fx_rate)
        if STAGE_DIRECTION not in stages:
            self._classify(user, record, stages, state)
        state["stages"] = [STAGE_AMOUNT, *stages]
        record.pending = state
        return self._advance(user, record)

    def _advance(self, user: PfaUser, record: PfaRecord) -> str:
        """The current question is answered: ask the next one, or file the record."""
        lang = user.language
        state = dict(record.pending or {})
        stages = list(state.get("stages", []))[1:]
        if stages:
            state["stages"] = stages
            record.pending = state
            self._ask(user, record)
            return "question"
        record.status, record.pending = "active", None
        text = f"{t(lang, 'saved')}: {self._saved_line(user, record, state.get('info'))}"
        note = self._payment_note(lang, [record])
        self._say(user, f"{text}\n{note}" if note else text)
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
                book=self._country(user).currency_label(lang),
            )
            rows = [cancel]
        elif stage == STAGE_CONFIRM:
            text = asked.get(lang) or asked.get("ro") or t(lang, "ask_confirm_default")
            rows = [[button("btn_confirm", "ok")], cancel]
        elif stage == STAGE_DIRECTION:
            text = asked.get(lang) or asked.get("ro") or t(lang, "ask_direction_default")
            rows = [
                [button("btn_dir_income", "inc")],
                [button("btn_dir_expense", "exp")],
                [button("btn_dir_none", "none")],
            ]
        elif stage == STAGE_USE:
            text = asked.get(lang) or asked.get("ro") or t(lang, "ask_use_default")
            rows = [
                [button("btn_use_full", "full")],
                [button("btn_use_mixed", "mixed"), button("btn_use_personal", "personal")],
            ]
        elif stage == STAGE_CHOICE:
            text = asked.get(lang) or asked.get("ro") or t(lang, "ask_use_default")
            offered = state.get("choices") or []
            rows = [
                [
                    {
                        "text": choice[2] if lang == "en" else choice[1],
                        "callback_data": f"rc:{seq}:c{index}",
                    }
                ]
                for index, choice in enumerate(offered)
            ]
            if not any(choice[0] in (CHOICE_DROP, CHOICE_NOT_EXPENSE) for choice in offered):
                rows.append(cancel)
        else:
            text = asked.get(lang) or asked.get("ro") or t(lang, "ask_share")
            text = f"{text}\n{t(lang, 'ask_share_hint')}"
            rows = [
                [
                    {"text": f"{int(share * 100)}%", "callback_data": f"rc:{seq}:{answer}"}
                    for answer, share in SHARE_CHOICES.items()
                ],
                cancel,
            ]
        self._say(user, f"{text}\n\n{self._brief(user, record)}", {"inline_keyboard": rows})

    def _amount_text(self, user: PfaUser, record: PfaRecord) -> str:
        if record.amount == 0 and record.original_amount is not None:
            return fmt_money(record.original_amount, user.language, record.original_currency or "")
        return self._book_money(user, record.amount, record.book_currency)

    def _brief(self, user: PfaUser, record: PfaRecord) -> str:
        parts = [t(user.language, "record_no", n=record.seq), self._amount_text(user, record)]
        if record.description:
            parts.append(record.description[:80])
        return " · ".join(parts)

    def _saved_line(self, user: PfaUser, record: PfaRecord, info: dict[str, Any] | None) -> str:
        """One filed record: amount, category, deduction, document, date, number; then the
        legal reference of the treatment and "de verificat" when the rule is unconfirmed."""
        lang = user.language
        info = info or {}
        amount = self._book_money(user, record.amount, record.book_currency)
        if record.kind == "income":
            # A regime that treats income names it ("venit din vânzări"); otherwise "încasare".
            named = (info.get("label") or {}).get(lang)
            parts = [f"{named or t(lang, 'income')} {amount}"]
        else:
            parts = [amount]
            label = (info.get("label") or {}).get(lang) or record.category
            if label:
                parts.append(label)
            parts.append(deductibility_text(record.deductibility, record.share, lang))
        document = doc_text(record.doc_type, record.doc_number, lang)
        if document:
            parts.append(document)
        parts.append(fmt_date(record.date, lang))
        if record.original_amount is not None and record.fx_rate is not None:
            original = fmt_money(record.original_amount, lang, record.original_currency or "")
            parts.append(f"{original} × {fmt_number(record.fx_rate, lang, 4)}")
        parts.append(t(lang, "record_no", n=record.seq))
        line = " · ".join(parts)
        basis = [t(lang, "legal_ref", source=info["source"])] if info.get("source") else []
        if info.get("review"):
            basis.append(t(lang, "review_flag"))
        text = f"{line}\n   {' · '.join(basis)}" if basis else line
        if info.get("no_document"):
            text += f"\n   {t(lang, 'no_document_note')}"
        notes = info.get("notes") or {}
        for note in notes.get(lang) or notes.get("ro") or []:
            text += f"\n   {note}"
        if record.original_amount is not None and record.fx_rate is not None:
            # The country's conversion rule and its reference (empty for most countries).
            country = self._country(user)
            fx_note = country.fx_note_en if lang == "en" else country.fx_note_ro
            own = (getattr(country, "fx_note_by_regime", None) or {}).get(user.regime)
            if own:
                fx_note = own[1 if lang == "en" else 0]
            if fx_note:
                text += f"\n   {fx_note}"
        return text

    @staticmethod
    def _payment_note(lang: str, saved: list[PfaRecord]) -> str:
        """Says that "bank" was only assumed for these records, and how to fix it."""
        assumed = [record for record in saved if record.payment_assumed]
        if not assumed:
            return ""
        if len(saved) == 1:
            return t(lang, "payment_assumed_one")
        numbers = ", ".join(str(record.seq) for record in assumed)
        return t(lang, "payment_assumed_many", numbers=numbers, n=assumed[-1].seq)
