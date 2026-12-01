import re
from pathlib import Path

from loguru import logger
from openpyxl import load_workbook
from pydantic import BaseModel


# Columns of enventa's customer export (Kundenstamm), found by their heading; the first column of a heading counts (the export has
# a second «PLZ» for the post office box).
COLUMNS = {
    "number": "Kunde",
    "company": "Firma 1",
    "company_2": "Firma 2",
    "street": "Strasse",
    "postal_code": "PLZ",
    "city": "Ort",
    "phone": "Telefon",
    "mobile": "Mobil",
    "email": "E-Mail",
    "payment_terms": "Zahlung",
    "sales_rep": "VK (Vertreter)",
    "handler": "Sachbearbeiter",
    "search_name": "Suchname",
    "country": "Land",
}
# enventa writes the payment terms with their key in front ("2-30 Tage netto").
_TERMS_KEY = re.compile(r"^\d+\s*-\s*")
_WORD = re.compile(r"\w+")
MAX_RESULTS = 8


# A customer of bb's customer list (export from enventa). Internal data: the list lives only in the local data/kunden folder.
class Customer(BaseModel):
    number: str
    company: str = ""
    company_2: str = ""
    street: str = ""
    postal_code: str = ""
    city: str = ""
    phone: str = ""
    mobile: str = ""
    email: str = ""
    payment_terms: str = ""
    # VK (Vertreter) as a name, ABW (Sachbearbeiter) as enventa's short sign (e.g. "QX").
    sales_rep: str = ""
    handler: str = ""
    search_name: str = ""
    country: str = ""

    @property
    def postal_city(self) -> str:
        return " ".join(part for part in (self.postal_code, self.city) if part)


class CustomerDirectory:
    """bb's customer list, read from the newest Excel export in a local folder (outside the repository). Read again when the file
    changes, so a new export only has to be put into the folder."""

    def __init__(self, folder: Path):
        self.folder = folder
        self._customers: dict[str, Customer] = {}
        self._read_key: tuple[str, float] | None = None

    def find(self, number: str) -> Customer | None:
        return self._load().get(number.strip()) if number.strip() else None

    # Customers whose number, company, search name, street, place, phone or e-mail contain every word typed; an exact number first,
    # then numbers and companies that start with the text.
    def search(self, query: str, limit: int = MAX_RESULTS) -> list[Customer]:
        words = _WORD.findall(query.casefold())
        if not words:
            return []
        text = query.strip().casefold()
        found = [customer for customer in self._load().values() if all(word in _haystack(customer) for word in words)]
        found.sort(
            key=lambda customer: (
                customer.number != text,
                not customer.number.startswith(text),
                not customer.company.casefold().startswith(text),
                customer.company.casefold(),
            )
        )
        return found[:limit]

    # The people named as VK in the list, for the choices of the header fields.
    def sales_reps(self) -> list[str]:
        return sorted({customer.sales_rep for customer in self._load().values() if customer.sales_rep})

    def _load(self) -> dict[str, Customer]:
        files = sorted(self.folder.glob("*.xlsx"), key=lambda path: path.stat().st_mtime) if self.folder.is_dir() else []
        files = [file for file in files if not file.name.startswith("~$")]
        if not files:
            return {}
        key = (str(files[-1]), files[-1].stat().st_mtime)
        if self._read_key != key:
            self._customers = _read(files[-1])
            self._read_key = key
            logger.info(f"Customer list read: {len(self._customers)} customers from {files[-1].name}")
        return self._customers


def _haystack(customer: Customer) -> str:
    fields = (customer.number, customer.company, customer.company_2, customer.search_name, customer.street, customer.postal_code)
    return " ".join((*fields, customer.city, customer.phone, customer.email)).casefold()


def _read(file: Path) -> dict[str, Customer]:
    workbook = load_workbook(file, read_only=True, data_only=True)
    try:
        rows = list(workbook.worksheets[0].iter_rows(values_only=True))
    finally:
        workbook.close()
    if not rows:
        return {}
    headings = [_text(cell) for cell in rows[0]]
    indexes = {field: headings.index(heading) for field, heading in COLUMNS.items() if heading in headings}
    if "number" not in indexes:
        logger.warning(f"Customer list {file.name} has no column «{COLUMNS['number']}»")
        return {}
    customers = {}
    for row in rows[1:]:
        values = {field: _text(row[index]) if index < len(row) else "" for field, index in indexes.items()}
        if not values["number"]:
            continue
        values["payment_terms"] = _TERMS_KEY.sub("", values.get("payment_terms", ""))
        customers[values["number"]] = Customer(**values)
    return customers


# A cell as text: whole numbers without ".0", and the ="…" text formulas of the export without their wrapper.
def _text(cell: object) -> str:
    if cell is None:
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    text = str(cell).strip()
    if text.startswith('="') and text.endswith('"'):
        text = text[2:-1].strip()
    return text
