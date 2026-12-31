from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.pfa_document import PfaDocument


class PfaDocumentRepository:
    """Stored receipt files of ONE user. Every method takes the user id."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def find_by_sha256(self, user_id: UUID, sha256: str) -> PfaDocument | None:
        return self.db.scalar(
            select(PfaDocument).where(PfaDocument.user_id == user_id, PfaDocument.sha256 == sha256)
        )

    def add(self, user_id: UUID, sha256: str, mime: str, size: int, stored_path: str) -> PfaDocument:
        document = PfaDocument(
            user_id=user_id, sha256=sha256, mime=mime, size=size, stored_path=stored_path
        )
        self.db.add(document)
        self.db.flush()
        return document

    def remove(self, user_id: UUID, document: PfaDocument) -> None:
        if document.user_id == user_id:
            self.db.delete(document)
            self.db.flush()

    def list_all(self, user_id: UUID) -> list[PfaDocument]:
        return list(
            self.db.scalars(
                select(PfaDocument)
                .where(PfaDocument.user_id == user_id)
                .order_by(PfaDocument.created_at)
            )
        )
