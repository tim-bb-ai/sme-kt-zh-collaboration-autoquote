from pathlib import Path

from loguru import logger
from openpyxl import load_workbook
from pydantic import BaseModel


# enventa's currency codes in bb's supplier list (Tim, 01.12.2026; 4 = GBP confirmed by Tim); the list itself has the same table in its columns F and G,
# which wins when it is there.
DEFAULT_CURRENCY_CODES = {1: "CHF", 2: "EUR", 3: "USD", 4: "GBP"}
NUMBER_COLUMN, NAME_COLUMN, CURRENCY_COLUMN = 0, 1, 3
CODE_COLUMN, CODE_CURRENCY_COLUMN = 5, 6


# A supplier from bb's supplier list (export from enventa): number, name and the currency bb buys in. The currency decides the
# currency of the purchase price (EK) in the P-Konfig; it is not always the country's (e.g. 109 PF Concept is EU, but in CHF).
class Supplier(BaseModel):
    number: str
    name: str
    currency: str | None
    # The code in the list when it has no currency in the table (e.g. 4), so the gap can be named.
    currency_code: int | None = None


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
    workbook = load_workbook(file, read_only=True, data_only=True)
    try:
        rows = list(workbook.worksheets[0].iter_rows(min_row=2, values_only=True))
    finally:
        workbook.close()
    codes = dict(DEFAULT_CURRENCY_CODES)
    for row in rows:
        code, currency = _cell(row, CODE_COLUMN), _cell(row, CODE_CURRENCY_COLUMN)
        if isinstance(code, int | float) and isinstance(currency, str) and currency.strip():
            codes[int(code)] = currency.strip().upper()
    suppliers = {}
    for row in rows:
        number = _cell(row, NUMBER_COLUMN)
        if number is None or str(number).strip() == "":
            continue
        key = str(int(number)) if isinstance(number, float) and number.is_integer() else str(number).strip()
        code = _cell(row, CURRENCY_COLUMN)
        code = int(code) if isinstance(code, int | float) else None
        currency = codes.get(code) if code is not None else None
        suppliers[key] = Supplier(
            number=key,
            name=str(_cell(row, NAME_COLUMN) or "").strip(),
            currency=currency,
            currency_code=code if currency is None else None,
        )
    return suppliers


def _cell(row: tuple, index: int) -> object:
    return row[index] if index < len(row) else None
