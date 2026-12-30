"""Free trial and the monthly plan paid in Telegram Stars."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from app.models.pfa_user import PfaUser
from app.services.pfa.telegram_client import PfaTelegramError
from app.services.pfa.texts import t

logger = logging.getLogger(__name__)

STARS_CURRENCY = "XTR"
INVOICE_PAYLOAD = "pfa-monthly-v1"
# The only subscription period Telegram accepts for Stars: 30 days, in seconds.
SUBSCRIPTION_PERIOD_SECONDS = 2_592_000
PLAN_DAYS = 30

AccessState = Literal["paid", "trial", "expired"]


def aware(value: datetime) -> datetime:
    """SQLite hands back naive datetimes; everything is stored as UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def access_state(user: PfaUser, now: datetime) -> AccessState:
    if user.paid_until is not None and aware(user.paid_until) > now:
        return "paid"
    if aware(user.trial_ends_at) > now:
        return "trial"
    return "expired"


def extended_paid_until(
    current: datetime | None, now: datetime, subscription_expiration_date: Any = None
) -> datetime:
    """30 days from the later of now and the current end; Telegram's own end date wins."""
    base = max(now, aware(current)) if current is not None else now
    if isinstance(subscription_expiration_date, int) and subscription_expiration_date > 0:
        telegram_end = datetime.fromtimestamp(subscription_expiration_date, tz=UTC)
        return max(telegram_end, base)
    return base + timedelta(days=PLAN_DAYS)


def is_our_invoice(payload: Any, currency: Any) -> bool:
    return payload == INVOICE_PAYLOAD and currency == STARS_CURRENCY


class _InvoiceClient(Protocol):
    async def create_invoice_link(
        self,
        title: str,
        description: str,
        payload: str,
        prices: list[dict[str, Any]],
        currency: str = ...,
        subscription_period: int | None = ...,
    ) -> str: ...


class StarsCheckout:
    """Builds the pay buttons. The subscription link is the same for everyone, so it is
    created once per language and reused for the life of the process."""

    def __init__(self, price_stars: int, payment_link_url: str | None = None) -> None:
        self.price_stars = price_stars
        self.payment_link_url = payment_link_url
        self._links: dict[str, str] = {}

    def prices(self, lang: str) -> list[dict[str, Any]]:
        return [{"label": t(lang, "invoice_title"), "amount": self.price_stars}]

    async def subscription_link(self, client: _InvoiceClient, lang: str) -> str | None:
        link = self._links.get(lang)
        if link:
            return link
        try:
            link = await client.create_invoice_link(
                title=t(lang, "invoice_title"),
                description=t(lang, "invoice_description"),
                payload=INVOICE_PAYLOAD,
                prices=self.prices(lang),
                currency=STARS_CURRENCY,
                subscription_period=SUBSCRIPTION_PERIOD_SECONDS,
            )
        except PfaTelegramError as exc:
            logger.warning("Could not create the Stars subscription link: %s", exc.description)
            return None
        self._links[lang] = link
        return link

    def keyboard(self, lang: str, subscription_link: str | None) -> dict[str, Any] | None:
        rows: list[list[dict[str, str]]] = []
        if subscription_link:
            rows.append(
                [{"text": t(lang, "btn_pay", stars=self.price_stars), "url": subscription_link}]
            )
        if self.payment_link_url:
            rows.append([{"text": t(lang, "btn_pay_link"), "url": self.payment_link_url}])
        return {"inline_keyboard": rows} if rows else None
