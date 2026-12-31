"""Receipt files on disk, one folder per user, each file named by a random id."""

import hashlib
import shutil
from pathlib import Path
from uuid import UUID, uuid4

_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "application/pdf": ".pdf",
}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class DocumentStorage:
    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)

    def save(self, user_id: UUID, data: bytes, mime: str) -> str:
        """Write the bytes and return the path relative to the storage folder."""
        relative = Path(user_id.hex) / f"{uuid4().hex}{_EXTENSIONS.get(mime, '.bin')}"
        target = self.base_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return relative.as_posix()

    def _resolve(self, stored_path: str) -> Path | None:
        base = self.base_dir.resolve()
        target = (base / stored_path).resolve()
        return target if target.is_relative_to(base) and target != base else None

    def delete(self, stored_path: str) -> None:
        target = self._resolve(stored_path)
        if target is not None:
            target.unlink(missing_ok=True)

    def delete_user(self, user_id: UUID) -> None:
        """Remove the user's whole folder (also catches files no row points to)."""
        shutil.rmtree(self.base_dir / user_id.hex, ignore_errors=True)
