import json
from pathlib import Path

from loguru import logger
from openpyxl import load_workbook
from pydantic import BaseModel

from auto_quote.errors import ConflictError, NotFoundError
from auto_quote.utils.ids import generate_id


# Columns of bb's staff list, found by their heading.
CODE_HEADING, FIRST_NAME_HEADING, LAST_NAME_HEADING, AREA_HEADING = "Kürzel", "Vorname", "Nachname", "Bereich"
PHONE_HEADING, EMAIL_HEADING, FUNCTION_HEADING = "Telefon", "E-Mail", "Funktion"

# The graphic designers of the staff list: area or function names graphics (Tim, 10.12.2026); they make the layout proposals.
GRAPHICS_WORDS = ("graphic", "grafik")
# Local files next to the staff list: the short signs of the designers to offer, and who works with which salesperson.
GRAPHICS_FILE = "grafik.json"
ASSIGNMENTS_FILE = "zuteilung.json"
# People added in the admin who are not in the Excel list (yet).
ADDED_FILE = "erfasst.json"


# Who works with a salesperson (VK): order handling (ABW) and graphics, each a name or a short sign of the staff list.
class StaffAssignment(BaseModel):
    vk: str
    abw: str = ""
    grafik: str = ""


class StaffAssignments(BaseModel):
    zuteilungen: list[StaffAssignment] = []


# A person of bb with enventa's short sign (e.g. "QX"), for the header fields VK and ABW. Internal data: the list lives only in the
# local data/mitarbeitende folder.
class StaffMember(BaseModel):
    code: str
    name: str
    area: str = ""
    phone: str = ""
    email: str = ""
    function: str = ""


class AddedStaffMember(StaffMember):
    id: str


class AddedStaff(BaseModel):
    personen: list[AddedStaffMember] = []


# What the admin shows: the people added there, and the areas to choose from.
class StaffOverview(BaseModel):
    added: list[AddedStaffMember]
    areas: list[str]


class StaffDirectory:
    """bb's staff list, read from the newest Excel file in a local folder (outside the repository), again when the file changes.

    People added in the admin are kept in a file of their own, so a new Excel list does not remove them.
    """

    def __init__(self, folder: Path):
        self.folder = folder
        self._staff: list[StaffMember] = []
        self._read_key: tuple[str, float] | None = None

    # The Excel list and the added people; who is in both counts as the Excel list has them.
    def members(self) -> list[StaffMember]:
        listed = self._listed()
        names = {member.name.casefold() for member in listed}
        return [*listed, *(member for member in self._added() if member.name.casefold() not in names)]

    def overview(self) -> StaffOverview:
        areas = {member.area for member in self.members() if member.area}
        return StaffOverview(added=self._added(), areas=sorted(areas, key=str.casefold))

    def add_member(self, person: StaffMember) -> StaffOverview:
        checked = self._checked(person, "")
        self._save_added([*self._added(), AddedStaffMember(id=generate_id(), **checked.model_dump())])
        return self.overview()

    def update_member(self, member_id: str, person: StaffMember) -> StaffOverview:
        added = self._added()
        if all(member.id != member_id for member in added):
            raise NotFoundError("Staff member", member_id)
        checked = self._checked(person, member_id)
        self._save_added([AddedStaffMember(id=member_id, **checked.model_dump()) if member.id == member_id else member for member in added])
        return self.overview()

    def delete_member(self, member_id: str) -> StaffOverview:
        self._save_added([member for member in self._added() if member.id != member_id])
        return self.overview()

    # Name, short sign and area are needed: the area decides whether a person can be chosen as VK or ABW. Nobody twice.
    def _checked(self, person: StaffMember, own_id: str) -> StaffMember:
        person = StaffMember(**{key: " ".join(str(value).split()) for key, value in person.model_dump().items()})
        missing = [label for label, value in (("Name", person.name), ("Kürzel", person.code), ("Bereich", person.area)) if not value]
        if missing:
            raise ConflictError(f"Bitte noch ausfüllen: {', '.join(missing)}")
        others = [*self._listed(), *(member for member in self._added() if member.id != own_id)]
        if any(member.name.casefold() == person.name.casefold() for member in others):
            raise ConflictError(f"{person.name} ist schon in der Liste")
        same_code = next((member for member in others if member.code.casefold() == person.code.casefold()), None)
        if same_code is not None:
            raise ConflictError(f"Das Kürzel {person.code} hat schon {same_code.name}")
        return person

    def _added(self) -> list[AddedStaffMember]:
        file = self.folder / ADDED_FILE
        if not file.is_file():
            return []
        try:
            return AddedStaff.model_validate_json(file.read_text(encoding="utf-8")).personen
        except ValueError as e:
            logger.warning(f"{file.name} could not be read: {e}")
            return []

    def _save_added(self, people: list[AddedStaffMember]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / ADDED_FILE).write_text(AddedStaff(personen=people).model_dump_json(indent=2), encoding="utf-8")

    def _listed(self) -> list[StaffMember]:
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

    # The VK is mandatory and has to be a person of the list (Tim, 15.12.2026): the customer list also has house accounts there, which
    # are no contact for the customer. Without a staff list nothing is checked.
    def lacks_sales_rep(self, name: str) -> bool:
        return bool(self.members()) and self.member(name) is None

    # The order handler (ABW) who works with the salesperson; None while the assignments do not say.
    def handler_for(self, sales_rep: str) -> StaffMember | None:
        assignment = self._assignment(sales_rep)
        return self._find(assignment.abw) if assignment is not None else None

    # The graphic designer who works with the salesperson; without an assignment the first of graphic_designers().
    def designer_for(self, sales_rep: str) -> StaffMember | None:
        assignment = self._assignment(sales_rep)
        designer = self._find(assignment.grafik) if assignment is not None else None
        return designer or next(iter(self.graphic_designers()), None)

    # The salespeople and the order handlers the assignments name, whatever their area: the head of a team can work as either too.
    def assigned_people(self) -> tuple[set[str], set[str]]:
        assignments = self._assignments()
        sales_reps = {member.name for assignment in assignments if (member := self._find(assignment.vk)) is not None}
        handlers = {member.name for assignment in assignments if (member := self._find(assignment.abw)) is not None}
        return sales_reps, handlers

    # Everyone of the graphics team, or only the short signs a local file lists (grafik.json: {"kuerzel": [...]}).
    def graphic_designers(self) -> list[StaffMember]:
        members = self.members()
        chosen = self._chosen_designers()
        if chosen:
            order = {code: index for index, code in enumerate(chosen)}
            return sorted((member for member in members if member.code in order and member.email), key=lambda member: order[member.code])
        return [
            member
            for member in members
            if member.email and any(word in f"{member.area} {member.function}".casefold() for word in GRAPHICS_WORDS)
        ]

    def _chosen_designers(self) -> list[str]:
        file = self.folder / GRAPHICS_FILE
        if not file.is_file():
            return []
        try:
            return [str(code) for code in json.loads(file.read_text(encoding="utf-8")).get("kuerzel", [])]
        except (ValueError, AttributeError) as e:
            logger.warning(f"{file.name} could not be read: {e}")
            return []

    def _assignment(self, sales_rep: str) -> StaffAssignment | None:
        person = self.member(sales_rep)
        if person is None:
            return None
        return next((assignment for assignment in self._assignments() if self._find(assignment.vk) == person), None)

    # Read on every call, so a changed file counts at once.
    def _assignments(self) -> list[StaffAssignment]:
        file = self.folder / ASSIGNMENTS_FILE
        if not file.is_file():
            return []
        try:
            return StaffAssignments.model_validate_json(file.read_text(encoding="utf-8")).zuteilungen
        except ValueError as e:
            logger.warning(f"{file.name} could not be read: {e}")
            return []

    # A person by name or short sign. A sign two people share fits nobody: the file has to give the name then.
    def _find(self, entry: str) -> StaffMember | None:
        if not entry.strip():
            return None
        by_code = [member for member in self.members() if member.code and member.code.casefold() == entry.strip().casefold()]
        found = self.member(entry) or (by_code[0] if len(by_code) == 1 else None)
        if found is None:
            logger.warning(f"{ASSIGNMENTS_FILE}: «{entry}» is not one person of the staff list, please use the full name")
        return found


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
