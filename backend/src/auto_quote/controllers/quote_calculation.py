from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.price_list import PriceListController
from auto_quote.controllers.supplier_article import SOURCE_OFFER, SOURCE_URL, SupplierArticleController
from auto_quote.errors import MissingQuoteError
from auto_quote.models.extraction import ExtractionDatabase, get_current_draft, get_latest_quote
from auto_quote.models.quote import QuoteLine
from auto_quote.models.quote_calculation import (
    CalculatedComponent,
    CalculationComponent,
    ComponentGroup,
    LineCalculation,
    QuoteCalculation,
    QuoteCalculationData,
)
from auto_quote.models.quote_draft import DraftPosition, PositionSource
from auto_quote.price_lists.calculation import CENT, HUNDRED, apply_component_edits, calculate_components, decimal, round_cent


# Source shown in the P-Konfig for components copied from the ERP's product configurator into the calculation file.
ERP_SOURCE = "ERP-Kalkulation"


class QuoteCalculationController:
    """Shows how the price of each quote line is built from purchase prices: purchase price per unit, factors to the gross sales price,
    customer discount, cost price (Einstandspreis) and contribution margin, for the calculated and for the quoted price.

    A line is calculated from the calculation file when it has an entry there (a calculation copied from the ERP), otherwise from the
    online shop (see OnlineshopController) or the supplier price lists (see PriceListController) with the finishing the quote chose."""

    def __init__(
        self,
        extraction_database: ExtractionDatabase,
        data_file: Path,
        price_list_controller: PriceListController | None = None,
        onlineshop_controller: OnlineshopController | None = None,
        supplier_article_controller: SupplierArticleController | None = None,
    ):
        self.extraction_database = extraction_database
        self.data_file = data_file
        self.price_list_controller = price_list_controller
        self.onlineshop_controller = onlineshop_controller
        self.supplier_article_controller = supplier_article_controller

    async def get_quote_calculation(self, extraction_id: str) -> QuoteCalculation:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        quote = get_latest_quote(extraction)
        if quote is None:
            raise MissingQuoteError(f"Extraction {extraction.id} has no quote")
        data = self._read_data()
        # Lines of the draft carry the colour the salesperson chose; it picks the shop variant as it does for the price.
        draft = get_current_draft(extraction)
        positions = list(draft.positions) if draft is not None else []
        lines = []
        for index, line in enumerate(quote.lines):
            position = positions[index] if index < len(positions) else None
            supplier_line = self._supplier_line(line, position) if position is not None else None
            if supplier_line is not None:
                lines.append(supplier_line)
            else:
                lines.append(
                    self._calculate_line(
                        line,
                        data,
                        position.variant_text if position is not None else line.details,
                        position.component_edits if position is not None else [],
                    )
                )
        return QuoteCalculation(lines=lines)

    # A position from «URL mit Screenshot» or «Lieferantenofferte» is calculated from the supplier article it carries.
    def _supplier_line(self, line: QuoteLine, position: DraftPosition) -> LineCalculation | None:
        labels = {PositionSource.URL: SOURCE_URL, PositionSource.SUPPLIER_OFFER: SOURCE_OFFER}
        if position.supplier_article is None or position.source not in labels or self.supplier_article_controller is None:
            return None
        priced = self.supplier_article_controller.price(position.supplier_article, line.quantity, labels[position.source])
        return line_calculation(line, apply_component_edits(priced.components, position.component_edits, line.quantity), priced.note)

    # One line, e.g. a draft position with the values the P-Konfig tries out; variant_text names the colour (details and colour).
    def calculate_line(self, line: QuoteLine, variant_text: str, edits: list[CalculationComponent] | None = None) -> LineCalculation:
        return self._calculate_line(line, self._read_data(), variant_text, edits or [])

    # Read on every request, so a changed calculation file shows without restarting the app.
    def _read_data(self) -> QuoteCalculationData:
        if not self.data_file.is_file():
            return QuoteCalculationData()
        return QuoteCalculationData.model_validate_json(self.data_file.read_text(encoding="utf-8"))

    def _calculate_line(
        self, line: QuoteLine, data: QuoteCalculationData, variant_text: str, edits: list[CalculationComponent]
    ) -> LineCalculation:
        reference = line.product_reference or ""
        article = data.articles.get(reference)
        components: list[CalculatedComponent] | None = None
        note = ""
        cost_complete = True
        if article is not None and article.components:
            components = [
                component.model_copy(update={"source": component.source or ERP_SOURCE})
                for component in calculate_components(article.components, line.quantity)
            ]
            note = article.note
        elif (
            reference
            and self.onlineshop_controller is not None
            and (
                shop_calculation := self.onlineshop_controller.calculate(
                    reference, line.quantity, line.finishing, line.finishing_sides, variant_text
                )
            )
            is not None
        ):
            components = shop_calculation.components
            note = shop_calculation.note
            cost_complete = shop_calculation.cost_complete
        elif reference and self.price_list_controller is not None:
            components = self.price_list_controller.calculate(reference, line.quantity, line.finishing, line.finishing_sides)
            note = self.price_list_controller.provisional_note(reference)
        return line_calculation(line, apply_component_edits(components or [], edits, line.quantity), note, cost_complete)


# The calculation of a line from its components: cost price (Einstand), calculated price and contribution margin per unit.
def line_calculation(line: QuoteLine, components: list[CalculatedComponent], note: str = "", cost_complete: bool = True) -> LineCalculation:
    title = next((text.strip() for text in line.description.splitlines() if text.strip()), "")
    components = _numbered(components)
    if not components:
        return LineCalculation(
            product_reference=line.product_reference,
            description=title,
            quantity=line.quantity,
            quoted_price=line.unit_price,
            has_data=False,
        )

    cost_price = sum((decimal(component.cost_price_per_unit) for component in components), Decimal(0))
    calculated_price = sum((decimal(component.sales_price_per_unit) for component in components), Decimal(0))
    quoted_price = round_cent(decimal(line.unit_price))
    if not cost_complete:
        # A purchase price in a currency without exchange rate: the sales side is right, the cost price and the margin are not known.
        return LineCalculation(
            product_reference=line.product_reference,
            description=title,
            quantity=line.quantity,
            quoted_price=float(quoted_price),
            has_data=True,
            note=note,
            components=components,
            calculated_price=float(calculated_price),
        )
    return LineCalculation(
        product_reference=line.product_reference,
        description=title,
        quantity=line.quantity,
        quoted_price=float(quoted_price),
        has_data=True,
        note=note,
        components=components,
        cost_price=float(cost_price),
        calculated_price=float(calculated_price),
        calculated_margin=float(calculated_price - cost_price),
        calculated_margin_percent=_margin_percent(calculated_price, cost_price),
        quoted_margin=float(quoted_price - cost_price),
        quoted_margin_percent=_margin_percent(quoted_price, cost_price),
    )


def _margin_percent(price: Decimal, cost_price: Decimal) -> float | None:
    if price == 0:
        return None
    return float(((price - cost_price) / price * HUNDRED).quantize(CENT, rounding=ROUND_HALF_UP))


POSITION_STEP = 10
GROUP_ORDER = [ComponentGroup.ARTICLE, ComponentGroup.FINISHING, ComponentGroup.ANCILLARY, ComponentGroup.CUSTOMS, ComponentGroup.TRANSPORT]


# The positions of the P-Konfig count up in steps of 10 (10, 20, 30, ...) over all its components (Tim, 01.12.2026), group by group.
def _numbered(components: list[CalculatedComponent]) -> list[CalculatedComponent]:
    ordered = sorted(
        components,
        key=lambda component: (
            GROUP_ORDER.index(component.group) if component.group in GROUP_ORDER else len(GROUP_ORDER),
            component.position,
        ),
    )
    return [component.model_copy(update={"position": (index + 1) * POSITION_STEP}) for index, component in enumerate(ordered)]
