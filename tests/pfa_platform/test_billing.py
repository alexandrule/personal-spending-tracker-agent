from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.models.pfa_payment import PfaPayment
from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser
from app.services.pfa.billing import StarsCheckout, aware
from tests.pfa_platform.conftest import NOW, Bot

ANA = 1001


def user(bot: Bot) -> PfaUser:
    bot.db.expire_all()
    return bot.db.scalar(select(PfaUser))


def record_count(bot: Bot) -> int:
    return bot.db.scalar(select(func.count()).select_from(PfaRecord))


async def test_trial_starts_at_first_start_and_abonament_shows_it(bot: Bot) -> None:
    await bot.onboard(ANA)
    assert aware(user(bot).trial_ends_at) == NOW + timedelta(days=14)
    response = await bot.text(ANA, "/abonament")
    assert response.action == "plan_trial"
    assert bot.telegram.last_text() == (
        "Perioadă de probă: încă 14 zile (până la 28.03.2026).\n"
        "Abonamentul costă 600 ⭐ pe lună și se plătește în Telegram Stars."
    )
    assert bot.telegram.last_buttons() == [
        {"text": "Plătește 600 ⭐ pe lună", "url": "https://t.me/$fake-invoice"}
    ]
    (link,) = bot.telegram.of("createInvoiceLink")
    assert link["currency"] == "XTR"
    assert link["prices"] == [{"label": "Abonament lunar", "amount": 600}]
    assert link["subscription_period"] == 2_592_000
    assert link["payload"] == "pfa-monthly-v1"
    # The link is the same for everyone: created once, then reused.
    await bot.text(ANA, "/abonament")
    assert len(bot.telegram.of("createInvoiceLink")) == 1


async def test_expired_trial_blocks_new_entries_but_not_the_users_data(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "laptop 4200")
    await bot.text(ANA, "? ceva 10")
    bot.now = NOW + timedelta(days=14, seconds=1)

    response = await bot.text(ANA, "toner 120")
    assert response.action == "payment_required"
    assert bot.telegram.last_text().startswith("Perioada de probă s-a încheiat, așa că nu am trecut")
    assert bot.telegram.last_buttons()[0]["url"] == "https://t.me/$fake-invoice"
    assert (await bot.photo(ANA, b"receipt")).action == "payment_required"
    assert (await bot.tap(ANA, "rc:2:ok")).action == "payment_required"
    assert record_count(bot) == 2
    assert bot.telegram.of("getFile") == []

    assert (await bot.text(ANA, "/registru")).action == "summary"
    assert (await bot.text(ANA, "/export")).action == "export"
    assert (await bot.text(ANA, "/datele_mele")).action == "my_data"
    assert (await bot.text(ANA, "/abonament")).action == "plan_expired"
    assert "nu ai un abonament activ" in bot.telegram.last_text()
    assert (await bot.text(ANA, "/ajutor")).action == "help"
    assert (await bot.text(ANA, "/sterge_cont")).action == "delete_confirm"


async def test_payment_extends_the_plan_and_unblocks_entries(bot: Bot) -> None:
    await bot.onboard(ANA)
    bot.now = NOW + timedelta(days=20)
    response = await bot.pay(ANA)
    assert response.action == "payment_recorded"
    assert aware(user(bot).paid_until) == bot.now + timedelta(days=30)
    assert bot.telegram.last_text() == "Mulțumesc! Abonamentul este activ până la 03.05.2026."
    assert (await bot.text(ANA, "toner 120")).action == "saved"
    assert (await bot.text(ANA, "/abonament")).action == "plan_paid"
    assert "Abonament activ până la 03.05.2026." in bot.telegram.last_text()

    # A second month is added on top of the first, not from today.
    await bot.pay(ANA, charge_id="charge-2")
    assert aware(user(bot).paid_until) == bot.now + timedelta(days=60)
    payments = list(bot.db.scalars(select(PfaPayment).order_by(PfaPayment.period_end)))
    assert [(p.telegram_payment_charge_id, p.stars_amount) for p in payments] == [
        ("charge-1", 600),
        ("charge-2", 600),
    ]


async def test_the_same_payment_delivered_twice_is_recorded_once(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.pay(ANA)
    first_until = user(bot).paid_until
    response = await bot.pay(ANA)  # a new update id carrying the same charge id
    assert response.action == "payment_duplicate"
    assert user(bot).paid_until == first_until
    assert bot.db.scalar(select(func.count()).select_from(PfaPayment)) == 1


async def test_subscription_expiration_date_from_telegram_is_honoured(bot: Bot) -> None:
    await bot.onboard(ANA)
    telegram_end = datetime(2026, 4, 13, 10, 0, 5, tzinfo=UTC)
    await bot.pay(
        ANA,
        subscription_expiration_date=int(telegram_end.timestamp()),
        is_recurring=True,
        is_first_recurring=True,
    )
    assert aware(user(bot).paid_until) == telegram_end


async def test_payment_with_a_foreign_payload_is_ignored(bot: Bot) -> None:
    await bot.onboard(ANA)
    response = await bot.pay(ANA, invoice_payload="someone-else")
    assert response.action == "payment_ignored"
    assert user(bot).paid_until is None


async def test_pre_checkout_is_answered_ok_for_our_invoice_only(bot: Bot) -> None:
    def query(**fields):
        bot.update_id += 1
        return {
            "update_id": bot.update_id,
            "pre_checkout_query": {
                "id": f"pq{bot.update_id}",
                "from": {"id": ANA, "language_code": "ro"},
                "currency": "XTR",
                "total_amount": 600,
                "invoice_payload": "pfa-monthly-v1",
                **fields,
            },
        }

    assert (await bot.send(query())).action == "pre_checkout_ok"
    assert bot.telegram.of("answerPreCheckoutQuery")[-1] == {"id": "pq1", "ok": True, "error": None}
    for wrong in ({"invoice_payload": "other"}, {"currency": "EUR"}, {"total_amount": 1}):
        assert (await bot.send(query(**wrong))).action == "pre_checkout_rejected"
        answer = bot.telegram.of("answerPreCheckoutQuery")[-1]
        assert answer["ok"] is False
        assert answer["error"].startswith("Plata nu a putut fi verificată.")


async def test_plain_invoice_is_sent_when_the_subscription_link_cannot_be_created(bot: Bot) -> None:
    await bot.onboard(ANA)
    bot.telegram.fail.add("createInvoiceLink")
    await bot.text(ANA, "/abonament")
    assert bot.telegram.last_buttons() == []
    (invoice,) = bot.telegram.of("sendInvoice", ANA)
    assert invoice["currency"] == "XTR"
    assert invoice["payload"] == "pfa-monthly-v1"
    assert invoice["prices"] == [{"label": "Abonament lunar", "amount": 600}]
    assert "provider_token" not in invoice  # the client sends an empty provider token for Stars


async def test_optional_payment_link_is_a_second_button(db_session, tmp_path) -> None:
    checkout = StarsCheckout(price_stars=450, payment_link_url="https://pay.example/pfa")
    bot = Bot(db_session, tmp_path / "pfa", checkout=checkout)
    await bot.onboard(ANA, lang="en")
    await bot.text(ANA, "/abonament", lang="en")
    assert bot.telegram.last_buttons() == [
        {"text": "Pay 450 ⭐ a month", "url": "https://t.me/$fake-invoice"},
        {"text": "Another way to pay", "url": "https://pay.example/pfa"},
    ]
