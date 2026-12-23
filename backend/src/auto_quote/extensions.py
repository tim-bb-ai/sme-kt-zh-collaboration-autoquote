import importlib.util
import logging
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from auto_quote.models.quote import QuoteLine
from auto_quote.models.quote_calculation import CalculatedComponent, QuoteCalculation
from auto_quote.models.quote_draft import DraftPosition, QuoteDraft


# Local extensions: optional modules in the data folder (data/erweiterungen/<name>/__init__.py, git-ignored) that a company keeps for
# itself. The repository holds only this frame: an extension may add or fill rows of a position's P-Konfig, open a page of its own next
# to the P-Konfig, leave out the template's notice, add reference documents to the handover to the ERP and react to a document replaced
# in the admin area. Without extensions the tool
# works as before. Each module defines create_extension(services) and returns a LocalExtension.

logger = logging.getLogger(__name__)

ENTRY_FILE = "__init__.py"
FACTORY = "create_extension"


# A button next to the P-Konfig of a position that opens a page of the extension; "{extraction_id}" and "{position_id}" in the url are
# filled in by the frontend.
class ExtensionPanel(BaseModel):
    id: str
    label: str
    url: str
    hint: str = ""


# What an extension learns about a position when its P-Konfig is calculated. The position is None for a line without a draft.
class PositionContext(BaseModel):
    line: QuoteLine
    position: DraftPosition | None = None


# A reference document an extension adds to the handover to the ERP, e.g. a calculation it keeps for itself. The kind is part of the
# file name (<quote number>_<kind><suffix>); line_numbers are the positions of the draft it is about, counted from 1.
class ExtensionDocument(BaseModel):
    kind: str
    content: bytes
    suffix: str = ".pdf"
    original_name: str = ""
    line_numbers: list[int] = []


class LocalExtension:
    # API routes of the extension (e.g. its page), mounted below the API prefix.
    def router(self) -> APIRouter | None:
        return None

    def panels(self) -> list[ExtensionPanel]:
        return []

    # The rows of the P-Konfig after the calculated and the automatic rows, before the salesperson's changes, which still win.
    def adjust_rows(self, context: PositionContext, rows: list[CalculatedComponent]) -> list[CalculatedComponent]:
        return rows

    # Text for the Memo field of the P-Konfig, worked out with the final rows (e.g. a figure of the calculation); empty: none.
    def memo(self, context: PositionContext, rows: list[CalculatedComponent]) -> str:
        return ""

    # Points the salesperson should check for this calculation, shown under «Zu prüfen» (e.g. a cheaper transport than the chosen one).
    def checks(self, context: PositionContext, rows: list[CalculatedComponent]) -> list[str]:
        return []

    # True: the price of the position is the calculated price of its P-Konfig, as with rows the salesperson changed.
    def follows_rows(self, context: PositionContext) -> bool:
        return False

    # False: the quote is printed without the template's notice.
    def shows_notice(self, draft: QuoteDraft) -> bool:
        return True

    # A document of the admin area was replaced (see DocumentSlots); path is the new file.
    def document_replaced(self, document_id: str, path: Path) -> None:
        return None

    # Reference documents for the handover of the quote, made from the draft and its calculation (None without positions).
    def handover_documents(self, draft: QuoteDraft, calculation: QuoteCalculation | None) -> list[ExtensionDocument]:
        return []


# What the tool hands to the extensions: the data folder and the parts of the app by name (filled while the app is put together).
class ExtensionServices:
    def __init__(self, data_folder: Path):
        self.data_folder = data_folder
        self.values: dict[str, Any] = {}

    def get(self, name: str) -> Any:
        return self.values.get(name)


class Extensions:
    """The loaded local extensions; each hook asks all of them in turn. An extension that fails is logged and left out, so the tool still
    works without it."""

    def __init__(self, items: list[LocalExtension] | None = None):
        self.items = items or []

    def panels(self) -> list[ExtensionPanel]:
        return [panel for item in self.items for panel in _safe(item.panels, [])]

    def adjust_rows(self, context: PositionContext, rows: list[CalculatedComponent]) -> list[CalculatedComponent]:
        for item in self.items:
            rows = _safe(lambda item=item, rows=rows: item.adjust_rows(context, rows), rows)
        return rows

    def memo(self, context: PositionContext, rows: list[CalculatedComponent]) -> str:
        texts = [_safe(lambda item=item: item.memo(context, rows), "") for item in self.items]
        return "\n".join(text.strip() for text in texts if text and text.strip())

    def checks(self, context: PositionContext, rows: list[CalculatedComponent]) -> list[str]:
        return [text for item in self.items for text in _safe(lambda item=item: item.checks(context, rows), []) if text.strip()]

    def follows_rows(self, context: PositionContext) -> bool:
        return any(_safe(lambda item=item: item.follows_rows(context), False) for item in self.items)

    def shows_notice(self, draft: QuoteDraft) -> bool:
        return all(_safe(lambda item=item: item.shows_notice(draft), True) for item in self.items)

    def document_replaced(self, document_id: str, path: Path) -> None:
        for item in self.items:
            _safe(lambda item=item: item.document_replaced(document_id, path), None)

    def handover_documents(self, draft: QuoteDraft, calculation: QuoteCalculation | None) -> list[ExtensionDocument]:
        return [document for item in self.items for document in _safe(lambda item=item: item.handover_documents(draft, calculation), [])]

    def routers(self) -> list[APIRouter]:
        return [router for item in self.items if (router := _safe(item.router, None)) is not None]


def load_extensions(folder: Path, services: ExtensionServices) -> Extensions:
    items = []
    if folder.is_dir():
        for entry in sorted(path for path in folder.iterdir() if (path / ENTRY_FILE).is_file()):
            name = f"local_extension_{entry.name}"
            try:
                spec = importlib.util.spec_from_file_location(name, entry / ENTRY_FILE, submodule_search_locations=[str(entry)])
                if spec is None or spec.loader is None:
                    continue
                module = importlib.util.module_from_spec(spec)
                sys.modules[name] = module
                spec.loader.exec_module(module)
                items.append(getattr(module, FACTORY)(services))
                logger.info("Lokale Erweiterung geladen: %s", entry.name)
            except Exception:
                logger.exception("Lokale Erweiterung %s nicht geladen", entry.name)
    return Extensions(items)


def _safe(call, fallback):
    try:
        return call()
    except Exception:
        logger.exception("Fehler in einer lokalen Erweiterung")
        return fallback
