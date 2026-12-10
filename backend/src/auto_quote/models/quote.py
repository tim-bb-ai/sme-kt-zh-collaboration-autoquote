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


# A product the customer asks for that is not in the catalogue; the salesperson looks for it (see QuoteDraft.review_items).
class MissingProduct(BaseModel):
    description: str
    quantity: float = 0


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
