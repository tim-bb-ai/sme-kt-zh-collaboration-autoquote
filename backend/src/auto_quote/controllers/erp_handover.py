import json
from datetime import datetime
from pathlib import Path

from loguru import logger

from auto_quote.controllers.extraction import ExtractionController
from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.quote_calculation import QuoteCalculationController
from auto_quote.controllers.quote_draft import QuoteDraftController
from auto_quote.errors import ConflictError
from auto_quote.models.erp_handover import (
    MIN_MARGIN_PERCENT,
    HandoverCheck,
    HandoverComponent,
    HandoverCustomer,
    HandoverPackage,
    HandoverPosition,
    HandoverPositionCheck,
    HandoverRequest,
    HandoverVariant,
)
from auto_quote.models.extraction import ExtractionDatabase
from auto_quote.models.quote_calculation import LineCalculation, QuoteCalculation
from auto_quote.models.quote_draft import DraftPosition, HandoverRecord, PositionSource, QuoteDraft


PACKAGE_FILE_NAME = "offerte.json"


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
    ):
        self.extraction_database = extraction_database
        self.quote_draft_controller = quote_draft_controller
        self.calculation_controller = calculation_controller
        self.extraction_controller = extraction_controller
        self.handover_folder = handover_folder
        self.onlineshop_controller = onlineshop_controller

    async def check(self, extraction_id: str) -> HandoverCheck:
        draft = await self.quote_draft_controller.get_draft(extraction_id)
        calculation = await self._calculation(extraction_id, draft)
        return _check(draft, calculation, self._needs_sales_rep())

    async def hand_over(self, extraction_id: str, request: HandoverRequest) -> QuoteDraft:
        draft = await self.quote_draft_controller.get_draft(extraction_id)
        calculation = await self._calculation(extraction_id, draft)
        check = _check(draft, calculation, self._needs_sales_rep())
        if check.blocking:
            raise ConflictError("Die Offerte kann noch nicht ins enventa: " + "; ".join(check.blocking))
        if check.low_margin and not request.confirm_low_margin:
            raise ConflictError(f"Total unter {MIN_MARGIN_PERCENT:g} % DB, bitte bestätigen")
        if check.without_price and not request.confirm_without_price:
            raise ConflictError(f"{len(check.without_price)} Position(en) ohne Preis, bitte bestätigen")

        created = datetime.now()
        folder = self._new_folder(draft.number, created)
        pdf_name = f"Offerte_{draft.number}.pdf"
        pdf = await self.extraction_controller.render_quote_pdf(extraction_id)
        customer = draft.customer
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
            positions=[self._position(index + 1, position, _line(calculation, index)) for index, position in enumerate(draft.positions)],
            pdf_file=pdf_name,
        )
        folder.mkdir(parents=True)
        (folder / pdf_name).write_bytes(pdf)
        # The JSON file comes last and appears at once (written under another name, then renamed), so the robot never reads half a file.
        partial = folder / f"{PACKAGE_FILE_NAME}.part"
        partial.write_text(json.dumps(package.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")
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
    def _needs_sales_rep(self) -> bool:
        staff_directory = self.extraction_controller.staff_directory
        return staff_directory is not None and bool(staff_directory.members())

    async def _calculation(self, extraction_id: str, draft: QuoteDraft) -> QuoteCalculation | None:
        if not draft.positions:
            return None
        return await self.calculation_controller.get_quote_calculation(extraction_id)

    # One folder per handover: <quote number>_<date>-<time>; a second handover of the same quote gets its own folder.
    def _new_folder(self, number: str, created: datetime) -> Path:
        name = f"{number or 'ohne-Nummer'}_{created:%Y%m%d-%H%M%S}"
        folder = self.handover_folder / name
        suffix = 2
        while folder.exists():
            folder = self.handover_folder / f"{name}_{suffix}"
            suffix += 1
        return folder

    def _position(self, line_number: int, position: DraftPosition, line: LineCalculation | None) -> HandoverPosition:
        return HandoverPosition(
            line_number=line_number,
            product_reference=position.product_reference,
            source=position.source,
            closing=position.closing,
            description=position.description,
            details=position.details,
            quantity=position.quantity,
            unit=position.unit,
            colour=position.color,
            finishing=position.finishing,
            finishing_sides=position.finishing_sides,
            variant=self._variant(position),
            unit_price=position.unit_price,
            total=position.total,
            price_source="manual" if position.manual_price is not None else "formula",
            formula_price=position.formula_price,
            cost_price=line.cost_price if line is not None else None,
            margin_percent=line.quoted_margin_percent if line is not None else None,
            components=[
                HandoverComponent(
                    position=component.position,
                    reference=component.reference,
                    pkonfig_article=pkonfig_article(component.reference),
                    label=component.label,
                    group=component.group,
                    supplier=component.supplier,
                    supplier_name=component.supplier_name,
                    flat=component.flat,
                    purchase_currency=component.purchase_currency,
                    purchase_price_in_currency=component.purchase_price_in_currency,
                    exchange_rate=component.exchange_rate,
                    factors=component.factors,
                    purchase_price_per_unit=component.purchase_price_per_unit,
                    cost_price_per_unit=component.cost_price_per_unit,
                    sales_price_per_unit=component.sales_price_per_unit,
                    source=component.source,
                )
                for component in (line.components if line is not None else [])
            ],
        )

    def _variant(self, position: DraftPosition) -> HandoverVariant | None:
        if position.source != PositionSource.SHOP or not position.product_reference or self.onlineshop_controller is None:
            return None
        info = self.onlineshop_controller.article_info(position.product_reference, position.variant_text)
        variant = next((variant for variant in info.variants if variant.sku == info.selected_variant), None) if info is not None else None
        if variant is None:
            return None
        return HandoverVariant(
            sku=variant.sku, colour=variant.colour, supplier_article=variant.supplier_article, order_number=variant.order_number
        )


def _line(calculation: QuoteCalculation | None, index: int) -> LineCalculation | None:
    if calculation is None or index >= len(calculation.lines):
        return None
    line = calculation.lines[index]
    return line if line.has_data else None


def _check(draft: QuoteDraft, calculation: QuoteCalculation | None, needs_sales_rep: bool = False) -> HandoverCheck:
    blocking = []
    if not draft.customer.number.strip():
        blocking.append("Kundennummer fehlt")
    if needs_sales_rep and not draft.header.sales_rep.strip():
        blocking.append("VK fehlt (Kopfdaten)")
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
        low_margin=total_margin is not None and total_margin < MIN_MARGIN_PERCENT,
        unknown_margin=unknown_margin,
        without_price=without_price,
    )


PKONFIG_SUFFIX = "_P"


# In the P-Konfig every component is an enventa article with «_P», e.g. 123_45678_P (Tim, 01.12.2026).
def pkonfig_article(reference: str) -> str:
    reference = reference.strip()
    return reference if not reference or reference.endswith(PKONFIG_SUFFIX) else f"{reference}{PKONFIG_SUFFIX}"
