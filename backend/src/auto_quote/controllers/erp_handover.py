import json
import shutil
from collections.abc import Callable
from datetime import datetime
from pathlib import Path, PurePath

from loguru import logger

from auto_quote.controllers.extraction import ExtractionController
from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.price_list import PriceListController
from auto_quote.controllers.quote_calculation import QuoteCalculationController
from auto_quote.controllers.quote_draft import QuoteDraftController
from auto_quote.errors import ConflictError
from auto_quote.extensions import Extensions
from auto_quote.mail.attachments import safe_file_name
from auto_quote.models.erp_handover import (
    DiversArticles,
    HandoverCheck,
    HandoverComponent,
    HandoverCustomer,
    HandoverDocument,
    HandoverPackage,
    HandoverPosition,
    HandoverPositionCheck,
    HandoverRequest,
    HandoverVariant,
)
from auto_quote.models.extraction import Extraction, ExtractionDatabase
from auto_quote.models.quote import QuoteLine
from auto_quote.models.quote_calculation import CalculatedComponent, ComponentGroup, LineCalculation, QuoteCalculation
from auto_quote.models.quote_draft import DraftPosition, HandoverRecord, PositionSource, QuoteDraft
from auto_quote.onlineshop.pricing import CHF
from auto_quote.onlineshop.search import ShopArticleInfo
from auto_quote.price_lists.calculation import EXCHANGE_RATE_LABEL
from auto_quote.price_lists.catalogue import catalogue_key
from auto_quote.price_lists.excerpt import price_list_excerpt_pdf
from auto_quote.utils.keystrokes import typed_safely
from auto_quote.utils.line_order import arrange_lines
from auto_quote.utils.offer_text import printed_lines, variant_of, without_title_gap


PACKAGE_FILE_NAME = "offerte.json"
# The kinds of reference documents by the source of the position (Tim, 07.12.2026): the supplier's offer and screenshots of prices.
DOCUMENT_KINDS = {PositionSource.SUPPLIER_OFFER: "Angebot", PositionSource.URL: "Preise"}
PRICE_LIST_KIND = "Preise"


class ErpHandoverController:
    """Hands a quote over to the ERP (enventa) as a folder the RPA robot reads: offerte.json with customer, quote number and positions
    (German texts, quantities, prices, components) and the quote PDF. Positions below the minimum margin need the salesperson's
    confirmation of the total below the minimum margin, and so do positions without a price; without a customer number or VK the quote
    cannot go over. The folder holds purchase prices, so it
    lies outside the repository (ENVENTA_HANDOVER_FOLDER, by default in the git-ignored data folder)."""

    def __init__(
        self,
        extraction_database: ExtractionDatabase,
        quote_draft_controller: QuoteDraftController,
        calculation_controller: QuoteCalculationController,
        extraction_controller: ExtractionController,
        handover_folder: Path,
        onlineshop_controller: OnlineshopController | None = None,
        # Where the supplier articles' screenshots and uploaded offers lie (see SupplierArticleController), and the customer mails with
        # their attachments; the reference documents are copied from there.
        supplier_files_folder: Path | None = None,
        requests_folder: Path | None = None,
        # For the excerpt of the price list of a catalogue position («_Preise», Tim 07.12.2026).
        price_list_controller: PriceListController | None = None,
        # A text line after all positions: the notice the quote prints below the positions (the quote template's), unless a local
        # extension leaves it out for this quote (see LocalExtension.shows_notice).
        text_line: str = "",
        # Order of the positions and separator text lines as the quote prints them (QuoteTemplate, utils/line_order.py).
        closing_prefixes: list[str] | None = None,
        cost_prefixes: list[str] | None = None,
        other_cost_words: list[str] | None = None,
        separator_text: str = "",
        divers_articles: DiversArticles | None = None,
        extensions: Extensions | None = None,
        # The minimum margin of the quote total from the local settings, read on every check; None: no confirmation needed.
        min_margin_percent: Callable[[], float | None] | None = None,
    ):
        self.extraction_database = extraction_database
        self.quote_draft_controller = quote_draft_controller
        self.calculation_controller = calculation_controller
        self.extraction_controller = extraction_controller
        self.handover_folder = handover_folder
        self.onlineshop_controller = onlineshop_controller
        self.supplier_files_folder = supplier_files_folder
        self.requests_folder = requests_folder
        self.price_list_controller = price_list_controller
        self.text_line = text_line
        self.closing_prefixes = closing_prefixes or []
        self.cost_prefixes = cost_prefixes or []
        self.other_cost_words = other_cost_words or []
        self.separator_text = separator_text
        self.divers_articles = divers_articles or DiversArticles()
        self.extensions = extensions or Extensions()
        self.min_margin_percent = min_margin_percent or (lambda: None)

    async def check(self, extraction_id: str) -> HandoverCheck:
        draft = await self.quote_draft_controller.get_draft(extraction_id)
        calculation = await self._calculation(extraction_id, draft)
        return _check(draft, calculation, self._lacks_sales_rep(draft), self.min_margin_percent())

    async def hand_over(self, extraction_id: str, request: HandoverRequest) -> QuoteDraft:
        draft = await self.quote_draft_controller.get_draft(extraction_id)
        calculation = await self._calculation(extraction_id, draft)
        check = _check(draft, calculation, self._lacks_sales_rep(draft), self.min_margin_percent())
        if check.blocking:
            raise ConflictError("Die Offerte kann noch nicht ins enventa: " + "; ".join(check.blocking))
        if check.low_margin and not request.confirm_low_margin:
            raise ConflictError(f"Total unter {check.min_margin_percent:g} % DB, bitte bestätigen")
        if check.without_price and not request.confirm_without_price:
            raise ConflictError(f"{len(check.without_price)} Position(en) ohne Preis, bitte bestätigen")

        created = datetime.now()
        folder = self._new_folder(draft.number, created)
        pdf_name = f"Offerte_{draft.number}.pdf"
        pdf = await self.extraction_controller.render_quote_pdf(extraction_id)
        customer = draft.customer
        documents = self._documents(extraction_id, draft, await self.extraction_database.get_extraction_by_id(extraction_id), created)
        documents += self._extension_documents(draft, calculation, [document.file for document, _ in documents])
        positions = [self._position(index + 1, position, _line(calculation, index)) for index, position in enumerate(draft.positions)]
        # A following position of the same article goes over with the text the PDF prints («Ausführung wie oben, jedoch: …») and the
        # line it refers to, so the robot duplicates that position as the guide says («Pos. dupl.»).
        lines = [position.to_quote_line() for position in draft.positions]
        for index, (printed, main) in enumerate(zip(printed_lines(lines), variant_of(lines), strict=True)):
            if main is not None:
                positions[index] = positions[index].model_copy(
                    update={"description": printed.description, "details": printed.details, "variant_of": main + 1}
                )
        positions, numbers = self._arranged(lines, positions)
        documents = [
            (document.model_copy(update={"line_numbers": [numbers[n] for n in document.line_numbers if n in numbers]}), source)
            for document, source in documents
        ]
        if self.text_line.strip() and self.extensions.shows_notice(draft):
            positions.append(_text_position(len(positions) + 1, self.text_line.strip()))
        package = HandoverPackage(
            created_at=created.isoformat(timespec="seconds"),
            quote_number=draft.number,
            title=draft.title,
            header=draft.header,
            language=draft.language,
            total=draft.total,
            margin_percent=check.total_margin_percent,
            low_margin_confirmed=check.low_margin,
            customer=HandoverCustomer(**customer.model_dump()),
            positions=positions,
            pdf_file=pdf_name,
            documents=[document for document, _ in documents],
        )
        folder.mkdir(parents=True)
        (folder / pdf_name).write_bytes(pdf)
        for document, source in documents:
            if isinstance(source, bytes):
                (folder / document.file).write_bytes(source)
            else:
                shutil.copyfile(source, folder / document.file)
        # The JSON file comes last and appears at once (written under another name, then renamed), so the robot never reads half a file.
        partial = folder / f"{PACKAGE_FILE_NAME}.part"
        # What the Liefertext was picked for only concerns the tool.
        content = package.model_dump(mode="json", exclude={"header": {"delivery_text_basis"}})
        partial.write_text(json.dumps(typed_safely(content), ensure_ascii=False, indent=2), encoding="utf-8")
        partial.rename(folder / PACKAGE_FILE_NAME)
        logger.info(f"Quote {draft.number} handed over to the ERP in {folder}")

        record = HandoverRecord(
            created_at=package.created_at,
            folder=str(folder),
            quote_number=draft.number,
            total=draft.total,
            low_margin_confirmed=[f"Total {check.total_margin_percent:.1f} % DB"] if check.low_margin else [],
        )
        # Read again, so only the record is added to the draft as it is now.
        latest = await self.quote_draft_controller.get_draft(extraction_id)
        saved = await self.extraction_database.save_draft(
            extraction_id, latest.model_copy(update={"erp_handovers": [*latest.erp_handovers, record]})
        )
        return saved.draft or latest

    # The PDF goes out only with a VK when there is a staff list (see ExtractionController.render_quote_pdf); the check says so first.
    def _lacks_sales_rep(self, draft: QuoteDraft) -> bool:
        staff_directory = self.extraction_controller.staff_directory
        return staff_directory is not None and staff_directory.lacks_sales_rep(draft.header.sales_rep)

    async def _calculation(self, extraction_id: str, draft: QuoteDraft) -> QuoteCalculation | None:
        if not draft.positions:
            return None
        return await self.calculation_controller.get_quote_calculation(extraction_id)

    # One folder per handover: <quote number>_<date>-<time>; a second handover of the same quote gets its own folder.
    def _new_folder(self, number: str, created: datetime) -> Path:
        name = f"{safe_file_name(number or 'ohne-Nummer')}_{created:%Y%m%d-%H%M%S}"
        folder = self.handover_folder / name
        suffix = 2
        while folder.exists():
            folder = self.handover_folder / f"{name}_{suffix}"
            suffix += 1
        return folder

    # The positions in the order the quote prints them, with the separator text lines (utils/line_order.py); cost lines that are
    # the same for all articles go over once. Also returns the new line number of each old one.
    def _arranged(self, lines: list[QuoteLine], positions: list[HandoverPosition]) -> tuple[list[HandoverPosition], dict[int, int]]:
        ordered: list[HandoverPosition] = []
        numbers: dict[int, int] = {}
        for index in arrange_lines(lines, self.closing_prefixes, self.cost_prefixes, self.other_cost_words):
            if index is None:
                if self.separator_text.strip():
                    ordered.append(_text_position(0, self.separator_text.strip()))
                continue
            ordered.append(positions[index])
            numbers[index + 1] = len(ordered)
        return [
            position.model_copy(
                update={"line_number": number, "variant_of": numbers.get(position.variant_of) if position.variant_of else None}
            )
            for number, position in enumerate(ordered, start=1)
        ], numbers

    def _position(self, line_number: int, position: DraftPosition, line: LineCalculation | None) -> HandoverPosition:
        info = self._shop_info(position)
        erp_article, erp_label = ("", "")
        if position.source in (PositionSource.URL, PositionSource.SUPPLIER_OFFER):
            # By the title only: the attribute lines (e.g. «Verpackung: Einzelbeutel») would pick the wrong kind.
            title = next((text.strip() for text in position.description.splitlines() if text.strip()), "")
            erp_article, erp_label = self.divers_articles.choose(title)
        return HandoverPosition(
            line_number=line_number,
            product_reference=position.product_reference,
            source=position.source,
            closing=position.closing,
            description=without_title_gap(position.description),
            details=position.details,
            quantity=position.quantity,
            unit=position.unit,
            colour=position.color,
            finishing=position.finishing,
            finishing_sides=position.finishing_sides,
            variant=_variant(info),
            erp_article=erp_article,
            erp_article_label=erp_label,
            customs_tariff=info.customs_tariff if info is not None else "",
            origin=info.origin if info is not None else "",
            supplier_note=info.supplier_note if info is not None else "",
            unit_price=position.unit_price,
            total=position.total,
            price_source="manual" if position.manual_price is not None else "formula",
            formula_price=position.formula_price,
            cost_price=line.cost_price if line is not None else None,
            margin_percent=line.quoted_margin_percent if line is not None else None,
            memo=line.memo if line is not None else "",
            components=[
                HandoverComponent(
                    position=component.position,
                    reference=component.reference,
                    pkonfig_article=pkonfig_article(
                        erp_article if erp_article and component.group == ComponentGroup.ARTICLE else component.reference
                    ),
                    label=component.label,
                    group=component.group,
                    supplier=component.supplier,
                    supplier_name=component.supplier_name,
                    flat=component.flat,
                    purchase_currency=component.purchase_currency,
                    purchase_price_in_currency=_entered_purchase_price(component),
                    exchange_rate=component.exchange_rate,
                    sales_exchange_rate=_sales_exchange_rate(component),
                    factors=component.factors,
                    purchase_price_per_unit=component.purchase_price_per_unit,
                    cost_price_per_unit=component.cost_price_per_unit,
                    gross_price_per_unit=component.gross_price_per_unit,
                    sales_price_per_unit=component.sales_price_per_unit,
                    discount_percent=component.discount_percent,
                    source=component.source,
                )
                for component in (line.components if line is not None else [])
            ],
        )

    def _shop_info(self, position: DraftPosition) -> ShopArticleInfo | None:
        if position.source != PositionSource.SHOP or not position.product_reference or self.onlineshop_controller is None:
            return None
        return self.onlineshop_controller.article_info(position.product_reference, position.variant_text)

    # The reference documents of the quote with their content: the sources of the supplier positions (files to copy, each once) and an
    # excerpt of the price list of each catalogue position priced from one, named by the quote number and kind. A file that cannot be
    # found is left out (logged).
    def _documents(
        self, extraction_id: str, draft: QuoteDraft, extraction: Extraction, created: datetime
    ) -> list[tuple[HandoverDocument, Path | bytes]]:
        found: dict[Path | str, tuple[str, str, list[int]]] = {}
        for index, position in enumerate(draft.positions):
            kind = DOCUMENT_KINDS.get(position.source)
            if kind is not None and position.supplier_article is not None:
                for name in position.supplier_article.source_files:
                    source = self._source_file(extraction_id, name, extraction)
                    if source is None:
                        logger.warning(f"Reference document {name} of quote {draft.number} not found")
                        continue
                    found.setdefault(source, (kind, name, []))[2].append(index + 1)
            elif position.source == PositionSource.CATALOGUE and position.product_reference and self._price_list_entry(position):
                key = catalogue_key(position.product_reference)
                found.setdefault(f"{key}|{position.finishing}", (PRICE_LIST_KIND, key, []))[2].append(index + 1)
        documents: list[tuple[HandoverDocument, Path | bytes]] = []
        counts: dict[str, int] = {}
        prefix = safe_file_name(draft.number or "ohne-Nummer")
        for source, (kind, name, line_numbers) in found.items():
            counts[kind] = counts.get(kind, 0) + 1
            suffix = "" if counts[kind] == 1 else f"_{counts[kind]}"
            if isinstance(source, Path):
                file = f"{prefix}_{kind}{suffix}{PurePath(source).suffix.lower()}"
                document = HandoverDocument(file=file, kind=kind, original_name=_original_name(name), line_numbers=line_numbers)
                documents.append((document, source))
                continue
            position = draft.positions[line_numbers[0] - 1]
            content = self._price_list_excerpt(position, draft.number, line_numbers, created)
            if content is not None:
                file = f"{prefix}_{kind}{suffix}.pdf"
                documents.append(
                    (HandoverDocument(file=file, kind=kind, original_name="Auszug Preisliste", line_numbers=line_numbers), content)
                )
        return documents

    # The reference documents of the local extensions (see LocalExtension.handover_documents), named like the others.
    def _extension_documents(
        self, draft: QuoteDraft, calculation: QuoteCalculation | None, taken: list[str]
    ) -> list[tuple[HandoverDocument, Path | bytes]]:
        documents: list[tuple[HandoverDocument, Path | bytes]] = []
        prefix = safe_file_name(draft.number or "ohne-Nummer")
        names = set(taken)
        for extra in self.extensions.handover_documents(draft, calculation):
            kind = safe_file_name(extra.kind) or "Dokument"
            file, count = f"{prefix}_{kind}{extra.suffix}", 1
            while file in names:
                count += 1
                file = f"{prefix}_{kind}_{count}{extra.suffix}"
            names.add(file)
            document = HandoverDocument(file=file, kind=extra.kind, original_name=extra.original_name, line_numbers=extra.line_numbers)
            documents.append((document, extra.content))
        return documents

    def _price_list_entry(self, position: DraftPosition) -> bool:
        if self.price_list_controller is None or not position.product_reference:
            return False
        return catalogue_key(position.product_reference) in self.price_list_controller.get_data().catalogue

    def _price_list_excerpt(self, position: DraftPosition, number: str, line_numbers: list[int], created: datetime) -> bytes | None:
        if self.price_list_controller is None or not position.product_reference:
            return None
        data = self.price_list_controller.get_data()
        entry = data.catalogue.get(catalogue_key(position.product_reference))
        supplier = data.suppliers.get(entry.supplier_number) if entry is not None else None
        if entry is None or supplier is None:
            return None
        numbers = {entry.main_article_number, *entry.article_numbers.values()}
        articles = [a for a in data.articles if a.supplier_number == entry.supplier_number and a.article_number in numbers]
        return price_list_excerpt_pdf(entry, supplier, articles, number, line_numbers, position.finishing, created)

    # A source file is stored with the supplier articles, or (an offer read from the customer's mail) is an attachment of the run.
    def _source_file(self, extraction_id: str, name: str, extraction: Extraction) -> Path | None:
        if self.supplier_files_folder is not None:
            stored = self.supplier_files_folder / safe_file_name(extraction_id) / Path(name).name
            if stored.is_file():
                return stored
        if self.requests_folder is not None:
            for mail in extraction.mails:
                for attachment in mail.attachments:
                    if attachment.file_name == name:
                        path = self.requests_folder / mail.id / attachment.stored_name
                        if path.is_file():
                            return path
        return None


# The text line after all positions: a position of its own without article, quantity or price (Positionsart text in enventa).
def _text_position(line_number: int, text: str) -> HandoverPosition:
    return HandoverPosition(
        line_number=line_number,
        product_reference=None,
        source=PositionSource.MANUAL,
        closing=False,
        text_only=True,
        description=text,
        details="",
        quantity=0,
        unit="",
        colour="",
        finishing="",
        finishing_sides=0,
        variant=None,
        unit_price=0,
        total=0,
        price_source="formula",
        formula_price=None,
        cost_price=None,
        margin_percent=None,
        components=[],
    )


# The EK as it is typed into the P-Konfig: a flat amount (e.g. a share of a one-off cost) in whole cents.
def _entered_purchase_price(component: CalculatedComponent) -> float | None:
    price = component.purchase_price_in_currency
    return round(price, 2) if component.flat and price is not None else price


# The rate of a P-Konfig row its sales price is calculated with: the quote rate where the row has one, else the purchase rate.
def _sales_exchange_rate(component: CalculatedComponent) -> float | None:
    if component.purchase_currency.upper() == CHF:
        return 1.0
    return component.sales_exchange_rate or component.exchange_rate or component.factors.get(EXCHANGE_RATE_LABEL)


def _variant(info: ShopArticleInfo | None) -> HandoverVariant | None:
    variant = next((variant for variant in info.variants if variant.sku == info.selected_variant), None) if info is not None else None
    if variant is None:
        return None
    return HandoverVariant(
        sku=variant.sku, colour=variant.colour, supplier_article=variant.supplier_article, order_number=variant.order_number
    )


# Stored files start with the time they were stored ("20261207-101500_offer.pdf"); the original name is the rest.
def _original_name(name: str) -> str:
    head, _, rest = name.partition("_")
    return rest if rest and len(head) == 15 and head[8] == "-" and head.replace("-", "").isdigit() else name


def _line(calculation: QuoteCalculation | None, index: int) -> LineCalculation | None:
    if calculation is None or index >= len(calculation.lines):
        return None
    line = calculation.lines[index]
    return line if line.has_data else None


def _check(
    draft: QuoteDraft, calculation: QuoteCalculation | None, lacks_sales_rep: bool = False, min_margin: float | None = None
) -> HandoverCheck:
    blocking = []
    if not draft.customer.number.strip():
        blocking.append("Kundennummer fehlt")
    if lacks_sales_rep:
        entry = draft.header.sales_rep.strip()
        blocking.append("VK fehlt (Kopfdaten)" + (f": «{entry}» ist keine Person der Mitarbeitendenliste" if entry else ""))
    if not draft.positions:
        blocking.append("keine Positionen")
    unknown_margin: list[HandoverPositionCheck] = []
    without_price: list[HandoverPositionCheck] = []
    # DB of the quote as the total bar computes it: earnings and sales of the positions with a known cost price.
    earnings = 0.0
    costed_sales = 0.0
    for index, position in enumerate(draft.positions):
        line = _line(calculation, index)
        if line is not None and line.cost_price is not None:
            earnings += (position.unit_price - line.cost_price) * position.quantity
            costed_sales += position.total
        unpriced = position.id in draft.positions_without_price
        # Lines with price 0 (e.g. "Drucknebenkosten inklusive", postage at cost) have no margin to check.
        if position.unit_price == 0 and not unpriced:
            continue
        margin = line.quoted_margin_percent if line is not None and not unpriced else None
        item = HandoverPositionCheck(
            position_id=position.id,
            line_number=index + 1,
            product_reference=position.product_reference,
            title=next((text.strip() for text in position.description.splitlines() if text.strip()), ""),
            unit_price=position.unit_price,
            margin_percent=margin,
        )
        if unpriced:
            without_price.append(item)
        elif margin is None:
            unknown_margin.append(item)
    total_margin = round(earnings / costed_sales * 100, 1) if costed_sales > 0 else None
    return HandoverCheck(
        blocking=blocking,
        total_margin_percent=total_margin,
        low_margin=total_margin is not None and min_margin is not None and total_margin < min_margin,
        unknown_margin=unknown_margin,
        without_price=without_price,
        min_margin_percent=min_margin,
    )


PKONFIG_SUFFIX = "_P"


# In the P-Konfig every component is an enventa article with «_P», e.g. 123_45678_P (Tim, 01.12.2026).
def pkonfig_article(reference: str) -> str:
    reference = reference.strip()
    return reference if not reference or reference.endswith(PKONFIG_SUFFIX) else f"{reference}{PKONFIG_SUFFIX}"
