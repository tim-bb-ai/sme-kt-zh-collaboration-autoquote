import re
from enum import StrEnum

from pydantic import BaseModel, Field, computed_field

from auto_quote.models.quote import Quote, QuoteCurrency, QuoteLanguage, QuoteLine, QuoteLineType, ShopAlert
from auto_quote.models.quote_calculation import CalculationComponent, ComponentGroup, LineCalculation
from auto_quote.models.supplier_article import SourceCheck, SupplierArticleData
from auto_quote.onlineshop.search import ShopArticleInfo, ShopSearchResult


# A quote draft is the quote the salesperson works on in the one-screen view: every position can be edited directly, without asking
# the model. It starts as a copy of the model's quote and is the quote printed and mailed from then on (see Extraction.draft).

PRICE_DECIMALS = 2
# Marks the size in the variant text (see DraftPosition.variant_text and OnlineshopController._choose_variant).
SIZE_PREFIX = "Grösse:"


class PositionSource(StrEnum):
    # An article of the online shop, priced as the shop's configurator does.
    SHOP = "shop"
    # A product of the catalogue or of a supplier price list.
    CATALOGUE = "catalogue"
    # A supplier article entered by its URL and price screenshots (step 2 of the new view).
    URL = "url"
    # A position from a supplier's offer, PDF or Excel (step 3 of the new view).
    SUPPLIER_OFFER = "supplier_offer"
    # A line without an article, e.g. ancillary costs or postage, or a position typed in by hand.
    MANUAL = "manual"


class ReviewKind(StrEnum):
    # A product of the request that is not in the shop or catalogue; suggestions are shop articles that come close.
    MISSING_PRODUCT = "missing_product"
    # The model did not want to guess and asks the salesperson.
    QUESTION_FOR_SALES = "question_for_sales"
    # A question of the customer to answer in the reply (e.g. price tiers, delivery time).
    CUSTOMER_QUESTION = "customer_question"
    # A further mail of the customer came after the quote was made; the positions may need a change.
    NEW_MAIL = "new_mail"


# One point of the "Zu prüfen" list of the one-screen view. It stays until the salesperson marks it done (or takes a suggestion).
class ReviewItem(BaseModel):
    id: str
    kind: ReviewKind
    text: str
    quantity: float = 0
    suggestions: list[ShopSearchResult] = []
    resolved: bool = False
    # Goes to QuoteDraft.customer_notes when a position answers the point (see MissingProduct.customer_note).
    customer_note: str = ""
    # The point is about which customer the quote is for; another customer number answers it.
    about_customer: bool = False


class DraftCustomer(BaseModel):
    # The customer number of the ERP; typed in by hand for now (Tim, 30.11.2026), needed before the quote goes to the ERP.
    number: str = ""
    company: str = ""
    # The second company line of the customer list (Firma 2), printed below the company when there is one (Tim, 14.12.2026).
    company_2: str = ""
    contact: str = ""
    # The salutation line of the letter, e.g. "Guten Tag Herr Muster".
    salutation: str = ""
    street: str = ""
    postal_city: str = ""
    email: str = ""
    phone: str = ""


# The header fields of an enventa offer (Kopfdaten, see bb's Anleitung Angebote): delivery texts, payment terms and the people in
# charge. Each is picked from the lists in ErpHeaderOptions or typed in by hand.
class DraftHeader(BaseModel):
    # Liefertext 1 (required in enventa) and 2, e.g. the delivery time and a note on the stock.
    delivery_text_1: str = ""
    delivery_text_2: str = ""
    # Zahlung: the customer's payment terms; the default of ErpHeaderOptions when the customer has none.
    payment_terms: str = ""
    # VK (Vertreter, customer care; required) and ABW (Zuständig, order handling).
    sales_rep: str = ""
    handler: str = ""
    # Status of the offer (Offen, Erhalten, Verloren ...) and Lieferung (Frei Haus, nach Aufwand) as enventa has them (Tim, 07.12.2026).
    status: str = ""
    delivery_terms: str = ""
    # Liefertext 1 as the tool picked it from the shop's delivery time (Tim, 14.12.2026: the salesperson only confirms); it follows the
    # positions until the salesperson chooses a text. The note says why, so nobody has to look it up in the shop.
    delivery_text_auto: bool = False
    delivery_text_note: str = ""
    # The positions the pick was made for: the text changes with them, not with the day the quote is opened. Empty in older quotes.
    delivery_text_basis: str = ""


# A Liefertext for delivery times up to a number of days (calendar days, as the shop counts them); the first rule that fits wins.
class DeliveryTextRule(BaseModel):
    max_days: int
    text: str


# The choices of the header fields as enventa offers them. bb's lists are internal (names, its own carrier customer number): they live
# only in the local data/kopfdaten.json (git-ignored); without it the fields are typed in by hand.
class ErpHeaderOptions(BaseModel):
    delivery_texts_1: list[str] = []
    delivery_texts_2: list[str] = []
    payment_terms: list[str] = []
    # Fallback names for VK and ABW while the staff list has nobody in the areas below.
    staff: list[str] = []
    # The choices for VK (sales rep) and ABW (handler): the people of these areas in bb's staff list (Tim, 02.12.2026).
    sales_rep_areas: list[str] = ["Sales"]
    handler_areas: list[str] = ["Order Processing"]
    sales_reps: list[str] = []
    handlers: list[str] = []
    # Everyone in the staff list: the VK has to be one of them (StaffDirectory.lacks_sales_rep); empty without a list, no check then.
    people: list[str] = []
    # enventa's short signs of the people (Sachbearbeiter in the customer list, e.g. "QX") to their names, for ABW.
    staff_codes: dict[str, str] = {}
    default_delivery_text_1: str = ""
    default_delivery_text_2: str = ""
    # Liefertext 1 by the shop's delivery time of the positions; set only in the local data/kopfdaten.json, without rules no pick.
    delivery_text_rules: list[DeliveryTextRule] = []
    # A supplier who names only his production time (e.g. «Produktionszeit 1 Arbeitstag») says nothing of the way to the customer: such
    # a time counts at least this many days (Tim, 14.12.2026); set only in the local data/kopfdaten.json.
    production_time_min_days: int = 0
    # bb's rule (Tim, 01.12.2026): without terms of the customer, 30 days net.
    default_payment_terms: str = "30 Tage netto"
    # enventa's choices for the status of an offer and the delivery terms (Tim, 07.12.2026); by rule a new quote is «Erhalten» with
    # postage at cost.
    statuses: list[str] = ["Offen", "Teilw. erhalten", "Erhalten", "Verloren", "Überarbeitet"]
    delivery_terms: list[str] = ["Frei Haus", "nach Aufwand"]
    default_status: str = "Erhalten"
    default_delivery_terms: str = "nach Aufwand"
    # The postage line that goes with each Lieferung (term to article number; Tim, 08.12.2026: «Frei Haus» has postage included). The
    # line on the quote follows the chosen term. The article numbers are internal and set only in the local data/kopfdaten.json.
    postage_lines: dict[str, str] = {}


# A cost article of the P-Konfig (transport, finishing, other costs, customs, handling ...), offered in the P-Konfig's list to add a row
# (Tim, 01.12.2026). bb's list is internal and lives only in the local data/pkonfig_artikel.json; "{article}" in a reference stands for
# the article number of the position (e.g. "{article}_Handling").
class PkonfigAutomatic(StrEnum):
    # When the row comes into a P-Konfig by itself: never (only from the list), in every P-Konfig, or only for food articles.
    NEVER = ""
    ALWAYS = "always"
    FOOD = "food"


class PkonfigArticle(BaseModel):
    reference: str
    label: str
    group: ComponentGroup = ComponentGroup.ANCILLARY
    flat: bool = True
    currency: str = "CHF"
    purchase_price: float = 0.0
    factors: dict[str, float] = {}
    # Takes the LF of the position's article (for shop articles VP ÷ EK of the shop export) instead of factors["LF"], which then
    # only counts for positions without an article row (Tim, 02.12.2026).
    article_lf: bool = False
    # A factor of its own with the sales rate, as calculated handling rows have it (see CalculationComponent.fixed_factor).
    fixed_factor: bool = False
    note: str = ""
    # Added to the P-Konfig without the salesperson (Tim, 03.12.2026: e.g. myclimate and «nicht vorkalkulierte Kosten» in every
    # P-Konfig, customs only for food); the salesperson can still change the row.
    automatic: PkonfigAutomatic = PkonfigAutomatic.NEVER
    # Not in the P-Konfig of the closing lines (ancillary costs included, postage): only article positions get it (Tim, 08.12.2026).
    products_only: bool = False


class ArticleWordRule(BaseModel):
    # Words of the row's label (compared without case, as a part of a word) that pick the article.
    words: list[str]
    article: str


class SetupArticleRule(BaseModel):
    # Words of the finishing (technique code, kind or name, compared without case) that pick this rule; empty: the rule for all others.
    words: list[str] = []
    # ERP articles for one-off finishing costs in steps: prefix + the amount in CHF with three digits (e.g. "<prefix>060").
    prefix: str
    # The article for an amount without its own step; empty: prefix + PkonfigArticles.setup_other_suffix.
    other: str = ""
    # Costs in the article price show on the quote as the «included» article of this row (e.g. full colour); otherwise as the one of
    # the rule for all others (Tim, 04.12.2026, as the quote rules say).
    included_line: bool = False


class PkonfigArticles(BaseModel):
    articles: list[PkonfigArticle] = []
    # The Importquote (IQ) of a newly entered article (price list, URL, supplier offer) by the ERP number of its supplier, where the
    # supplier's shop articles share one; any other supplier gets the default (Tim, 14.12.2026). Values only in the local file.
    import_quotas: dict[str, float] = {}
    default_import_quota: float = 1.0
    # Categories of the online shop that hold food, as the export names them; a category counts when it starts with one of these
    # (e.g. a main category and the code of its subcategories). Only in the local file.
    food_categories: list[str] = []
    # The ERP article of a finishing's one-off costs (Tim, 03.12.2026): by the kind of finishing and the amount, e.g. CHF 60 the step
    # article for 60, nothing to pay the «included» article, any other amount the «individual» one. Without rules the rows keep the
    # online shop's code. Only in the local file.
    setup_rules: list[SetupArticleRule] = []
    setup_included_suffix: str = ""
    setup_other_suffix: str = ""
    # The ERP article of the online shop's handling costs per finishing position; empty: the shop's code stays.
    handling_article: str = ""
    # The ERP articles of a supplier article's finishing per piece, by the words of its label (e.g. engraving, embroidery), and the
    # general one for all others; and of its transport (bb's guide «Artikelerfassung im Angebot», Tim 07.12.2026). Empty: the row
    # keeps the supplier's article number.
    finishing_rules: list[ArticleWordRule] = []
    finishing_article: str = ""
    transport_article: str = ""
    # The ERP article of a supplier article's costs per carton (e.g. labels per carton), as packing work (Tim, 07.12.2026). Empty: the
    # row keeps the supplier's article number.
    carton_article: str = ""
    # The ERP's supplier number for a supplier it does not know yet, by the currency of the purchase price (bb's guide: the main
    # article always needs a supplier number). Empty: the row keeps no supplier. Only in the local file.
    unregistered_suppliers: dict[str, str] = {}


class DraftPosition(BaseModel):
    id: str
    source: PositionSource
    type: QuoteLineType
    product_reference: str | None = None
    description: str
    # Customer-specific addition printed below the description, e.g. the finishing.
    details: str = ""
    quantity: float
    unit: str = ""
    # Colour of the article; chooses the variant for the price. Not printed yet (the printed colour line is still open).
    color: str = ""
    # Size of a textile, as the customer gives it, e.g. «M» or «20× M, 30× L»; the first size chooses the shop variant.
    size: str = ""
    finishing: str = ""
    finishing_sides: int = 0
    # The supplier article of a position from «URL mit Screenshot» or «Lieferantenofferte», with its purchase prices.
    supplier_article: SupplierArticleData | None = None
    # Unit price from the calculation (shop formula, price list, or the price the line came with); None when it cannot be calculated.
    formula_price: float | None = None
    # Unit price set by the salesperson; when set it wins over the formula price.
    manual_price: float | None = None
    # File name of the image shown for the position (upload follows with the new view).
    image: str = ""
    # Where the position or a value of it comes from, shown to the salesperson, e.g. "Onlineshop, Live-Preis".
    note: str = ""
    # What the shop would not sell like this, e.g. a quantity below the minimum of a print technique (Tim, 02.12.2026: warn).
    warning: str = ""
    # A closing line (ancillary costs, postage; see QuoteTemplate.closing_line_prefixes), shown as a short row after the positions.
    closing: bool = False
    # Rows of the P-Konfig the salesperson changed or added (Tim, 01.12.2026: every field editable); they go into the calculation and,
    # when there are any, the formula price is the calculated price of the P-Konfig.
    component_edits: list[CalculationComponent] = []
    # «Nebenkosten ausweisen» (Tim, 03.12.2026): the one-off costs of the article are left out of its P-Konfig and price and shown as a
    # position of their own right below it.
    ancillary_shown: bool = False
    # Set on that position of its own: the id of the article position whose one-off costs it shows.
    ancillary_for: str = ""
    # The EK that position took from its article. While its row still has it, the position follows the article when its costs change
    # (Tim, 04.12.2026: live); an EK the salesperson entered stays. None: follows.
    ancillary_purchase: float | None = None
    # The salesperson confirmed that a DB of 0 or below is meant for this position (Tim, 08.12.2026: «Zu prüfen» asks for it). A new
    # price or another article asks again.
    margin_confirmed: bool = False
    # The salesperson marked an info under «Zu prüfen» as done (Tim, 10.12.2026: every info can be done): the article text lacks
    # mandatory lines, the position has no price.
    text_checked: bool = False
    price_checked: bool = False
    # The calculation's points to check (LineCalculation.checks) the salesperson marked done.
    checked_hints: list[str] = []
    # The article is ordered in several colours together (Tim, 21.12.2026): the price tier of the total counts. tier_quantity is that
    # total, 0 when the position's own quantity counts; the first position of the order says what to check with the supplier.
    colours_together: bool = False
    tier_quantity: float = 0
    # The total of the colours finished alike, which share one setup.
    setup_quantity: float = 0
    tier_hint: str = ""

    @computed_field
    @property
    def unit_price(self) -> float:
        price = self.manual_price if self.manual_price is not None else self.formula_price
        return round(price or 0.0, PRICE_DECIMALS)

    @computed_field
    @property
    def total(self) -> float:
        return round(self.unit_price * self.quantity, PRICE_DECIMALS)

    # The text that picks the variant of a shop article (see OnlineshopController._choose_variant): details, colour and size.
    @property
    def variant_text(self) -> str:
        size = f"{SIZE_PREFIX} {self.size.strip()}" if self.size.strip() else ""
        return " ".join(text for text in (self.details, self.color, size) if text.strip())

    def to_quote_line(self) -> QuoteLine:
        return QuoteLine(
            type=self.type,
            product_reference=self.product_reference,
            description=self.description,
            quantity=self.quantity,
            unit=self.unit,
            unit_price=self.unit_price,
            total=self.total,
            details=self.details,
            finishing=self.finishing,
            finishing_sides=self.finishing_sides,
            colour=self.color,
            colours_together=self.colours_together,
            tier_quantity=self.tier_quantity,
            setup_quantity=self.setup_quantity,
        )


# What the draft keeps of a handover to the ERP, shown in the view ("übergeben am …"); see models/erp_handover.py.
class HandoverRecord(BaseModel):
    created_at: str
    folder: str
    quote_number: str
    total: float
    # What was handed over although the margin is below the minimum, e.g. "Total 12.0 % DB" (before 02.12.2026: positions).
    low_margin_confirmed: list[str] = []


class QuoteDraft(BaseModel):
    number: str = ""
    customer: DraftCustomer = DraftCustomer()
    # Name of the customer as the model read it from the request (Quote.customer).
    customer_name: str = ""
    title: str = ""
    header: DraftHeader = DraftHeader()
    scope_of_work: str = ""
    terms: str = ""
    # Language of the customer documents (PDF, reply mail). The texts of the draft stay German, the language the salespeople work in.
    language: QuoteLanguage = QuoteLanguage.GERMAN
    # Currency of the PDF: the draft stays in CHF, EUR is converted with bb's rate when the PDF is made (Tim, 01.12.2026).
    currency: QuoteCurrency = QuoteCurrency.CHF
    positions: list[DraftPosition] = []
    # Texts of the customer documents already translated by the model, per language: German text to translated text (TranslationController).
    translations: dict[QuoteLanguage, dict[str, str]] = {}
    review_items: list[ReviewItem] = []
    # Where the quote differs from the request, for the reply mail (Quote.customer_notes).
    customer_notes: list[str] = []
    # The articles the quote had when the reply mail was written (see article_names); with other articles, the reply is written again
    # when it is opened. None in drafts stored before: their reply stays as it is.
    reply_articles: list[str] | None = None
    # Shop articles the customer cannot get as asked, with two alternatives (Quote.shop_alerts); shown once as a pop-up.
    shop_alerts: list[ShopAlert] = []
    # Handovers to the ERP (enventa), oldest first; each is a folder the RPA robot reads (see ErpHandoverController).
    erp_handovers: list[HandoverRecord] = []
    # Set when the model adjusted the quote after the draft was made: the draft is made again from the adjusted quote the next time it
    # is asked for, keeping what only the salesperson knows (customer number, e-mail, phone).
    outdated: bool = False
    update_timestamp: int = 0

    @computed_field
    @property
    def total(self) -> float:
        return round(sum(position.total for position in self.positions), PRICE_DECIMALS)

    # Positions with neither a formula nor a manual price (unknown article, free line without price); they print at 0 until a price is set.
    @computed_field
    @property
    def positions_without_price(self) -> list[str]:
        return [position.id for position in self.positions if position.formula_price is None and position.manual_price is None]

    def to_quote(self) -> Quote:
        lines = [position.to_quote_line() for position in self.positions]
        customer = self.customer
        address = [
            customer.company,
            customer.company_2,
            addressed_contact(customer.contact, customer.salutation),
            customer.street,
            customer.postal_city,
        ]
        return Quote(
            customer=self.customer_name,
            title=self.title,
            scope_of_work=self.scope_of_work,
            terms=self.terms,
            lines=lines,
            total=round(sum(line.total for line in lines), PRICE_DECIMALS),
            language=self.language,
            currency=self.currency,
            customer_notes=self.customer_notes,
            shop_alerts=self.shop_alerts,
            company=customer.company,
            contact=customer.contact,
            salutation=customer.salutation,
            number=self.number,
            address=[line.strip() for line in address if line and line.strip()],
            # Phone and email are added from the staff list when the PDF is made (ExtractionController.render_quote_pdf).
            sales_contact=[self.header.sales_rep.strip()] if self.header.sales_rep.strip() else [],
            payment_terms=self.header.payment_terms.strip(),
            delivery_texts=[text.strip() for text in (self.header.delivery_text_1, self.header.delivery_text_2) if text.strip()],
        )


# Inputs of the draft endpoints. A field left out (None) stays as it is; manual_price is cleared with clear_manual_price.


class DraftCustomerUpdate(BaseModel):
    number: str | None = None
    company: str | None = None
    company_2: str | None = None
    contact: str | None = None
    salutation: str | None = None
    street: str | None = None
    postal_city: str | None = None
    email: str | None = None
    phone: str | None = None


# One text of the customer documents in the quote's language: the German text of the draft and its translation, which the
# salesperson checks and may correct (Tim, 01.12.2026). A corrected translation stays until the German text changes.
class TranslatedText(BaseModel):
    source: str
    text: str


class QuoteTranslation(BaseModel):
    language: QuoteLanguage
    texts: list[TranslatedText]


class DraftHeaderUpdate(BaseModel):
    delivery_text_1: str | None = None
    delivery_text_2: str | None = None
    payment_terms: str | None = None
    sales_rep: str | None = None
    handler: str | None = None
    status: str | None = None
    delivery_terms: str | None = None


class QuoteDraftUpdate(BaseModel):
    customer: DraftCustomerUpdate | None = None
    header: DraftHeaderUpdate | None = None
    title: str | None = None
    scope_of_work: str | None = None
    terms: str | None = None
    language: QuoteLanguage | None = None
    currency: QuoteCurrency | None = None


class DraftPositionInput(BaseModel):
    source: PositionSource = PositionSource.MANUAL
    product_reference: str | None = None
    description: str = ""
    details: str = ""
    # None: a supplier article gets the quantity the customer asked for (see QuoteDraftController), any other position 1.
    quantity: float | None = Field(default=None, gt=0)
    unit: str = ""
    color: str = ""
    size: str = ""
    finishing: str = ""
    finishing_sides: int = Field(default=0, ge=0)
    manual_price: float | None = Field(default=None, ge=0)
    image: str = ""
    supplier_article: SupplierArticleData | None = None
    # Index in the list of positions; None adds the position before the closing lines (ancillary costs, postage).
    index: int | None = Field(default=None, ge=0)
    # The review item the position answers (e.g. a suggestion taken for a missing product); it is marked done.
    review_item_id: str | None = None


class DraftPositionUpdate(BaseModel):
    # Another source with its article: the shop or a price list with product_reference, «URL mit Screenshot» or «Lieferantenofferte»
    # with supplier_article.
    source: PositionSource | None = None
    supplier_article: SupplierArticleData | None = None
    product_reference: str | None = None
    description: str | None = None
    details: str | None = None
    quantity: float | None = Field(default=None, gt=0)
    unit: str | None = None
    color: str | None = None
    size: str | None = None
    finishing: str | None = None
    finishing_sides: int | None = Field(default=None, ge=0)
    manual_price: float | None = Field(default=None, ge=0)
    clear_manual_price: bool = False
    component_edits: list[CalculationComponent] | None = None
    # Holds for every position of the same shop article.
    colours_together: bool | None = None
    image: str | None = None
    margin_confirmed: bool | None = None
    text_checked: bool | None = None
    price_checked: bool | None = None
    checked_hints: list[str] | None = None


# Values the P-Konfig tries out for a position without saving it; None keeps the value of the position.
class PositionConfigurationRequest(BaseModel):
    color: str | None = None
    size: str | None = None
    quantity: float | None = Field(default=None, gt=0)
    finishing: str | None = None
    finishing_sides: int | None = Field(default=None, ge=0)
    # The addition as it stands in the open P-Konfig: the finishing line is written into this text.
    details: str | None = None
    # The rows changed or added in the open P-Konfig, not saved yet.
    component_edits: list[CalculationComponent] | None = None


# A supplier's note from bb's supplier list (enventa «P-Konfig Memo»): Incoterms, delivery free of charge, transit times, ordering hints.
class SupplierNote(BaseModel):
    number: str
    name: str
    memo: str


# What the P-Konfig shows for a position. It holds purchase prices and goes to the salesperson's screen only, never into the PDF, the
# reply mail or the model.
class PositionConfiguration(BaseModel):
    # The position with the tried values and their formula price.
    position: DraftPosition
    # None for a position without article; has_data False when the article has no purchase prices.
    calculation: LineCalculation | None = None
    # Master data of a shop article; None for other articles.
    article: ShopArticleInfo | None = None
    # «Neu generieren»: the article text with the chosen colour, and the details with the chosen finishing.
    suggested_description: str = ""
    suggested_details: str = ""
    # The details after a change of the finishing: the P-Konfig shows them at once (Tim, 15.12.2026).
    finishing_details: str = ""
    # The supplier list's notes on the position's suppliers (article supplier, finishers).
    supplier_notes: list[SupplierNote] = []
    # The supplier's prices as its document shows them; None for articles without one.
    source_check: SourceCheck | None = None


class ReviewItemUpdate(BaseModel):
    resolved: bool


class DraftPositionOrder(BaseModel):
    position_ids: list[str]


# «Anweisung an das Tool»: the salesperson changes the positions by free text (e.g. «Mach aus Pos. 1 fünf Positionen mit den Grössen
# S, M, L, XL, 2XL»). The model only turns the text into these actions; the code does them and prices the positions as always.
class InstructionActionKind(StrEnum):
    # A new position: an article by its number, the closest shop article to a search text, or a free line.
    ADD = "add"
    # A new position right below the position (and its earlier copies), with the values given changed.
    COPY = "copy"
    # The position itself with the values given changed.
    UPDATE = "update"
    # The position goes below another one.
    MOVE = "move"
    REMOVE = "remove"


class InstructionAction(BaseModel):
    kind: InstructionActionKind
    # The position the action is on; "" for a new position.
    position_id: str = ""
    # The id of the position an add or a copy makes, until it exists (the number the instruction may name it by).
    new_id: str = ""
    # The number the position had in the view when the instruction was read, for the message what changed.
    position_number: int = 0
    # A new or moved position goes below this position; "" is the top, None (new position) before the closing lines.
    after_id: str | None = None
    after_number: int = 0
    # None keeps the value of the position.
    product_reference: str | None = None
    search: str | None = None
    title: str | None = None
    details: str | None = None
    unit: str | None = None
    quantity: float | None = Field(default=None, gt=0)
    color: str | None = None
    size: str | None = None
    # One finishing code of the shop per print position; [] for no finishing.
    finishing_codes: list[str] | None = None
    # «Label: value» lines of the article text, e.g. «Verpackung: Einzelbeutel»; each replaces the line of its label or is added.
    text_lines: list[str] = []


class DraftInstruction(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


# What the instruction did: the saved draft, a line per change, and what the tool asks or did not do (not about the positions).
class InstructionResult(BaseModel):
    draft: QuoteDraft
    changes: list[str] = []
    questions: list[str] = []
    rejected: list[str] = []


_TITLE = re.compile(r"\b(Frau|Herr)n?\b")


# The address names the contact with Frau or Herr, as the ERP offers do (Tim, 10.12.2026: «Frau Erika Muster»), taken from the
# salutation; a contact that already starts with it stays as it is.
def addressed_contact(contact: str, salutation: str) -> str:
    title = _TITLE.search(salutation)
    if not contact.strip() or title is None or _TITLE.match(contact.strip()):
        return contact
    return f"{title.group(1)} {contact.strip()}"


# The articles on the quote, each once: first line of the text and article number, as two articles may have the same name. Without
# one-off costs, postage and the like.
def article_names(draft: QuoteDraft) -> list[str]:
    positions = [position for position in draft.positions if not position.closing and not position.ancillary_for]
    names = [(position.description.strip().split("\n", 1)[0].strip(), position.product_reference) for position in positions]
    return list(dict.fromkeys(f"{name} ({reference})" if reference else name for name, reference in names if name))
