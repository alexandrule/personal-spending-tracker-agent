from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.telegram_update import TelegramUpdate


class TelegramUpdateRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def claim(self, update_id: int, chat_id: int | str | None = None, message_text: str | None = None) -> bool:
        update = TelegramUpdate(
            update_id=update_id,
            chat_id=str(chat_id) if chat_id is not None else None,
            message_text=message_text,
        )
        self.db.add(update)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True

    def release(self, update_id: int) -> None:
        """Forget a claimed update so a Telegram retry is processed again."""
        self.db.rollback()
        self.db.execute(delete(TelegramUpdate).where(TelegramUpdate.update_id == update_id))
        self.db.commit()
