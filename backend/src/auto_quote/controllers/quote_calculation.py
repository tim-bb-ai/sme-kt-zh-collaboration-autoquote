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
from auto_quote.models.quote_draft import DraftPosition, PkonfigArticles, PkonfigAutomatic, PositionSource, SetupArticleRule
from auto_quote.price_lists.calculation import CENT, HUNDRED, apply_component_edits, calculate_components, decimal, round_cent


# Source shown in the P-Konfig for components copied from the ERP's product configurator into the calculation file.
ERP_SOURCE = "ERP-Kalkulation"
# Every position has a P-Konfig (Tim, 03.12.2026), also one without a calculation (e.g. ancillary costs, postage, a free line): it gets
# a row of its own with the price it has; its cost is unknown until the salesperson enters the EK in that row.
OWN_ROW_SOURCE = "Offertzeile"
OWN_ROW_NOTE = "Keine Kalkulation hinterlegt: EK in dieser Zeile erfassen"
OWN_ROW_KEY = f"{ComponentGroup.ARTICLE}|own"
AUTOMATIC_SOURCE = "P-Konfig"
AUTOMATIC_POSITION = 900
ARTICLE_PLACEHOLDER = "{article}"
# Endings of the rows the online shop and the price lists give a finishing's one-off costs and handling (e.g. "<technique>_setup").
SETUP_SUFFIX = "_setup"
HANDLING_SUFFIX = "_handling"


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
        pkonfig_articles_file: Path | None = None,
    ):
        self.extraction_database = extraction_database
        self.data_file = data_file
        self.price_list_controller = price_list_controller
        self.onlineshop_controller = onlineshop_controller
        self.supplier_article_controller = supplier_article_controller
        self.pkonfig_articles_file = pkonfig_articles_file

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
        return self.complete_line(line, priced.components, position.component_edits, priced.note)

    # The P-Konfig of a line from its calculated rows: the row of its own when it has none, the rows every P-Konfig has (or every
    # food article), then the rows the salesperson changed or added.
    def complete_line(
        self,
        line: QuoteLine,
        components: list[CalculatedComponent],
        edits: list[CalculationComponent],
        note: str = "",
        cost_complete: bool = True,
    ) -> LineCalculation:
        settings = self._pkonfig_articles()
        rows = self._erp_references(list(components), line.quantity, settings) or _own_row(line)
        rows += self._automatic_rows(line, rows, settings)
        rows = apply_component_edits(rows, edits, line.quantity)
        # The row of its own has no EK until the salesperson enters one: until then the cost and the margin are not known.
        if any(row.key == OWN_ROW_KEY and not row.edited for row in rows):
            cost_complete = False
        return line_calculation(line, rows, note, cost_complete)

    def _automatic_rows(self, line: QuoteLine, rows: list[CalculatedComponent], settings: PkonfigArticles) -> list[CalculatedComponent]:
        wanted = [article for article in settings.articles if article.automatic != PkonfigAutomatic.NEVER]
        if not wanted:
            return []
        reference = (line.product_reference or "").strip()
        is_food = any(article.automatic == PkonfigAutomatic.FOOD for article in wanted) and self._is_food(reference, settings)
        present = {row.reference.removesuffix("_P") for row in rows}
        added = []
        for index, article in enumerate(wanted):
            if article.automatic == PkonfigAutomatic.FOOD and not is_food:
                continue
            article_reference = article.reference.replace(ARTICLE_PLACEHOLDER, reference)
            if article_reference in present:
                continue
            added.append(
                CalculationComponent(
                    position=AUTOMATIC_POSITION + index,
                    reference=article_reference,
                    label=article.label,
                    group=article.group,
                    flat=article.flat,
                    purchase_price=article.purchase_price,
                    factors=dict(article.factors),
                    purchase_currency=article.currency,
                    source=AUTOMATIC_SOURCE,
                    note=article.note,
                )
            )
        return calculate_components(added, line.quantity) if added else []

    # The ERP article numbers of the one-off finishing costs and the handling instead of the online shop's codes, so the P-Konfig names
    # the articles the ERP has; the row keeps its key, so changes the salesperson made to it still apply.
    def _erp_references(self, rows: list[CalculatedComponent], quantity: float, settings: PkonfigArticles) -> list[CalculatedComponent]:
        known = {article.reference for article in settings.articles}
        mapped = []
        for row in rows:
            reference = ""
            if row.reference.endswith(SETUP_SUFFIX) and settings.setup_rules:
                reference = self._setup_article(row, quantity, settings, known)
            elif row.reference.endswith(HANDLING_SUFFIX) and settings.handling_article:
                reference = settings.handling_article
            mapped.append(row.model_copy(update={"reference": reference}) if reference else row)
        return mapped

    def _setup_article(self, row: CalculatedComponent, quantity: float, settings: PkonfigArticles, known: set[str]) -> str:
        code = row.reference.removesuffix(SETUP_SUFFIX)
        technique = self.onlineshop_controller.get_index().techniques.get(code) if self.onlineshop_controller is not None else None
        text = " ".join([code, technique.technique if technique is not None else "", row.label]).casefold()
        default = next((rule for rule in settings.setup_rules if not rule.words), settings.setup_rules[-1])
        rule = next((rule for rule in settings.setup_rules if any(word.casefold() in text for word in rule.words)), default)
        # A one-off cost is spread over the quantity: its amount is the price per piece times the pieces.
        amount = round_cent(decimal(row.gross_price_per_unit) * decimal(quantity if quantity > 0 else 1))
        if amount == 0:
            step = rule.prefix + settings.setup_included_suffix
        else:
            step = rule.prefix + f"{int(amount):03d}" if amount == amount.to_integral_value() and amount < 1000 else ""
        if step in known:
            return step
        return _other_setup_article(rule, settings, known) or _other_setup_article(default, settings, known)

    def _is_food(self, reference: str, settings: PkonfigArticles) -> bool:
        if not reference or not settings.food_categories or self.onlineshop_controller is None:
            return False
        article = self.onlineshop_controller.find_article(reference)
        if article is None:
            return False
        return any(category.startswith(prefix) for category in article.categories for prefix in settings.food_categories)

    # Read on every request like the calculation file, so a changed list shows without restarting the app.
    def _pkonfig_articles(self) -> PkonfigArticles:
        if self.pkonfig_articles_file is None or not self.pkonfig_articles_file.is_file():
            return PkonfigArticles()
        return PkonfigArticles.model_validate_json(self.pkonfig_articles_file.read_text(encoding="utf-8"))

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
        return self.complete_line(line, components or [], edits, note, cost_complete)


def _other_setup_article(rule: SetupArticleRule, settings: PkonfigArticles, known: set[str]) -> str:
    article = rule.other or rule.prefix + settings.setup_other_suffix
    return article if article in known else ""


# The row of its own of a line without a calculation: the line's article with the price the line has, EK still to be entered.
def _own_row(line: QuoteLine) -> list[CalculatedComponent]:
    title = next((text.strip() for text in line.description.splitlines() if text.strip()), "")
    row = CalculationComponent(
        position=10,
        reference=(line.product_reference or "").strip(),
        label=title,
        group=ComponentGroup.ARTICLE,
        sales_price=line.unit_price,
        # The price stays when the salesperson enters the EK; only cost and margin follow.
        fixed_price=True,
        source=OWN_ROW_SOURCE,
        note=OWN_ROW_NOTE,
        key=OWN_ROW_KEY,
    )
    return calculate_components([row], line.quantity)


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

    # The rows carry all decimals; only the sums are rounded to the cent (Tim, 03.12.2026).
    cost_price = round_cent(sum((decimal(component.cost_price_per_unit) for component in components), Decimal(0)))
    calculated_price = round_cent(sum((decimal(component.sales_price_per_unit) for component in components), Decimal(0)))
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
