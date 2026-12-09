from pathlib import Path

from loguru import logger
from openpyxl import load_workbook

from auto_quote.controllers.supplier_directory import _cell, _heading, _headings, _plain


# Columns of enventa's export of the suppliers' Grundrabatt, found by their heading; the first column of a heading counts.
COLUMNS = {"article": "Artikel", "supplier": "Lieferant", "discount": "Grundrabatt 1"}
# A cell the export writes as an Excel formula for text, e.g. ="1234_0001_00_P".
FORMULA_TEXT_PREFIX = '="'


class SupplierDiscounts:
    """bb's Grundrabatt per supplier: the discount a supplier grants bb on its list prices, read from enventa's export (local Excel,
    outside the repository). A row without article number holds the supplier's Grundrabatt; rows with an article number are exceptions
    for that article and do not count for the supplier. The file is read again when it changes, so a new export only has to be copied
    over the old one."""

    def __init__(self, file: Path):
        self.file = file
        self._discounts: dict[str, float] = {}
        self._read_at: float | None = None

    # The supplier's Grundrabatt in percent; None when the list has no value for the supplier.
    def for_supplier(self, number: str) -> float | None:
        key = number.strip()
        if not key:
            return None
        return self._load().get(key)

    def _load(self) -> dict[str, float]:
        if not self.file.is_file():
            return {}
        modified = self.file.stat().st_mtime
        if self._read_at != modified:
            self._discounts = _read(self.file)
            self._read_at = modified
            logger.info(f"Supplier discounts read: {len(self._discounts)} suppliers from {self.file.name}")
        return self._discounts


def _read(file: Path) -> dict[str, float]:
    workbook = load_workbook(file, read_only=True, data_only=True)
    try:
        rows = list(workbook.worksheets[0].iter_rows(values_only=True))
    finally:
        workbook.close()
    header = next((number for number, row in enumerate(rows[:20]) if _heading(COLUMNS["supplier"]) in _headings(row)), None)
    if header is None:
        logger.warning(f"Supplier discounts {file.name}: no heading «{COLUMNS['supplier']}», not read")
        return {}
    headings = _headings(rows[header])
    missing = [name for name in COLUMNS.values() if _heading(name) not in headings]
    if missing:
        logger.warning(f"Supplier discounts {file.name}: columns {', '.join(missing)} missing, not read")
        return {}
    indexes = {field: headings.index(_heading(name)) for field, name in COLUMNS.items()}
    discounts: dict[str, float] = {}
    for row in rows[header + 1 :]:
        if _text(_cell(row, indexes["article"])):
            continue
        supplier = _plain(_cell(row, indexes["supplier"]))
        discount = _cell(row, indexes["discount"])
        if supplier and isinstance(discount, int | float) and 0 <= discount < 100:
            discounts[supplier] = float(discount)
    return discounts


def _text(cell: object) -> str:
    text = _plain(cell)
    if text.startswith(FORMULA_TEXT_PREFIX) and text.endswith('"'):
        text = text[len(FORMULA_TEXT_PREFIX) : -1]
    return text.strip()
