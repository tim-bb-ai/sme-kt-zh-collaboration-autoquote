from pydantic import BaseModel

from auto_quote.models.quote import QuoteLanguage
from auto_quote.models.quote_calculation import ComponentGroup
from auto_quote.models.quote_draft import DraftHeader, PositionSource


# The handover of a quote to the ERP (enventa): a folder per handover with a JSON file and the quote PDF, which the RPA robot reads
# (a later enventa import can read the same files). First version, to be agreed with the person who looks after the robot.

PACKAGE_FORMAT_VERSION = "2"
# Below this margin (DB in percent of the quote total, counting the positions with a known cost price) the salesperson confirms the
# quote before the handover. The rule is for the total only, single positions may be lower (Tim, 02.12.2026).
MIN_MARGIN_PERCENT = 30.0


class HandoverPositionCheck(BaseModel):
    position_id: str
    line_number: int
    product_reference: str | None
    title: str
    unit_price: float
    # None when the cost price is not known (no calculation for the article, or a purchase price without exchange rate).
    margin_percent: float | None


class HandoverCheck(BaseModel):
    # Reasons the quote cannot go to the ERP yet, in German for the salesperson (e.g. no customer number); empty when it can.
    blocking: list[str]
    # DB margin of the whole quote in percent, as the total bar shows it; None when no position has a known cost price.
    total_margin_percent: float | None = None
    # The total margin is below MIN_MARGIN_PERCENT; the salesperson confirms the quote before the handover.
    low_margin: bool = False
    # Priced positions without a known cost price; shown, they do not stop the handover.
    unknown_margin: list[HandoverPositionCheck]
    # Positions without a price (e.g. a free line nobody priced yet); the salesperson confirms them before the handover, they go over
    # with price 0 (Tim, 02.12.2026: a hint is enough, no block).
    without_price: list[HandoverPositionCheck] = []
    min_margin_percent: float = MIN_MARGIN_PERCENT


class HandoverRequest(BaseModel):
    # The salesperson saw that the total margin is below the minimum and hands the quote over anyway.
    confirm_low_margin: bool = False
    # The salesperson saw the positions without a price and hands the quote over anyway.
    confirm_without_price: bool = False


class HandoverCustomer(BaseModel):
    number: str
    company: str
    contact: str
    salutation: str
    street: str
    postal_city: str
    email: str
    phone: str


class HandoverComponent(BaseModel):
    position: int
    reference: str
    # The article of the P-Konfig row in enventa: the article number with «_P» (only used in the P-Konfig).
    pkonfig_article: str = ""
    label: str
    group: ComponentGroup | None
    supplier: str
    supplier_name: str
    flat: bool
    purchase_currency: str
    purchase_price_in_currency: float | None
    exchange_rate: float | None
    factors: dict[str, float]
    # Per unit of the position, in CHF.
    purchase_price_per_unit: float
    cost_price_per_unit: float
    sales_price_per_unit: float
    source: str


class HandoverVariant(BaseModel):
    sku: str
    colour: str
    supplier_article: str
    order_number: str


class HandoverPosition(BaseModel):
    line_number: int
    product_reference: str | None
    source: PositionSource
    # Ancillary costs and postage, which come after the articles.
    closing: bool
    # Article text in German, one attribute per line as the RPA text rules want it; details is the customer-specific addition.
    description: str
    details: str
    quantity: float
    unit: str
    colour: str
    finishing: str
    finishing_sides: int
    # The chosen variant of a shop article (by its colour); None for other positions.
    variant: HandoverVariant | None
    unit_price: float
    total: float
    # "manual" when the salesperson set the price, "formula" when it is the calculated price.
    price_source: str
    formula_price: float | None
    cost_price: float | None
    margin_percent: float | None
    components: list[HandoverComponent]


class HandoverPackage(BaseModel):
    format_version: str = PACKAGE_FORMAT_VERSION
    created_at: str
    quote_number: str
    title: str
    # Kopfdaten of the enventa offer: Liefertext 1 and 2, Zahlung, VK and ABW (see DraftHeader).
    header: DraftHeader = DraftHeader()
    # Language of the customer documents; the texts in this file are German.
    language: QuoteLanguage
    # The prices in this file are in CHF, also when the PDF shows another currency (Tim, 02.12.2026: in CHF for now, to be clarified).
    currency: str = "CHF"
    total: float
    # DB margin of the whole quote in percent; the salesperson confirmed handing it over below MIN_MARGIN_PERCENT.
    margin_percent: float | None = None
    low_margin_confirmed: bool = False
    customer: HandoverCustomer
    positions: list[HandoverPosition]
    pdf_file: str
