from pydantic import BaseModel

from auto_quote.models.quote import QuoteLanguage
from auto_quote.models.quote_calculation import ComponentGroup
from auto_quote.models.quote_draft import DraftHeader, PositionSource


# The handover of a quote to the ERP (enventa): a folder per handover with a JSON file and the quote PDF, which the RPA robot reads
# (a later enventa import can read the same files). First version, to be agreed with the person who looks after the robot.

PACKAGE_FORMAT_VERSION = "5"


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
    # The total margin is below min_margin_percent (local settings); the salesperson confirms the quote before the handover. The rule is
    # for the total only (DB in percent of the quote total, counting the positions with a known cost price), single positions may be
    # lower (Tim, 02.12.2026).
    low_margin: bool = False
    # Priced positions without a known cost price; shown, they do not stop the handover.
    unknown_margin: list[HandoverPositionCheck]
    # Positions without a price (e.g. a free line nobody priced yet); the salesperson confirms them before the handover, they go over
    # with price 0 (Tim, 02.12.2026: a hint is enough, no block).
    without_price: list[HandoverPositionCheck] = []
    min_margin_percent: float | None = None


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
    # Pauschal: the purchase price is for all pieces of the position, otherwise for one piece. A row has no quantity (Tim, 21.12.2026).
    flat: bool
    purchase_currency: str
    # A flat amount in whole cents, as it is typed into the ERP.
    purchase_price_in_currency: float | None
    exchange_rate: float | None
    # The rate the sales price of the row is calculated with (field «Kurs» of the P-Konfig): the quote rate where it applies, else the
    # purchase rate; 1 in CHF. VP brutto = EK in the currency × this rate × factors. None when the currency has no rate.
    sales_exchange_rate: float | None = None
    factors: dict[str, float]
    # Per unit of the position, in CHF; gross is EK × factors before the discount (VP Brutto), sales after it (VP netto).
    purchase_price_per_unit: float
    cost_price_per_unit: float
    gross_price_per_unit: float = 0.0
    sales_price_per_unit: float
    # bb-Rabatt of the row in percent.
    discount_percent: float = 0.0
    source: str


class HandoverVariant(BaseModel):
    sku: str
    colour: str
    supplier_article: str
    order_number: str


# The ERP article of a new supplier article (Tim, 07.12.2026): no new article in enventa, but a «Divers» article of bb's list, by the
# kind of product; the fallback whenever no rule fits. bb's numbers are internal: they live only in the local data/divers_artikel.json
# (git-ignored); without it the position keeps its own reference.
class DiversArticleRule(BaseModel):
    article: str
    label: str
    # Words of the article's name or text (compared without case, as a part of a word) that pick this article; the first rule wins.
    words: list[str]


class DiversArticles(BaseModel):
    rules: list[DiversArticleRule] = []
    fallback: str = ""
    fallback_label: str = ""

    def choose(self, text: str) -> tuple[str, str]:
        text = text.lower()
        for rule in self.rules:
            if any(word.lower() in text for word in rule.words if word.strip()):
                return rule.article, rule.label
        return self.fallback, self.fallback_label


class HandoverPosition(BaseModel):
    line_number: int
    product_reference: str | None
    source: PositionSource
    # Ancillary costs and postage, which come after the articles.
    closing: bool
    # A line with text only (e.g. the myclimate sentence at the end): no article, quantity or price.
    text_only: bool = False
    # Article text in German, one attribute per line as the RPA text rules want it; details is the customer-specific addition.
    description: str
    details: str
    # Line number of the position above whose text this one refers to («Ausführung wie oben, jedoch: …», or no text for another
    # quantity); its description then holds only the differences. None for a position with its own full text.
    variant_of: int | None = None
    quantity: float
    unit: str
    colour: str
    finishing: str
    finishing_sides: int
    # The chosen variant of a shop article (by its colour); None for other positions.
    variant: HandoverVariant | None
    # The ERP article a new supplier article goes in as (a «Divers» article, see DiversArticles); empty for other positions. The P-Konfig
    # row of the article itself then uses it with «_P».
    erp_article: str = ""
    erp_article_label: str = ""
    # Of a shop article, from the shop export: customs tariff number of the variant (Zolltarifnr.), country of origin, and the
    # purchasing note (memo_pkonf), which enventa shows from its article master; empty for other positions.
    customs_tariff: str = ""
    origin: str = ""
    supplier_note: str = ""
    unit_price: float
    total: float
    # "manual" when the salesperson set the price, "formula" when it is the calculated price.
    price_source: str
    formula_price: float | None
    cost_price: float | None
    margin_percent: float | None
    # The Memo field of the P-Konfig as the tool shows it (see LineCalculation.memo); empty: none.
    memo: str = ""
    components: list[HandoverComponent]


# A document of the quote's reference links (Tim, 07.12.2026): the supplier's offer («Angebot»), screenshots of its prices or an excerpt
# of the price list («Preise»),
# named <quote number>_<kind> (a second one of a kind gets _2, ...). The robot puts them into bb's folder of the quote and links them.
class HandoverDocument(BaseModel):
    file: str
    kind: str
    # The file name it was uploaded or received with.
    original_name: str
    # The positions it is the source of.
    line_numbers: list[int]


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
    # DB margin of the whole quote in percent; the salesperson confirmed handing it over below the minimum margin.
    margin_percent: float | None = None
    low_margin_confirmed: bool = False
    customer: HandoverCustomer
    positions: list[HandoverPosition]
    pdf_file: str
    documents: list[HandoverDocument] = []
