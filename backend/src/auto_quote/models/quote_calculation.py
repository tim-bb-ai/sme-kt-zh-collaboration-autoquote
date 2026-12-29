from enum import StrEnum

from pydantic import BaseModel


# A bottom-up calculation shows how a quote price is built from purchase prices, like the product configurator of an ERP.
# The data lives in data/quote_calculation/calculation.json (git-ignored, it holds purchase prices) and never goes to the model.
# Amounts are in CHF.


class ComponentGroup(StrEnum):
    # The groups of the product configurator (P-Konfig) and its bars per piece. Customs and transport have no values yet (Schritt 1).
    ARTICLE = "article"
    FINISHING = "finishing"
    ANCILLARY = "ancillary"
    CUSTOMS = "customs"
    TRANSPORT = "transport"


# Endings of a row's reference that the P-Konfig replaces with an ERP article (see QuoteCalculationController._erp_references): one-off
# finishing costs (to the step articles of the ancillary costs), handling, and for supplier articles the finishing per piece, the
# transport and the costs per carton.
SETUP_SUFFIX = "_setup"
HANDLING_SUFFIX = "_handling"
FINISHING_SUFFIX = "_finishing"
TRANSPORT_SUFFIX = "_transport"
CARTON_SUFFIX = "_carton"


class CalculationComponent(BaseModel):
    # One position of the calculation: the article itself, its finishing, ancillary costs, transport, ...
    position: int
    reference: str
    label: str
    # Left out in the calculation file: position 10 is the article, the others are finishing (see calculate_component).
    group: ComponentGroup | None = None
    supplier: str = ""
    supplier_name: str = ""
    # Purchase price (EK): taken from list_price less supplier_discount_percent when a list price is given, otherwise purchase_price.
    list_price: float | None = None
    supplier_discount_percent: float = 0.0
    purchase_price: float = 0.0
    # A flat amount (Pauschal) is for the whole order and is spread over the quoted quantity.
    flat: bool = False
    # Factors from purchase price to gross sales price, e.g. {"Kurs": <rate>, "LF": <factor>}.
    factors: dict[str, float] = {}
    # Discount granted to the customer (bb-Rabatt).
    discount_percent: float = 0.0
    # A sales price given as it is (e.g. the online shop's tier price) instead of purchase price × factors; the purchase price then
    # only serves the contribution margin. Per unit, or for the whole order when flat.
    sales_price: float | None = None
    # Shown in the P-Konfig: the purchase price in the supplier's currency and the rate to CHF, when purchase_price is already in CHF
    # (online shop); for price lists the rate is the factor "Kurs" and purchase_price is in purchase_currency.
    purchase_currency: str = "CHF"
    purchase_price_in_currency: float | None = None
    exchange_rate: float | None = None
    # The rate the sales price is calculated with when it is not the purchase rate (the quote rate, e.g. for shop articles): VP brutto
    # = EK in the currency × this rate × LF × AF × IQ, while the cost price (EK CHF) keeps the purchase rate. None: the purchase rate.
    sales_exchange_rate: float | None = None
    # Where the price comes from, e.g. "Shop live", "Shop-Export", "Preisliste".
    source: str = ""
    note: str = ""
    # Pieces of this component per quoted piece; the calculation puts them into the amounts, so a calculated row always has 1.
    quantity: float = 1.0
    # The sales price is fixed (VK fix in the shop): the factors still show the calculation from the purchase price, but do not change
    # the price.
    fixed_price: bool = False
    # The row has a factor of its own and is priced with the sales rate, whatever the source (handling rows): VP brutto = EK ×
    # sales_exchange_rate × LF, while the cost price keeps the purchase rate. The Margen-Obergrenze does not lower the factor.
    fixed_factor: bool = False
    # Identifies the row across recalculations: "<group>|<reference>" for calculated rows, an own id for rows added in the P-Konfig.
    key: str = ""
    # Changed (edited) or added (manual) in the P-Konfig; such rows win over the calculated ones (see apply_component_edits).
    edited: bool = False
    manual: bool = False


class ArticleCalculation(BaseModel):
    components: list[CalculationComponent]
    note: str = ""


class QuoteCalculationData(BaseModel):
    # Keyed by the product reference of the quote line.
    articles: dict[str, ArticleCalculation] = {}


class CalculatedComponent(CalculationComponent):
    purchase_price_per_unit: float
    # Purchase price per unit in CHF (purchase_price_per_unit × the factor "Kurs"); the cost price (Einstand) is their sum.
    cost_price_per_unit: float
    gross_price_per_unit: float
    sales_price_per_unit: float


class LineCalculation(BaseModel):
    product_reference: str | None
    description: str
    quantity: float
    quoted_price: float
    has_data: bool
    note: str = ""
    components: list[CalculatedComponent] = []
    # Einstandspreis, calculated sales price and contribution margin (DB) per unit; None without calculation data.
    cost_price: float | None = None
    calculated_price: float | None = None
    calculated_margin: float | None = None
    calculated_margin_percent: float | None = None
    quoted_margin: float | None = None
    quoted_margin_percent: float | None = None
    # The Memo field of the P-Konfig, filled live by the local extensions (e.g. the CO2 of the calculation); handed over to the ERP.
    memo: str = ""
    # Points to check for this calculation (doubtful prices, the local extensions), shown under «Zu prüfen» until marked done.
    checks: list[str] = []
    # Stock and delivery date of a shop article as the shop shows them today, on the salesperson's screen only.
    shop_info: str = ""


class QuoteCalculation(BaseModel):
    lines: list[LineCalculation]
