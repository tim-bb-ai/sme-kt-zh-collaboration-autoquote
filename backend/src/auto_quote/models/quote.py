from enum import StrEnum

from pydantic import BaseModel


CURRENCY = "CHF"


class QuoteLanguage(StrEnum):
    ENGLISH = "en"
    FRENCH = "fr"
    GERMAN = "de"
    ITALIAN = "it"


# The currency the customer documents show. The app calculates in CHF; for EUR, GBP and USD the PDF converts with bb's quote rates
# (Tim, 01.12. and 02.12.2026).
class QuoteCurrency(StrEnum):
    CHF = "CHF"
    EUR = "EUR"
    GBP = "GBP"
    USD = "USD"


class QuoteLineType(StrEnum):
    PRODUCT = "product"
    EXTRA = "extra"
    # Text only, without article, quantity and price (e.g. a separator); made for the output, never by the model.
    TEXT = "text"


class QuoteLine(BaseModel):
    type: QuoteLineType
    product_reference: str | None
    description: str
    quantity: float
    unit: str
    unit_price: float
    total: float
    # Customer-specific addition printed below the catalogue description, e.g. the finishing.
    details: str = ""
    # Finishing chosen for an article priced from a supplier price list (id of the supplier's finishing option) and the printed sides;
    # kept so the calculation of the line can be shown again. Empty for other lines.
    finishing: str = ""
    finishing_sides: int = 0
    # Article colour the request asks for in this line (e.g. «Blau»); the text then names only that colour («Farben: Blau»).
    colour: str = ""
    # The request names no quantity for this article; it has the one of the first article with its own (Tim, 21.12.2026).
    quantity_taken: bool = False
    # The request orders this article in several colours together, each with its own quantity (Tim, 21.12.2026); tier_quantity is then
    # the total whose price tier counts, 0 when the line's own quantity does (see utils/order_tiers.py).
    colours_together: bool = False
    tier_quantity: float = 0
    # The total of the colours finished alike, which share one setup (Tim, 21.12.2026: the setup counts once per print colour).
    setup_quantity: float = 0

    # The text that picks the variant of a shop article: its colour and its details.
    @property
    def variant_text(self) -> str:
        return f"Artikelfarbe {self.colour}\n{self.details}" if self.colour else self.details


# A product the customer asks for that is not in the catalogue; the salesperson looks for it (see QuoteDraft.review_items).
class MissingProduct(BaseModel):
    description: str
    quantity: float = 0
    quantity_taken: bool = False
    # What the reply mail tells the customer about its quantity once the salesperson added the article.
    customer_note: str = ""


# A shop article offered instead (ShopAlert): name, shop price for the customer's quantity, minimum quantity, stock and shop link.
class ShopAlternative(BaseModel):
    product_reference: str
    name: str
    price: float | None = None
    min_quantity: float | None = None
    stock: str = ""
    link: str = ""
    reason: str = ""


# A shop article the customer cannot get as asked: a quantity below the shop's minimum, or more than the supplier has in stock
# where the PIM keeps the stock. The view shows it as a pop-up with the reason and the two most similar articles (Tim, 14.12.2026).
class ShopAlert(BaseModel):
    product_reference: str
    title: str
    # The quantity the customer asked for.
    quantity: float = 0
    reason: str
    alternatives: list[ShopAlternative] = []


class Quote(BaseModel):
    customer: str
    title: str
    scope_of_work: str
    terms: str
    lines: list[QuoteLine]
    total: float
    # Quotes stored before the language was recorded are read as English.
    language: QuoteLanguage = QuoteLanguage.ENGLISH
    currency: QuoteCurrency = QuoteCurrency.CHF
    # Filled for a quote template (see QuoteTemplate); empty in quotes stored before, which the default layout does not need.
    company: str = ""
    contact: str = ""
    salutation: str = ""
    number: str = ""
    address: list[str] = []
    # Zahlung and Lieferung as chosen in the header fields of the draft (Liefertext 1 and 2); printed in the template's info block
    # where a block names them (TemplateInfoBlock.field), otherwise the template's own lines (Tim, 02.12.2026).
    payment_terms: str = ""
    delivery_texts: list[str] = []
    # The salesperson of the header (VK): name, phone and email, printed as «Kundenbetreuung» and signature instead of the
    # template's lines. Not translated.
    sales_contact: list[str] = []
    # The salesperson's function from the staff list, printed below the signature.
    sales_function: str = ""
    # The notice the quote template prints below the positions is left out (e.g. a local extension finds it does not apply).
    notice_hidden: bool = False
    # Not printed: what the model could not put in the quote, for the salesperson.
    missing_products: list[MissingProduct] = []
    questions_for_sales: list[str] = []
    # Not printed: what the reply mail tells the customer about the quote, e.g. that it is made for the shop's minimum quantity.
    customer_notes: list[str] = []
    # Not printed: shop articles the customer cannot get as asked, shown to the salesperson as a pop-up.
    shop_alerts: list[ShopAlert] = []
