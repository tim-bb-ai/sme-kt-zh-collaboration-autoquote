import json
import re
from pathlib import Path

from loguru import logger
from openpyxl import load_workbook
from pydantic import BaseModel

from auto_quote.controllers.supplier_directory import DEFAULT_CURRENCY_CODES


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
    "language": "Sprache",
    "currency": "Währung",
}
# enventa writes the language as a code: 1 Deutsch, 2 Englisch, 3 Französisch, the order of its selection list; enventa has no
# Italian (Tim, 02.12.2026, checked against the countries of bb's suppliers). A local file next to the export may add or change codes,
# e.g. {"4": "it"}; written languages ("Deutsch", "EN", "français", …) are recognised as well.
DEFAULT_LANGUAGE_CODES = {"1": "de", "2": "en", "3": "fr"}
LANGUAGE_CODES_FILE = "sprachcodes.json"
LANGUAGE_NAMES = {
    "de": ("de", "d", "deutsch", "german", "allemand", "tedesco"),
    "en": ("en", "e", "englisch", "english", "anglais", "inglese"),
    "fr": ("fr", "f", "französisch", "franzoesisch", "french", "français", "francais", "francese"),
    "it": ("it", "i", "italienisch", "italian", "italien", "italiano"),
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
    # Language of the customer's documents as the quote's language code (de, en, fr, it); empty when the list does not say.
    language: str = ""
    # Currency of the customer (CHF, EUR, USD, GBP; enventa's codes as in the supplier list); empty when the list does not say.
    currency: str = ""

    @property
    def postal_city(self) -> str:
        return " ".join(part for part in (self.postal_code, self.city) if part)


class CustomerDirectory:
    """bb's customer list, read from the newest Excel export in a local folder (outside the repository). Read again when the file
    changes, so a new export only has to be put into the folder."""

    def __init__(self, folder: Path):
        self.folder = folder
        self._customers: dict[str, Customer] = {}
        self._read_key: tuple[str, float, float] | None = None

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

    # The customer of a request: the only one whose e-mail is the sender's, else the only one with the sender's mail domain (not for
    # free-mail domains), else the only one whose company is the request's; None when none or several fit.
    def match(self, email: str, company: str = "") -> Customer | None:
        customers = list(self._load().values())
        address = email.strip().casefold()
        domain = address.rpartition("@")[2]
        candidates = [
            [customer for customer in customers if address and address in _addresses(customer)],
            [customer for customer in customers if domain and domain not in FREE_MAIL_DOMAINS and domain in _domains(customer)],
            [customer for customer in customers if company.strip() and company.strip().casefold() in _companies(customer)],
        ]
        return next((found[0] for found in candidates if len(found) == 1), None)

    def _load(self) -> dict[str, Customer]:
        files = sorted(self.folder.glob("*.xlsx"), key=lambda path: path.stat().st_mtime) if self.folder.is_dir() else []
        files = [file for file in files if not file.name.startswith("~$")]
        if not files:
            return {}
        codes_file = self.folder / LANGUAGE_CODES_FILE
        key = (str(files[-1]), files[-1].stat().st_mtime, codes_file.stat().st_mtime if codes_file.is_file() else 0.0)
        if self._read_key != key:
            self._customers = _read(files[-1], _language_codes(codes_file))
            self._read_key = key
            logger.info(f"Customer list read: {len(self._customers)} customers from {files[-1].name}")
        return self._customers


# Mail domains of free-mail providers: many customers share them, so they do not tell which customer wrote.
FREE_MAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "hotmail.ch",
    "live.com",
    "msn.com",
    "yahoo.com",
    "yahoo.de",
    "icloud.com",
    "me.com",
    "gmx.ch",
    "gmx.net",
    "gmx.de",
    "bluewin.ch",
    "sunrise.ch",
    "hispeed.ch",
    "web.de",
    "t-online.de",
    "proton.me",
    "protonmail.com",
}
_ADDRESS = re.compile(r"[\w.+-]+@[\w.-]+")


# Whether the customer list knows the address or its mail domain (not a free-mail one) for this customer.
def is_customer_address(customer: Customer, email: str) -> bool:
    address = email.strip().casefold()
    domain = address.rpartition("@")[2]
    return address in _addresses(customer) or (domain not in FREE_MAIL_DOMAINS and domain in _domains(customer))


def _addresses(customer: Customer) -> set[str]:
    return {address.casefold() for address in _ADDRESS.findall(customer.email)}


def _domains(customer: Customer) -> set[str]:
    return {address.rpartition("@")[2] for address in _addresses(customer)}


def _companies(customer: Customer) -> set[str]:
    return {name.strip().casefold() for name in (customer.company, customer.company_2) if name.strip()}


def _haystack(customer: Customer) -> str:
    fields = (customer.number, customer.company, customer.company_2, customer.search_name, customer.street, customer.postal_code)
    return " ".join((*fields, customer.city, customer.phone, customer.email)).casefold()


def _language_codes(file: Path) -> dict[str, str]:
    if not file.is_file():
        return dict(DEFAULT_LANGUAGE_CODES)
    try:
        codes = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        logger.warning(f"Language codes {file.name} not read: {error}")
        return dict(DEFAULT_LANGUAGE_CODES)
    if not isinstance(codes, dict):
        return dict(DEFAULT_LANGUAGE_CODES)
    return {**DEFAULT_LANGUAGE_CODES, **{str(code).strip(): str(language).strip().casefold() for code, language in codes.items()}}


# The language of a customer as the quote's language code: a code from the local file, else a written language; empty otherwise.
def _language(value: str, codes: dict[str, str]) -> str:
    text = codes.get(value.strip(), value).strip().casefold()
    return next((language for language, names in LANGUAGE_NAMES.items() if text in names), "")


def _currency(value: str) -> str:
    text = value.strip().upper()
    if text.isdigit():
        return DEFAULT_CURRENCY_CODES.get(int(text), "")
    return text if text in DEFAULT_CURRENCY_CODES.values() else ""


def _read(file: Path, language_codes: dict[str, str]) -> dict[str, Customer]:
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
        values["language"] = _language(values.get("language", ""), language_codes)
        values["currency"] = _currency(values.get("currency", ""))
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
