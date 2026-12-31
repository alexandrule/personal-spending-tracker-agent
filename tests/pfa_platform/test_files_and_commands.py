import json
from pathlib import Path

from sqlalchemy import func, select

from app.models.pfa_document import PfaDocument
from app.models.pfa_payment import PfaPayment
from app.models.pfa_record import PfaRecord
from app.models.pfa_telegram_update import PfaTelegramUpdate
from app.models.pfa_user import PfaUser
from app.services.pfa.bot_service import PfaBotConfig
from app.services.pfa.storage import sha256_hex
from tests.pfa_platform.conftest import Bot

ANA, BOB = 1001, 2002
RECEIPT = b"\xff\xd8 jpeg bytes of a receipt"


def count(bot: Bot, model) -> int:
    return bot.db.scalar(select(func.count()).select_from(model))


def assumed(count: int) -> str:
    """The line /registru adds while some records still have an assumed payment method."""
    return (
        f"\n\nÎnregistrări cu plata „bancă” presupusă: {count}. "
        "Corectează cu /plata N numerar."
    )


def stored_files(bot: Bot) -> list[Path]:
    base = bot.storage.base_dir
    return sorted(p for p in base.rglob("*") if p.is_file()) if base.exists() else []


async def test_photo_is_stored_read_and_filed(bot: Bot) -> None:
    await bot.onboard(ANA)
    response = await bot.photo(ANA, RECEIPT)
    assert response.action == "saved"
    assert bot.telegram.of("getFile")[-1]["file_id"] == "photo1"  # the largest size
    assert bot.telegram.last_text() == (
        "Trecut în registru: 45,50 lei · echipamente · deductibil integral · bon 77 · "
        "10.03.2026 · nr. 1\n   Temei: art. test alin. (4) [C1]"
        "\nPlată: bancă (presupus). Dacă ai plătit cash, răspunde „numerar”."
    )
    document = bot.db.scalar(select(PfaDocument))
    assert (document.sha256, document.mime, document.size) == (
        sha256_hex(RECEIPT),
        "image/jpeg",
        len(RECEIPT),
    )
    (stored,) = stored_files(bot)
    assert stored.read_bytes() == RECEIPT
    assert stored == bot.storage.base_dir / document.stored_path
    assert "photo1" not in stored.name  # named by a random id, not by anything from Telegram
    record = bot.db.scalar(select(PfaRecord))
    assert (record.source, record.document_id) == ("photo", document.id)


async def test_the_same_file_twice_is_refused_with_a_friendly_note(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.photo(ANA, RECEIPT)
    response = await bot.photo(ANA, RECEIPT, file_id="photo2")
    assert response.action == "file_duplicate"
    assert bot.telegram.last_text() == (
        "Am primit deja documentul acesta, așa că nu l-am mai trecut o dată."
    )
    assert count(bot, PfaRecord) == 1
    assert len(stored_files(bot)) == 1
    # Another user may send the very same bytes.
    await bot.onboard(BOB)
    assert (await bot.photo(BOB, RECEIPT, file_id="photo3")).action == "saved"
    assert count(bot, PfaDocument) == 2


async def test_pdf_document_is_accepted_and_other_types_refused(bot: Bot) -> None:
    await bot.onboard(ANA)
    assert (await bot.document(ANA, b"%PDF-1.7 invoice", "application/pdf")).action == "saved"
    assert bot.db.scalar(select(PfaRecord)).source == "file"
    assert stored_files(bot)[0].suffix == ".pdf"
    response = await bot.document(ANA, b"PK zip", "application/zip", file_id="doc2")
    assert response.action == "file_type"
    assert bot.telegram.last_text() == "Pot citi doar poze și PDF-uri."
    assert count(bot, PfaDocument) == 1


async def test_file_over_the_size_limit_is_refused_without_downloading(
    db_session, tmp_path
) -> None:
    bot = Bot(db_session, tmp_path / "pfa", config=PfaBotConfig(max_file_bytes=1024 * 1024))
    await bot.onboard(ANA)
    response = await bot.photo(ANA, b"x" * (1024 * 1024 + 1))
    assert response.action == "file_too_big"
    assert "maximum 1 MB" in bot.telegram.last_text()
    assert bot.telegram.of("getFile") == []
    assert stored_files(bot) == []


async def test_unreadable_photo_is_not_kept_so_it_can_be_sent_again(bot: Bot) -> None:
    await bot.onboard(ANA)
    response = await bot.photo(ANA, b"blank page")
    assert response.action == "file_unreadable"
    assert "N-am reușit să citesc documentul" in bot.telegram.last_text()
    assert count(bot, PfaDocument) == 0
    assert stored_files(bot) == []
    assert (await bot.photo(ANA, b"blank page", file_id="again")).action == "file_unreadable"


async def test_undoing_a_photo_record_forgets_the_file(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.photo(ANA, RECEIPT)
    await bot.text(ANA, "/anuleaza")
    assert count(bot, PfaDocument) == 0
    assert stored_files(bot) == []
    assert (await bot.photo(ANA, RECEIPT, file_id="again")).action == "saved"


async def test_help_in_both_languages(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "/ajutor")
    assert "/registru – rezumatul anului" in bot.telegram.last_text()
    await bot.text(ANA, "/help@SomePfaBot")
    assert "/sterge_cont – șterge contul" in bot.telegram.last_text()
    await bot.onboard(BOB, lang="en")
    await bot.text(BOB, "/help", lang="en")
    assert "/export – the registers as Excel and PDF" in bot.telegram.last_text(BOB)


async def test_limba_switches_language(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "/limba")
    assert bot.telegram.last_text() == "We'll talk in English."
    await bot.text(ANA, "laptop 4200")
    assert bot.telegram.last_text().startswith("Filed: 4,200.00 RON")
    await bot.text(ANA, "/limba ro")
    assert bot.telegram.last_text() == "Vorbim în română."
    assert bot.db.scalar(select(PfaUser)).language == "ro"


async def test_registru_shows_the_core_summary_for_the_year(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "laptop 4200")
    await bot.text(ANA, "? ceva 10")  # pending: not in the books
    await bot.text(ANA, "/registru")
    assert bot.telegram.last_text() == (
        "SUMMARY ro 2026 ids=['1']"
        + assumed(1)
    )
    await bot.text(ANA, "/registru 2025")
    assert bot.telegram.last_text() == "SUMMARY ro 2025 ids=[]"
    await bot.text(ANA, "/registru anul trecut")
    assert bot.telegram.last_text() == "Scrie anul cu patru cifre, de exemplu: /registru 2025"


async def test_export_sends_excel_and_pdf_built_by_the_core(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "laptop 4200; toner 120")
    response = await bot.text(ANA, "/export")
    assert response.action == "export"
    xlsx, pdf = bot.telegram.of("sendDocument")
    assert (xlsx["filename"], xlsx["data"]) == ("registre-2026.xlsx", b"XLSX Ana Pop ['1', '2']")
    assert (pdf["filename"], pdf["data"]) == ("registre-2026.pdf", b"PDF Ana Pop ['1', '2']")
    assert pdf["mime"] == "application/pdf"
    await bot.text(ANA, "/export 2024")
    assert bot.telegram.last_text() == "Nu ai nicio înregistrare în 2024."
    assert len(bot.telegram.of("sendDocument")) == 2


async def test_anuleaza_and_undo_remove_the_last_record(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "/anuleaza")
    assert bot.telegram.last_text() == "Nu ai nimic de anulat."
    await bot.text(ANA, "laptop 4200; toner 120")
    await bot.text(ANA, "/anuleaza")
    assert bot.telegram.last_text() == "Am șters nr. 2: nr. 2 · 120,00 lei · toner."
    await bot.text(ANA, "/undo")
    assert "nr. 1" in bot.telegram.last_text()
    statuses = list(bot.db.scalars(select(PfaRecord.status)))
    assert statuses == ["deleted", "deleted"]
    await bot.text(ANA, "/registru")
    assert bot.telegram.last_text() == "SUMMARY ro 2026 ids=[]"


async def test_sterge_removes_record_number_n(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "laptop 4200; toner 120; hartie 45")
    await bot.text(ANA, "/sterge 2")
    assert bot.telegram.last_text().startswith("Am șters nr. 2")
    await bot.text(ANA, "/registru")
    assert bot.telegram.last_text() == (
        "SUMMARY ro 2026 ids=['1', '3']"
        + assumed(2)
    )
    await bot.text(ANA, "/sterge 2")
    assert bot.telegram.last_text() == "Nu ai nicio înregistrare cu nr. 2."
    await bot.text(ANA, "/sterge")
    assert bot.telegram.last_text() == "Scrie numărul înregistrării, de exemplu: /sterge 7"
    # Numbers are never reused.
    await bot.text(ANA, "mouse 80")
    assert bot.telegram.last_text().splitlines()[0].endswith("nr. 4")


async def test_datele_mele_sends_everything_as_json(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "laptop 4200 factura 1234")
    await bot.photo(ANA, RECEIPT)
    await bot.pay(ANA)
    await bot.text(ANA, "/datele_mele")
    sent = bot.telegram.of("sendDocument")[-1]
    assert sent["filename"] == "datele-mele.json"
    data = json.loads(sent["data"])
    assert data["user"]["telegram_chat_id"] == ANA
    assert data["user"]["regime"] == "sistem_real"
    assert [r["amount"] for r in data["records"]] == ["4200.00", "45.50"]
    assert data["records"][0]["raw_text"] == "laptop 4200 factura 1234"
    assert data["documents"][0]["sha256"] == sha256_hex(RECEIPT)
    assert data["payments"][0]["telegram_payment_charge_id"] == "charge-1"


async def test_unknown_command(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.text(ANA, "/ceva")
    assert bot.telegram.last_text() == "Nu cunosc comanda asta. Vezi /ajutor."


async def test_sterge_cont_asks_first_and_then_deletes_rows_and_files(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.onboard(BOB)
    await bot.text(ANA, "laptop 4200")
    await bot.photo(ANA, RECEIPT)
    await bot.pay(ANA)
    await bot.photo(BOB, RECEIPT, file_id="bob-photo")

    await bot.text(ANA, "/sterge_cont")
    assert "Șterg definitiv contul" in bot.telegram.last_text(ANA)
    assert [b["callback_data"] for b in bot.telegram.last_buttons(ANA)] == ["del:yes", "del:no"]
    await bot.tap(ANA, "del:no")
    assert bot.telegram.last_text(ANA) == "Nu am șters nimic."
    assert count(bot, PfaUser) == 2

    await bot.tap(ANA, "del:yes")
    assert bot.telegram.last_text(ANA).startswith("Contul și toate datele tale au fost șterse.")
    ana_id_left = bot.db.scalar(select(PfaUser.telegram_chat_id))
    assert ana_id_left == BOB and count(bot, PfaUser) == 1
    # Only Bob's rows and Bob's file are left.
    bob = bot.db.scalar(select(PfaUser))
    assert set(bot.db.scalars(select(PfaRecord.user_id))) == {bob.id}
    assert set(bot.db.scalars(select(PfaDocument.user_id))) == {bob.id}
    assert count(bot, PfaPayment) == 0
    (left,) = stored_files(bot)
    assert left.parent.name == bob.id.hex
    # Update ids kept for idempotency carry no chat id and no text.
    assert {c.name for c in PfaTelegramUpdate.__table__.columns} == {"id", "update_id", "processed_at"}

    # Coming back starts from zero.
    await bot.text(ANA, "/registru")
    assert "1/3" in bot.telegram.last_text(ANA)


async def test_user_a_cannot_see_export_undo_or_delete_user_b_data(bot: Bot) -> None:
    await bot.onboard(ANA)
    await bot.onboard(BOB)
    await bot.text(ANA, "laptop 4200; toner 120")
    await bot.text(BOB, "? secret 999")  # Bob's nr. 1 is pending
    await bot.text(BOB, "birou 700")  # Bob's nr. 2

    # See
    await bot.text(BOB, "/registru")
    assert bot.telegram.last_text(BOB) == (
        "SUMMARY ro 2026 ids=['2']"
        + assumed(1)
    )
    await bot.text(ANA, "/registru")
    assert bot.telegram.last_text(ANA) == (
        "SUMMARY ro 2026 ids=['1', '2']"
        + assumed(2)
    )
    # Export
    await bot.text(BOB, "/export")
    bob_files = bot.telegram.of("sendDocument", BOB)
    assert [f["data"] for f in bob_files] == [b"XLSX Ana Pop ['2']", b"PDF Ana Pop ['2']"]
    await bot.text(BOB, "/datele_mele")
    bob_data = json.loads(bot.telegram.of("sendDocument", BOB)[-1]["data"])
    assert [r["description"] for r in bob_data["records"]] == ["secret", "birou"]
    assert "laptop" not in json.dumps(bob_data)
    # Undo and delete: Bob's commands only ever touch Bob's records.
    await bot.text(BOB, "/sterge 2")
    await bot.text(BOB, "/anuleaza")
    await bot.text(BOB, "/anuleaza")
    assert bot.telegram.last_text(BOB) == "Nu ai nimic de anulat."
    ana = bot.db.scalar(select(PfaUser).where(PfaUser.telegram_chat_id == ANA))
    ana_statuses = list(
        bot.db.scalars(select(PfaRecord.status).where(PfaRecord.user_id == ana.id))
    )
    assert ana_statuses == ["active", "active"]
    # A forged button for a record number Ana has, sent from a chat with no such pending record.
    await bot.text(ANA, "? ceva 10")  # Ana's nr. 3 is pending
    await bot.tap(BOB, "rc:3:ok")
    await bot.tap(BOB, "rc:3:no")
    ana_third = bot.db.scalar(
        select(PfaRecord).where(PfaRecord.user_id == ana.id, PfaRecord.seq == 3)
    )
    assert ana_third.status == "pending"
    # Nothing of Ana's was ever sent to Bob.
    assert all("laptop" not in text and "4.200" not in text for text in bot.telegram.texts(BOB))
