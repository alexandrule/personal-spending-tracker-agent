from typing import Any
from uuid import UUID

from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from app.models.pfa_record import PfaRecord


class PfaRecordRepository:
    """Records of ONE user. Every method takes the user id; none reads across users."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, user_id: UUID, **fields: Any) -> PfaRecord:
        last = self.db.scalar(select(func.max(PfaRecord.seq)).where(PfaRecord.user_id == user_id))
        record = PfaRecord(user_id=user_id, seq=(last or 0) + 1, **fields)
        self.db.add(record)
        self.db.flush()
        return record

    def get_by_seq(self, user_id: UUID, seq: int) -> PfaRecord | None:
        return self.db.scalar(
            select(PfaRecord).where(PfaRecord.user_id == user_id, PfaRecord.seq == seq)
        )

    def list_active(self, user_id: UUID, year: int | None = None) -> list[PfaRecord]:
        query = select(PfaRecord).where(
            PfaRecord.user_id == user_id, PfaRecord.status == "active"
        )
        if year is not None:
            query = query.where(extract("year", PfaRecord.date) == year)
        return list(self.db.scalars(query.order_by(PfaRecord.date, PfaRecord.seq)))

    def count_payment_assumed(self, user_id: UUID, year: int) -> int:
        """Active records of the year whose payment method (bank) was only assumed."""
        return (
            self.db.scalar(
                select(func.count())
                .select_from(PfaRecord)
                .where(
                    PfaRecord.user_id == user_id,
                    PfaRecord.status == "active",
                    PfaRecord.payment_assumed.is_(True),
                    extract("year", PfaRecord.date) == year,
                )
            )
            or 0
        )

    def list_all(self, user_id: UUID) -> list[PfaRecord]:
        return list(
            self.db.scalars(
                select(PfaRecord).where(PfaRecord.user_id == user_id).order_by(PfaRecord.seq)
            )
        )

    def last_live(self, user_id: UUID) -> PfaRecord | None:
        """The user's most recent record that is not deleted (active or pending)."""
        return self.db.scalar(
            select(PfaRecord)
            .where(PfaRecord.user_id == user_id, PfaRecord.status != "deleted")
            .order_by(PfaRecord.seq.desc())
            .limit(1)
        )

    def list_pending(self, user_id: UUID) -> list[PfaRecord]:
        return list(
            self.db.scalars(
                select(PfaRecord)
                .where(PfaRecord.user_id == user_id, PfaRecord.status == "pending")
                .order_by(PfaRecord.seq)
            )
        )

    def count_for_document(self, user_id: UUID, document_id: UUID) -> int:
        return (
            self.db.scalar(
                select(func.count())
                .select_from(PfaRecord)
                .where(PfaRecord.user_id == user_id, PfaRecord.document_id == document_id)
            )
            or 0
        )
