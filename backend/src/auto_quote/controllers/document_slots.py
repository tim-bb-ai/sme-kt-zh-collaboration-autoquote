import shutil
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from auto_quote.errors import ConflictError, NotFoundError
from auto_quote.extensions import Extensions


# The documents the tool reads (lists, tables, Excel files) that a company replaces now and then in the admin area. Which documents
# there are, and their names, are the company's own: they live only in the local data/dokumente.json (git-ignored). A replaced file
# is kept in data/archiv/<id>/, so an older version can be taken back.


class DocumentSlot(BaseModel):
    id: str
    label: str
    # Path of the file, relative to the data folder (or absolute).
    path: str
    # Allowed file endings, e.g. [".xlsx"]; empty: any.
    accept: list[str] = []
    note: str = ""


class DocumentSlots(BaseModel):
    documents: list[DocumentSlot] = []


class ArchivedVersion(BaseModel):
    name: str
    archived_at: str
    size: int


class DocumentSlotStatus(BaseModel):
    id: str
    label: str
    file_name: str
    accept: list[str]
    note: str
    exists: bool
    size: int = 0
    modified_at: str = ""
    archive: list[ArchivedVersion] = []


TIME_FORMAT = "%Y%m%d-%H%M%S"


class DocumentSlotController:
    def __init__(self, data_folder: Path, config_file: Path, archive_folder: Path, extensions: Extensions | None = None):
        self.data_folder = data_folder
        self.config_file = config_file
        self.archive_folder = archive_folder
        self.extensions = extensions or Extensions()

    # Read on every request, so a changed list shows without restarting the app.
    def _slots(self) -> list[DocumentSlot]:
        if not self.config_file.is_file():
            return []
        return DocumentSlots.model_validate_json(self.config_file.read_text(encoding="utf-8")).documents

    def _slot(self, document_id: str) -> DocumentSlot:
        slot = next((slot for slot in self._slots() if slot.id == document_id), None)
        if slot is None:
            raise NotFoundError(f"Dokument {document_id} nicht gefunden")
        return slot

    def _path(self, slot: DocumentSlot) -> Path:
        path = Path(slot.path)
        return path if path.is_absolute() else self.data_folder / path

    def _archive(self, slot: DocumentSlot) -> Path:
        return self.archive_folder / slot.id

    def list(self) -> list[DocumentSlotStatus]:
        return [self.status(slot.id) for slot in self._slots()]

    def status(self, document_id: str) -> DocumentSlotStatus:
        slot = self._slot(document_id)
        path = self._path(slot)
        archive = self._archive(slot)
        versions = sorted(archive.iterdir(), reverse=True) if archive.is_dir() else []
        status = DocumentSlotStatus(
            id=slot.id,
            label=slot.label,
            file_name=path.name,
            accept=slot.accept,
            note=slot.note,
            exists=path.is_file(),
            archive=[
                ArchivedVersion(name=version.name, archived_at=_archived_at(version.name), size=version.stat().st_size)
                for version in versions
                if version.is_file()
            ],
        )
        if path.is_file():
            stat = path.stat()
            status.size = stat.st_size
            status.modified_at = datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")
        return status

    def file(self, document_id: str) -> Path:
        path = self._path(self._slot(document_id))
        if not path.is_file():
            raise NotFoundError("Datei fehlt")
        return path

    # The new file replaces the current one, which goes to the archive first; then the extensions hear of it.
    def replace(self, document_id: str, file_name: str, content: bytes) -> DocumentSlotStatus:
        slot = self._slot(document_id)
        ending = Path(file_name).suffix.casefold()
        if slot.accept and ending not in [accept.casefold() for accept in slot.accept]:
            raise ConflictError(f"Erwartet: {', '.join(slot.accept)}")
        if not content:
            raise ConflictError("Leere Datei")
        path = self._path(slot)
        self._keep(slot, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        self.extensions.document_replaced(slot.id, path)
        return self.status(slot.id)

    # Takes an archived version back; the current file goes to the archive as well.
    def restore(self, document_id: str, version: str) -> DocumentSlotStatus:
        slot = self._slot(document_id)
        source = self._archive(slot) / Path(version).name
        if not source.is_file():
            raise NotFoundError("Version nicht gefunden")
        content = source.read_bytes()
        path = self._path(slot)
        self._keep(slot, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        self.extensions.document_replaced(slot.id, path)
        return self.status(slot.id)

    def _keep(self, slot: DocumentSlot, path: Path) -> None:
        if not path.is_file():
            return
        archive = self._archive(slot)
        archive.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime(TIME_FORMAT)
        target = archive / f"{stamp}_{path.name}"
        if not target.exists():
            shutil.copy2(path, target)


def _archived_at(name: str) -> str:
    stamp = name.split("_", 1)[0]
    try:
        return datetime.strptime(stamp, TIME_FORMAT).isoformat(timespec="seconds")
    except ValueError:
        return ""
