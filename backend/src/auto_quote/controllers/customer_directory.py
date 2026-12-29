import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from threading import Lock, Thread

from loguru import logger
from openpyxl import load_workbook
from pydantic import BaseModel, Field

from auto_quote.controllers.supplier_directory import DEFAULT_CURRENCY_CODES


# Columns of the customer list (an export of enventa or of the CRM), found by their heading; the first column of a heading counts (the
# export of enventa has a second «PLZ» for the post office box).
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
    "other_emails": "Weitere E-Mails",
    "status": "Kundenstatus",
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
# The evidence of a field the request does not have and the list filled in, followed by the customer number.
LIST_EVIDENCE = "Kundenliste, Kunde"
# What the salesperson has to know about a customer with a certain status before the quote goes out, by the status as the list writes
# it; which ones there are is the company's own and stays in this local file next to the list.
STATUS_NOTES_FILE = "kundenstatus.json"
# Reading a large Excel file takes seconds, so what was read is kept next to it; it is valid for the same content of the file only.
CACHE_FILE = "kundenliste.cache.json"
CACHE_FORMAT = 1
# Cells that stand for «nothing» in an export.
EMPTY_VALUES = {"-", "NULL"}


# A customer of bb's customer list. Internal data: the list lives only in the local data/kunden folder.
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
    # The addresses of the customer's contacts, to recognise who writes; they do not leave the backend.
    other_emails: str = Field(default="", exclude=True)
    status: str = ""
    # Set when the status is one the salesperson has to know about (STATUS_NOTES_FILE).
    status_note: str = ""

    @property
    def postal_city(self) -> str:
        return " ".join(part for part in (self.postal_code, self.city) if part)


# Which customer a request is from, and how sure that is.
class CustomerMatch(BaseModel):
    customer: Customer | None = None
    # Recognised only by the mail domain, and the request does not name the same company.
    only_domain: bool = False
    # Without a customer: those it could be.
    candidates: list[Customer] = []


# The customers with the tables to look them up; a list has tens of thousands of customers.
class _Index:
    def __init__(self, customers: list[Customer], ignored_domains: set[str]):
        self.customers = {customer.number: customer for customer in customers}
        self.addresses: dict[str, list[Customer]] = defaultdict(list)
        self.domains: dict[str, list[Customer]] = defaultdict(list)
        self.companies: dict[str, list[Customer]] = defaultdict(list)
        self.haystacks = [(_haystack(customer), customer) for customer in self.customers.values()]
        for customer in self.customers.values():
            addresses = {address for address in _addresses(customer) if _domain(address) not in ignored_domains}
            for address in addresses:
                self.addresses[address].append(customer)
            for domain in {_domain(address) for address in addresses} - FREE_MAIL_DOMAINS:
                self.domains[domain].append(customer)
            for company in _companies(customer):
                self.companies[company].append(customer)


class CustomerDirectory:
    """bb's customer list, read from the newest Excel export in a local folder (outside the repository). Read again when the file
    changes, so a new export only has to be put into the folder; until it is read, the list before stays in use."""

    # own_mail_domains: the company's own addresses stand in the list as contacts too, but a mail from there is not from a customer.
    def __init__(self, folder: Path, own_mail_domains: list[str] | None = None):
        self.folder = folder
        self._ignored_domains = {domain.casefold() for domain in own_mail_domains or []}
        self._index = _Index([], set())
        self._read_key: tuple | None = None
        self._lock = Lock()
        self._refreshing = False

    # Reads the list in the background, so that the first request does not wait for it.
    def warm_up(self) -> None:
        Thread(target=self._refresh, daemon=True, name="customer-list").start()

    def find(self, number: str) -> Customer | None:
        return self._load().customers.get(number.strip()) if number.strip() else None

    # Customers whose number, company, search name, street, place, phone or e-mail contain every word typed; an exact number first,
    # then numbers and companies that start with the text.
    def search(self, query: str, limit: int = MAX_RESULTS) -> list[Customer]:
        words = _WORD.findall(query.casefold())
        if not words:
            return []
        text = query.strip().casefold()
        found = [customer for haystack, customer in self._load().haystacks if all(word in haystack for word in words)]
        found.sort(
            key=lambda customer: (
                customer.number != text,
                not customer.number.startswith(text),
                not customer.company.casefold().startswith(text),
                customer.company.casefold(),
            )
        )
        return found[:limit]

    # The customer of a request; None when none or several fit.
    def match(self, email: str, company: str = "") -> Customer | None:
        return self.recognise(email, company).customer

    # The customer with the sender's address, else with the sender's mail domain (not for free-mail domains), else with the company the
    # request names. Where several fit, the company decides. A mail domain alone does not count against another company in the request:
    # the list need not have every customer, and a branch or a sister company can share the domain.
    def recognise(self, email: str, company: str = "") -> CustomerMatch:
        index = self._load()
        address = email.strip().casefold()
        same_address = index.addresses.get(address, []) if address else []
        if same_address:
            found = _one_of(same_address, company) or _only([c for c in same_address if address in _found_addresses(c.email)])
            return CustomerMatch(customer=found) if found is not None else CustomerMatch(candidates=same_address)
        same_domain = index.domains.get(_domain(address), []) if address else []
        found = _one_of(same_domain, company)
        if found is not None:
            if _same_company(found, company):
                return CustomerMatch(customer=found)
            if not company.strip() or _related(found, company) or _named_by_domain(company, _domain(address)):
                return CustomerMatch(customer=found, only_domain=True)
        same_company = index.companies.get(_company_key(company), []) if company.strip() else []
        if len(same_company) == 1:
            return CustomerMatch(customer=same_company[0])
        return CustomerMatch(candidates=same_domain or same_company)

    def _load(self) -> _Index:
        if self._read_key is None:
            self._refresh()
        elif self._read_key != self._file_key() and not self._refreshing:
            self._refreshing = True
            self.warm_up()
        return self._index

    def _refresh(self) -> None:
        with self._lock:
            try:
                key = self._file_key()
                if self._read_key != key:
                    self._index = _Index(self._customers(), self._ignored_domains)
                    self._read_key = key
            finally:
                self._refreshing = False

    def _file(self) -> Path | None:
        files = [file for file in self.folder.glob("*.xlsx") if not file.name.startswith("~$")] if self.folder.is_dir() else []
        return max(files, key=lambda file: file.stat().st_mtime, default=None)

    # Changes with the list and with the local files next to it.
    def _file_key(self) -> tuple:
        files = [self._file(), self.folder / LANGUAGE_CODES_FILE, self.folder / STATUS_NOTES_FILE]
        return tuple((str(file), file.stat().st_mtime, file.stat().st_size) for file in files if file is not None and file.is_file())

    def _customers(self) -> list[Customer]:
        file = self._file()
        if file is None:
            return []
        try:
            rows = self._rows(file)
        except Exception as error:
            # A damaged or half-written file: the list before stays, the file is tried again when it changes.
            logger.error(f"Customer list {file.name} not read: {type(error).__name__}: {error}")
            return list(self._index.customers.values())
        language_codes = _language_codes(self.folder / LANGUAGE_CODES_FILE)
        notes = {status.strip().casefold(): str(note) for status, note in _local_file(self.folder / STATUS_NOTES_FILE).items()}
        customers = [_customer(row, language_codes, notes) for row in rows]
        logger.info(f"Customer list read: {len(customers)} customers from {file.name}")
        return customers

    # The cells of the known columns, from the kept copy when it is of the same content.
    def _rows(self, file: Path) -> list[dict[str, str]]:
        source = f"{CACHE_FORMAT}:{','.join(COLUMNS)}:{hashlib.sha256(file.read_bytes()).hexdigest()}"
        cache_file = self.folder / CACHE_FILE
        if cache_file.is_file():
            try:
                cache = json.loads(cache_file.read_text(encoding="utf-8"))
                if cache["source"] == source:
                    return [dict(zip(cache["fields"], row, strict=True)) for row in cache["rows"]]
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.warning(f"Kept customer list not used: {type(error).__name__}")
        rows = _read(file)
        try:
            kept = {"source": source, "fields": list(COLUMNS), "rows": [[row[field] for field in COLUMNS] for row in rows]}
            unfinished = cache_file.with_suffix(".tmp")
            unfinished.write_text(json.dumps(kept, ensure_ascii=False), encoding="utf-8")
            unfinished.replace(cache_file)
        except OSError as error:
            logger.warning(f"Customer list not kept for the next start: {error}")
        return rows


# Mail domains of free-mail and internet providers: many customers share them, so they do not tell which customer wrote.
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
    # Swiss and Liechtenstein providers
    "access.ch",
    "active.ch",
    "adon.li",
    "besonet.ch",
    "bluemail.ch",
    "bluewin.com",
    "citycable.ch",
    "cybernet.ch",
    "datacomm.ch",
    "datazug.ch",
    "dplanet.ch",
    "eblcom.ch",
    "econophone.ch",
    "evard.ch",
    "flashcable.ch",
    "freesurf.ch",
    "ggaweb.ch",
    "ggs.ch",
    "glattnet.ch",
    "gmx.at",
    "gmx.com",
    "greenmail.ch",
    "hin.ch",
    "ibbrugg.ch",
    "intergga.ch",
    "iway.ch",
    "leunet.ch",
    "magnet.ch",
    "mail.ch",
    "mycable.ch",
    "mysunrise.ch",
    "naxoo.ch",
    "netplus.ch",
    "pop.agri.ch",
    "postmail.ch",
    "quicknet.ch",
    "quickline.ch",
    "rhone.ch",
    "romandie.com",
    "sasag.ch",
    "sensemail.ch",
    "shinternet.ch",
    "smile.ch",
    "solnet.ch",
    "spectraweb.ch",
    "spin.ch",
    "stafag.ch",
    "swissonline.ch",
    "tele2.ch",
    "teleport.ch",
    "thurweb.ch",
    "tic.ch",
    "ticino.com",
    "tiscali.ch",
    "tiscalinet.ch",
    "urbanet.ch",
    "valaiscom.ch",
    "vtx.ch",
    "vtxmail.ch",
    "vtxnet.ch",
    "win.ch",
    "yetnet.ch",
    "zapp.ch",
    # Others
    "aol.com",
    "arcor.de",
    "compuserve.com",
    "free.fr",
    "freenet.de",
    "hotmail.co.uk",
    "hotmail.de",
    "hotmail.fr",
    "hotmail.it",
    "laposte.net",
    "libero.it",
    "live.ch",
    "live.de",
    "live.fr",
    "mac.com",
    "mail.com",
    "orange.fr",
    "outlook.de",
    "outlook.fr",
    "pm.me",
    "wanadoo.fr",
    "yahoo.ch",
    "yahoo.co.uk",
    "yahoo.fr",
    "yahoo.it",
    "ymail.com",
}
_ADDRESS = re.compile(r"[\w.+-]+@[\w.-]+")


# Whether the customer list knows the address or its mail domain (not a free-mail one) for this customer.
def is_customer_address(customer: Customer, email: str) -> bool:
    address = email.strip().casefold()
    domain = _domain(address)
    addresses = _addresses(customer)
    return address in addresses or (domain not in FREE_MAIL_DOMAINS and domain in {_domain(known) for known in addresses})


def _domain(address: str) -> str:
    return address.rpartition("@")[2]


def _found_addresses(text: str) -> set[str]:
    return {address.casefold() for address in _ADDRESS.findall(text)}


def _addresses(customer: Customer) -> set[str]:
    return _found_addresses(f"{customer.email} {customer.other_emails}")


# Legal forms and words many companies have in their name: they do not tell one from another.
_COMMON_WORDS = set(
    "ag gmbh sa sarl sàrl kg se ltd inc llc co cie cooperative genossenschaft stiftung verein der die das und et de la le du des the of "
    "für fur schweiz suisse svizzera switzerland swiss group gruppe holding international herr frau stadt gemeinde kanton".split()
)


# A company name without its punctuation: «Muster, Beratung AG» and «Muster Beratung AG» are the same.
def _company_key(name: str) -> str:
    return " ".join(_WORD.findall(name.casefold()))


def _companies(customer: Customer) -> set[str]:
    names = (customer.company, f"{customer.company} {customer.company_2}")
    return {key for key in map(_company_key, names) if key}


def _own_words(name: str) -> set[str]:
    return {word for word in _WORD.findall(name.casefold()) if len(word) > 1} - _COMMON_WORDS


def _same_company(customer: Customer, company: str) -> bool:
    words = _own_words(company)
    names = (customer.company, f"{customer.company} {customer.company_2}")
    return _company_key(company) in _companies(customer) or (bool(words) and any(words == _own_words(name) for name in names))


def _related(customer: Customer, company: str) -> bool:
    return bool(_own_words(company) & _own_words(f"{customer.company} {customer.company_2}"))


# «Muster» at muster.ch: the request's company is the one the mail domain belongs to.
def _named_by_domain(company: str, domain: str) -> bool:
    name = re.sub(r"\W", "", domain.rpartition(".")[0])
    return any(word in name for word in _own_words(company) if len(word) > 2)


def _only(customers: list[Customer]) -> Customer | None:
    return customers[0] if len(customers) == 1 else None


# The only customer, or the one of several whose company is the request's: the same name first, then the only one with all its words.
def _one_of(customers: list[Customer], company: str) -> Customer | None:
    if len(customers) < 2 or not company.strip():
        return _only(customers)
    words = _own_words(company)
    stages = [
        [customer for customer in customers if _company_key(company) in _companies(customer)],
        [customer for customer in customers if _same_company(customer, company)],
        [customer for customer in customers if words and words <= _own_words(f"{customer.company} {customer.company_2}")],
    ]
    return next((_only(stage) for stage in stages if stage), None)


def _haystack(customer: Customer) -> str:
    fields = (customer.number, customer.company, customer.company_2, customer.search_name, customer.street, customer.postal_code)
    return " ".join((*fields, customer.city, customer.phone, customer.email, customer.other_emails)).casefold()


# A local JSON file next to the list; empty when it is missing or not a table of words.
def _local_file(file: Path) -> dict:
    if not file.is_file():
        return {}
    try:
        values = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        logger.warning(f"{file.name} not read: {error}")
        return {}
    return values if isinstance(values, dict) else {}


def _language_codes(file: Path) -> dict[str, str]:
    codes = _local_file(file)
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


# enventa's key in front of the terms goes; a key alone says nothing.
def _payment_terms(value: str) -> str:
    text = _TERMS_KEY.sub("", value)
    return "" if text.isdigit() else text


def _customer(row: dict[str, str], language_codes: dict[str, str], status_notes: dict[str, str]) -> Customer:
    values = {field: "" if value in EMPTY_VALUES else value for field, value in row.items()}
    values["payment_terms"] = _payment_terms(values["payment_terms"])
    values["language"] = _language(values["language"], language_codes)
    values["currency"] = _currency(values["currency"])
    return Customer(**values, status_note=status_notes.get(values["status"].casefold(), ""))


# The cells of the known columns of every customer; a column the list does not have stays empty.
def _read(file: Path) -> list[dict[str, str]]:
    workbook = load_workbook(file, read_only=True, data_only=True)
    try:
        rows = workbook.worksheets[0].iter_rows(values_only=True)
        headings = [_text(cell) for cell in next(rows, ())]
        indexes = {field: headings.index(heading) for field, heading in COLUMNS.items() if heading in headings}
        if "number" not in indexes:
            logger.warning(f"Customer list {file.name} has no column «{COLUMNS['number']}»")
            return []
        found = []
        for row in rows:
            values = {field: _text(row[index]) if index < len(row) else "" for field, index in indexes.items()}
            if values["number"]:
                found.append({field: values.get(field, "") for field in COLUMNS})
        return found
    finally:
        workbook.close()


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
