from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.pfa_document import PfaDocument
from app.models.pfa_payment import PfaPayment
from app.models.pfa_record import PfaRecord
from app.models.pfa_user import PfaUser


class PfaUserRepository:
    """Users of the public bot. Nothing here commits; the bot service owns the transaction."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_chat_id(self, chat_id: int) -> PfaUser | None:
        return self.db.scalar(select(PfaUser).where(PfaUser.telegram_chat_id == chat_id))

    def create(
        self,
        chat_id: int,
        language: str,
        display_name: str | None,
        trial_started_at: datetime,
        trial_ends_at: datetime,
        country: str = "RO",
        onboarding_state: str = "regime",
    ) -> PfaUser:
        user = PfaUser(
            telegram_chat_id=chat_id,
            language=language,
            display_name=display_name,
            country=country,
            onboarding_state=onboarding_state,
            trial_started_at=trial_started_at,
            trial_ends_at=trial_ends_at,
            created_at=trial_started_at,
        )
        self.db.add(user)
        self.db.flush()
        return user

    def delete_account(self, user_id: UUID) -> None:
        """Remove every row that belongs to this user, and the user itself."""
        self.db.flush()
        self.db.execute(delete(PfaRecord).where(PfaRecord.user_id == user_id))
        self.db.execute(delete(PfaDocument).where(PfaDocument.user_id == user_id))
        self.db.execute(delete(PfaPayment).where(PfaPayment.user_id == user_id))
        self.db.execute(delete(PfaUser).where(PfaUser.id == user_id))
        self.db.expire_all()
