from pathlib import Path

from loguru import logger
from openpyxl import load_workbook
from pydantic import BaseModel


# enventa's currency codes in bb's supplier list (Tim, 01.12.2026; 4 = GBP confirmed by Tim). An older export had the same table in
# the columns «Währung Zuordnung» and the one after it, which wins when it is there.
DEFAULT_CURRENCY_CODES = {1: "CHF", 2: "EUR", 3: "USD", 4: "GBP"}
# Columns of enventa's supplier export, found by their heading (Tim, 03.12.2026: exports differ in their columns); the first column
# of a heading counts. Without headings the positions of the first export (number, name, currency in A, B, D) are used.
COLUMNS = {
    "number": "Lieferant",
    "name": "Firma 1",
    "currency": "Währung",
    "language": "Sprache",
    "country": "Land",
    "memo": "P-Konfig Memo / Bestellung im Code",
    "factor": "LF",
}
CODE_TABLE_HEADING = "Währung Zuordnung"
FIRST_EXPORT_COLUMNS = {"number": 0, "name": 1, "currency": 3}


# A supplier from bb's supplier list (export from enventa): number, name and the currency bb buys in. The currency decides the
# currency of the purchase price (EK) in the P-Konfig; it is not always the country's (an EU supplier may sell in CHF).
class Supplier(BaseModel):
    number: str
    name: str
    currency: str | None
    # The code in the list when it has no currency in the table (e.g. 4), so the gap can be named.
    currency_code: int | None = None
    # Language of the supplier (de, en, fr, it; enventa's codes as in the customer list) and its country; empty when the list does
    # not say.
    language: str = ""
    country: str = ""
    # What bb notes about the supplier in the ERP (Incoterms, delivery free of charge, transit times, ordering hints), shown in the
    # P-Konfig; empty when the export has no such column.
    memo: str = ""
    # The supplier's LF (purchase factor) when the export has it.
    factor: float | None = None


class SupplierDirectory:
    """bb's supplier list, read from the Excel export (local, outside the repository). The file is read again when it changes, so
    a new export only has to be copied over the old one."""

    def __init__(self, file: Path):
        self.file = file
        self._suppliers: dict[str, Supplier] = {}
        self._read_at: float | None = None

    def find(self, number: str) -> Supplier | None:
        key = number.strip()
        if not key:
            return None
        return self._load().get(key)

    def _load(self) -> dict[str, Supplier]:
        if not self.file.is_file():
            return {}
        modified = self.file.stat().st_mtime
        if self._read_at != modified:
            self._suppliers = _read(self.file)
            self._read_at = modified
            logger.info(f"Supplier list read: {len(self._suppliers)} suppliers from {self.file.name}")
        return self._suppliers


def _read(file: Path) -> dict[str, Supplier]:
    # Imported here: the customer list imports the currency codes from this module.
    from auto_quote.controllers.customer_directory import DEFAULT_LANGUAGE_CODES, _language

    workbook = load_workbook(file, read_only=True, data_only=True)
    try:
        rows = list(workbook.worksheets[0].iter_rows(values_only=True))
    finally:
        workbook.close()
    header = next((number for number, row in enumerate(rows[:20]) if _heading(COLUMNS["number"]) in _headings(row)), None)
    if header is None:
        logger.warning(f"Supplier list {file.name}: no heading «{COLUMNS['number']}», read by the columns of the first export")
        indexes, body, table = dict(FIRST_EXPORT_COLUMNS), rows[1:], None
    else:
        headings = _headings(rows[header])
        indexes = {field: headings.index(_heading(name)) for field, name in COLUMNS.items() if _heading(name) in headings}
        body = rows[header + 1 :]
        table = headings.index(_heading(CODE_TABLE_HEADING)) if _heading(CODE_TABLE_HEADING) in headings else None
    codes = dict(DEFAULT_CURRENCY_CODES)
    if table is not None:
        for row in body:
            code, currency = _cell(row, table), _cell(row, table + 1)
            if isinstance(code, int | float) and isinstance(currency, str) and currency.strip():
                codes[int(code)] = currency.strip().upper()
    suppliers = {}
    for row in body:
        number = _cell(row, indexes["number"])
        if number is None or str(number).strip() == "":
            continue
        key = str(int(number)) if isinstance(number, float) and number.is_integer() else str(number).strip()
        code = _cell(row, indexes["currency"]) if "currency" in indexes else None
        code = int(code) if isinstance(code, int | float) else None
        currency = codes.get(code) if code is not None else None
        language = _cell(row, indexes["language"]) if "language" in indexes else None
        suppliers[key] = Supplier(
            number=key,
            name=str(_cell(row, indexes["name"]) or "").strip() if "name" in indexes else "",
            currency=currency,
            currency_code=code if currency is None else None,
            language=_language(_plain(language), DEFAULT_LANGUAGE_CODES),
            country=str(_cell(row, indexes["country"]) or "").strip() if "country" in indexes else "",
            memo=_memo(_cell(row, indexes["memo"])) if "memo" in indexes else "",
            factor=_factor(_cell(row, indexes["factor"])) if "factor" in indexes else None,
        )
    return suppliers


# The memo as text: enventa exports some cells as a text formula (="…"), blank lines at the end go.
def _memo(cell: object) -> str:
    text = _plain(cell)
    if text.startswith('="') and text.endswith('"'):
        text = text[2:-1]
    return "\n".join(line.rstrip() for line in text.strip().splitlines()).strip()


def _factor(cell: object) -> float | None:
    return float(cell) if isinstance(cell, int | float) and cell > 0 else None


def _heading(text: str) -> str:
    return text.strip().casefold().replace("ß", "ss")


def _headings(row: tuple) -> list[str]:
    return [_heading(cell) if isinstance(cell, str) else "" for cell in row]


def _plain(cell: object) -> str:
    if cell is None:
        return ""
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return str(cell).strip()


def _cell(row: tuple, index: int) -> object:
    return row[index] if index < len(row) else None
