from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.pfa_telegram_update import PfaTelegramUpdate


class PfaUpdateRepository:
    """Idempotency for the public bot's webhook; separate from the private tracker's table."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def claim(self, update_id: int) -> bool:
        self.db.add(PfaTelegramUpdate(update_id=update_id))
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            return False
        return True

    def release(self, update_id: int) -> None:
        """Forget a claimed update so a Telegram retry is processed again."""
        self.db.rollback()
        self.db.execute(delete(PfaTelegramUpdate).where(PfaTelegramUpdate.update_id == update_id))
        self.db.commit()
