from pathlib import Path

from loguru import logger
from openpyxl import load_workbook
from pydantic import BaseModel


# Columns of bb's staff list, found by their heading.
CODE_HEADING, FIRST_NAME_HEADING, LAST_NAME_HEADING, AREA_HEADING = "Kürzel", "Vorname", "Nachname", "Bereich"
PHONE_HEADING, EMAIL_HEADING, FUNCTION_HEADING = "Telefon", "E-Mail", "Funktion"


# A person of bb with enventa's short sign (e.g. "QX"), for the header fields VK and ABW. Internal data: the list lives only in the
# local data/mitarbeitende folder.
class StaffMember(BaseModel):
    code: str
    name: str
    area: str = ""
    phone: str = ""
    email: str = ""
    function: str = ""


class StaffDirectory:
    """bb's staff list, read from the newest Excel file in a local folder (outside the repository), again when the file changes."""

    def __init__(self, folder: Path):
        self.folder = folder
        self._staff: list[StaffMember] = []
        self._read_key: tuple[str, float] | None = None

    def members(self) -> list[StaffMember]:
        files = sorted(self.folder.glob("*.xlsx"), key=lambda path: path.stat().st_mtime) if self.folder.is_dir() else []
        files = [file for file in files if not file.name.startswith("~$")]
        if not files:
            return []
        key = (str(files[-1]), files[-1].stat().st_mtime)
        if self._read_key != key:
            self._staff = _read(files[-1])
            self._read_key = key
            logger.info(f"Staff list read: {len(self._staff)} people from {files[-1].name}")
        return self._staff

    # Name, phone and email of a person, for «Kundenbetreuung» on the quote; only the name when the list does not know them.
    def contact_lines(self, name: str) -> list[str]:
        member = self.member(name)
        if member is None:
            return [name.strip()] if name.strip() else []
        return [line for line in (member.name, member.phone, member.email) if line]

    def member(self, name: str) -> StaffMember | None:
        return next((member for member in self.members() if member.name.casefold() == name.strip().casefold()), None)


def _read(file: Path) -> list[StaffMember]:
    workbook = load_workbook(file, read_only=True, data_only=True)
    try:
        rows = list(workbook.worksheets[0].iter_rows(values_only=True))
    finally:
        workbook.close()
    if not rows:
        return []
    headings = [str(cell or "").strip() for cell in rows[0]]
    if FIRST_NAME_HEADING not in headings or LAST_NAME_HEADING not in headings:
        logger.warning(f"Staff list {file.name} has no columns «{FIRST_NAME_HEADING}» and «{LAST_NAME_HEADING}»")
        return []

    def value(row: tuple, heading: str) -> str:
        index = headings.index(heading) if heading in headings else None
        return str(row[index] or "").strip() if index is not None and index < len(row) else ""

    staff = []
    for row in rows[1:]:
        name = " ".join(part for part in (value(row, FIRST_NAME_HEADING), value(row, LAST_NAME_HEADING)) if part)
        if name:
            staff.append(
                StaffMember(
                    code=value(row, CODE_HEADING),
                    name=name,
                    area=value(row, AREA_HEADING),
                    phone=value(row, PHONE_HEADING),
                    email=value(row, EMAIL_HEADING),
                    function=value(row, FUNCTION_HEADING),
                )
            )
    return staff
