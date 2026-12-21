import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from auto_quote.models.extraction import ExtractedField
from auto_quote.models.product import Product
from auto_quote.models.quote import CURRENCY, MissingProduct, Quote, QuoteCurrency, QuoteLanguage, QuoteLine, QuoteLineType
from auto_quote.models.quote_configuration import QuoteConfigurationInput
from auto_quote.onlineshop.reader import PRODUCT_ATTRIBUTES
from auto_quote.utils.extraction_prompt import format_understood_fields
from auto_quote.utils.json_schema import build_strict_object
from auto_quote.utils.offer_text import DETAILS_LABEL, TOOLS_LABEL, grouped_versions, offer_text, with_chosen_attributes
from auto_quote.utils.product_reference import normalize_product_reference


BUILD_QUOTE_TOOL_NAME = "build_quote"
PRICE_DECIMALS = 2
# Spec of a shop product whose supplier article number the request names (added for the prompt only, see QuoteController).
SUPPLIER_NUMBER_SPEC_KEY = "Lieferanten-Artikelnummer laut Anfrage"
# The model's own questions about a quantity the request does not name: the tool settles it and says so itself (Tim, 14.12.2026).
QUANTITY_QUESTION = re.compile(r"menge|stückzahl|anzahl", re.IGNORECASE)
QUANTITY_TAKEN_DESCRIPTION = (
    "True only when the request names no quantity for this article while it names one for another article; quantity is then the one of "
    "the first article that has its own. False when the request gives this article a quantity, or one quantity for several articles "
    "together (e.g. «je 300», «300 Sets», «beides 300 Stück»), and when it names no quantity at all."
)

QUOTE_SYSTEM_PROMPT = (
    "You prepare quotes for a small company from customer requests. You choose the products and the work the request needs, "
    f"then hand them to the {BUILD_QUOTE_TOOL_NAME} tool. You never compute totals yourself: the tool does."
)


class _LLMProductLine(BaseModel):
    product_reference: str
    quantity: float
    quantity_taken: bool = False
    details: str
    finishing: str
    finishing_sides: int
    colour: str
    colours_together: bool = False


# Prices a product line from the online shop or the supplier price lists (product, quantity, finishing id, printed sides, details with
# the chosen colour); None leaves the catalogue price.
LinePricer = Callable[[Product, float, str, int, str], float | None]


class _LLMExtraLine(BaseModel):
    description: str
    quantity: float
    unit: str


class _LLMQuote(BaseModel):
    customer: str
    company: str
    contact: str
    salutation: str
    title: str
    scope_of_work: str
    terms: str
    product_lines: list[_LLMProductLine]
    extra_lines: list[_LLMExtraLine]
    missing_products: list[MissingProduct]
    questions_for_sales: list[str]
    language: QuoteLanguage
    currency: QuoteCurrency = QuoteCurrency.CHF


def build_quote_tool() -> dict[str, Any]:
    product_line_json_schema = build_strict_object(
        properties={
            "product_reference": {"type": "string", "description": "Reference of a catalogue product that has a price."},
            "quantity": {"type": "number", "description": "Quantity in the product's unit."},
            "quantity_taken": {"type": "boolean", "description": QUANTITY_TAKEN_DESCRIPTION},
            "details": {
                "type": "string",
                "description": "Customer-specific addition printed below the catalogue description (e.g. the finishing), "
                "worded as the business rules say. Empty if there is none.",
            },
            "finishing": {
                "type": "string",
                "description": "For products listing finishing options: the id of the option that fits the request (e.g. the printing "
                "technique and number of colours). For online shop products (spec Veredelungen) the technique code; two positions with "
                "different techniques as codeA+codeB. Empty without finishing or for other products.",
            },
            "finishing_sides": {
                "type": "integer",
                "description": "Number of printed sides or positions for the finishing, e.g. 1 for one-sided printing, 2 for front and "
                "back with the same technique; 0 without finishing.",
            },
            "colour": {
                "type": "string",
                "description": "Article colour the request asks for in this line, as one of the product's colours (e.g. «Blau»); the "
                "print colour does not count. Empty if the request names none. The tool writes it into the colour line of the text.",
            },
            "colours_together": {
                "type": "boolean",
                "description": "True for each line of an article the request orders in several colours at once, each colour with its own "
                "quantity (e.g. «1000 Stück, davon 400 blau und 600 rot»). False when the article has one line, and when the lines are "
                "alternatives the customer compares (several quantities, finishings or colours to choose from).",
            },
        }
    )
    extra_line_json_schema = build_strict_object(
        properties={
            "description": {"type": "string", "description": "What the line is, written for the customer."},
            "quantity": {"type": "number"},
            "unit": {"type": "string", "description": "e.g. h, flat, day, pc"},
        }
    )
    return {
        "type": "function",
        "name": BUILD_QUOTE_TOOL_NAME,
        "description": "Builds the quote. Catalogue prices, the margin and the totals are applied by the tool.",
        "parameters": build_strict_object(
            properties={
                "customer": {"type": "string", "description": "Organisation and contact person as given in the request."},
                "company": {"type": "string", "description": "Name of the customer's organisation only, as given in the request."},
                "contact": {
                    "type": "string",
                    "description": "Contact person for the address, worded as the business rules say. Empty if unknown.",
                },
                "salutation": {"type": "string", "description": "Salutation line of the quote, worded as the business rules say."},
                "title": {"type": "string", "description": "Short subject of the quote."},
                "scope_of_work": {"type": "string", "description": "What will be done, written for the customer, without prices."},
                "terms": {"type": "string", "description": "Validity and payment terms from the business rules."},
                "product_lines": {"type": "array", "items": product_line_json_schema},
                "extra_lines": {"type": "array", "items": extra_line_json_schema},
                "missing_products": {
                    "type": "array",
                    "description": "Products the request asks for that the catalogue does not have. Not printed; the salesperson looks "
                    "for them. Empty if every product was found.",
                    "items": build_strict_object(
                        properties={
                            "description": {"type": "string", "description": "The product as the customer describes it."},
                            "quantity": {
                                "type": "number",
                                "description": "Requested quantity, 0 if the request names no quantity at all.",
                            },
                            "quantity_taken": {"type": "boolean", "description": QUANTITY_TAKEN_DESCRIPTION},
                        }
                    ),
                },
                "questions_for_sales": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Questions to the salesperson (in German) where the request is unclear and you did not want to guess, "
                    "e.g. which of several products in the attachments is meant. Not printed. Empty if nothing is unclear.",
                },
                "language": {
                    "type": "string",
                    "enum": list(QuoteLanguage),
                    "description": "Language of the request. The quote texts are written in German and translated into it for the customer.",
                },
                "currency": {
                    "type": "string",
                    "enum": list(QuoteCurrency),
                    "description": "Currency the request asks for the quote in (e.g. «Preise bitte in Euro»). CHF when it asks for none; "
                    "an address abroad or a budget in another currency alone does not count.",
                },
            }
        ),
        "strict": True,
    }


def build_quote_prompt(
    configuration: QuoteConfigurationInput,
    request: str,
    products: str,
    similar_offers: str,
    adjustment: str | None,
    finishings: str = "",
) -> str:
    finishing_section = f"\n\nFinishing options by supplier (id: label):\n<finishings>\n{finishings}\n</finishings>" if finishings else ""
    adjustment_section = f"\n\n{adjustment}" if adjustment is not None else ""
    return (
        f"Build a quote for the customer request below by calling the {BUILD_QUOTE_TOOL_NAME} tool once.\n\n"
        f"Business rules:\n{configuration.business_rules}\n\n"
        f"Parameters:\n"
        f"- Extra margin: {configuration.extra_margin_percentage:g} %. The tool adds it to every unit price, "
        f"so use the catalogue prices and the rates from the business rules as they are. Never mention the margin.\n\n"
        f"How to build the quote:\n"
        f"- Product lines: catalogue products that have a price, by their product_reference, with the quantity the request needs. "
        f"The catalogue description is printed as it is; put anything specific to this request (e.g. the finishing) in details. "
        f"For a product from a supplier price list (it names its finishing options), also give the finishing option and the printed "
        f"sides: the tool calculates its price for the quantity, so its catalogue price is only the article alone for one piece. "
        f"Online shop products (spec Quelle: Onlineshop) list their finishings as Veredelungen (code: label [print positions]): give "
        f"the code as finishing and the number of positions as finishing sides; the tool prices them as the shop does, with setup and "
        f"handling included. Without a finishing in the request, leave finishing empty. "
        f"A shop product with «{SUPPLIER_NUMBER_SPEC_KEY}» is the article the request names by the supplier's article number, also "
        f"when the request calls it by another name: quote it in the colour of that number, not as a missing product. "
        f"The colours of a product are one product: name the chosen colours in details.\n"
        f"- Extra lines: everything else the request needs (work rated by the business rules, catalogue products without a price), "
        f"with a description, quantity and unit. Give no price: the salesperson sets it.\n"
        f"- Missing products: a product the customer asks for that is not in the catalogue goes to missing_products, not into an "
        f"extra line.\n"
        f"- An article ordered in several colours, each with its own quantity, gets one product line per colour with colours_together.\n"
        f"- Quantity: when the request names a quantity for one article only and none for another one, quote the other one with the "
        f"quantity of the first article that has one and set quantity_taken for it (also for missing products). Ask no question "
        f"about it.\n"
        f"- Stay with the customer's original request. Where it is unclear which product or variant is meant (e.g. the attachments show "
        f"several products and the mail names one, or several articles fit equally), do not guess: leave that product out and ask "
        f"the salesperson in questions_for_sales.\n"
        f"- Language: write the title, scope of work, terms and line descriptions in German, the language the salespeople work in, "
        f"and give the language of the request as language; the quote is translated into it when it goes to the customer.\n"
        f"- Scope of work: inspired by the similar past offers. Never mention prices in it.\n"
        f"- Never invent requirements the request does not state.\n\n"
        f"Customer request:\n<request>\n{request}\n</request>\n\n"
        f"Product catalogue:\n<products>\n{products}\n</products>{finishing_section}\n\n"
        f"Similar past offers:\n<offers>\n{similar_offers}\n</offers>"
        f"{adjustment_section}"
    )


def format_quote_request(message: str, extracted_fields: list[ExtractedField]) -> str:
    detail_lines = format_understood_fields(extracted_fields)
    return f"{message}\n\nExtracted details:\n{detail_lines or '- None'}"


# Prices are given without the margin, as the model sees them in the catalogue and the business rules.
def format_quote_adjustment(quote: Quote, feedback: str, extra_margin_percentage: float) -> str:
    margin_factor = _get_margin_factor(extra_margin_percentage)
    product_lines = [
        f"- {line.product_reference} × {line.quantity:g}"
        + (f" | colour: {line.colour}" if line.colour else "")
        + (f" | details: {details}" if (details := _details_with_attributes(line)) else "")
        + (f" | finishing: {line.finishing}, {line.finishing_sides} sides" if line.finishing else "")
        + (" | colours_together" if line.colours_together else "")
        for line in quote.lines
        if line.type == QuoteLineType.PRODUCT
    ]
    extra_lines = [
        f"- {line.description} | {line.quantity:g} {line.unit} | {CURRENCY} {line.unit_price / margin_factor:.2f}"
        for line in quote.lines
        if line.type == QuoteLineType.EXTRA
    ]
    missing_products = [f"- {product.description} × {product.quantity:g}" for product in quote.missing_products]
    questions = [f"- {question}" for question in quote.questions_for_sales]
    return (
        f"Current quote:\n"
        f"- Customer: {quote.customer}\n"
        f"- Company: {quote.company}\n"
        f"- Contact: {quote.contact}\n"
        f"- Salutation: {quote.salutation}\n"
        f"- Title: {quote.title}\n"
        f"- Scope of work: {quote.scope_of_work}\n"
        f"- Terms: {quote.terms}\n"
        f"- Currency of the quote: {quote.currency}\n"
        f"Product lines:\n{'\n'.join(product_lines) or '- None'}\n"
        f"Extra lines:\n{'\n'.join(extra_lines) or '- None'}\n"
        f"Missing products:\n{'\n'.join(missing_products) or '- None'}\n"
        f"Questions for the salesperson:\n{'\n'.join(questions) or '- None'}\n\n"
        f"Feedback from the person reviewing the quote:\n<feedback>\n{feedback}\n</feedback>\n\n"
        f"Call the {BUILD_QUOTE_TOOL_NAME} tool with the whole adjusted quote: apply the feedback and keep everything it does not mention."
    )


# The attributes chosen for a line stand in its article text (see with_chosen_attributes); the model sees them in the details again,
# so an adjustment keeps them.
def _details_with_attributes(line: QuoteLine) -> str:
    labels = {label.casefold() for label, _, _ in PRODUCT_ATTRIBUTES}
    attributes = [text.strip() for text in line.description.splitlines()[1:] if text.split(":", 1)[0].strip().casefold() in labels]
    return "\n".join([*attributes, line.details.strip()]).strip()


def format_product_catalogue(products: list[Product]) -> str:
    return "\n".join(_describe_product(product) for product in products) or "- No products yet"


# Prices come from the catalogue, never from the model; anything the catalogue cannot price becomes an extra line at 0 for the salesperson.
def parse_quote_result(
    result: dict[str, Any],
    products: list[Product],
    extra_margin_percentage: float,
    line_pricer: LinePricer | None = None,
    quantity_missing: bool = False,
) -> Quote:
    llm_quote = _LLMQuote.model_validate(result)
    products_by_reference = {normalize_product_reference(product.product_reference): product for product in products}
    questions = [question.strip() for question in llm_quote.questions_for_sales if question.strip()]
    customer_notes: list[str] = []
    if quantity_missing:
        for item in [*llm_quote.product_lines, *llm_quote.missing_products]:
            item.quantity_taken = False
    else:
        quantity_questions, customer_notes = _take_quantities(llm_quote, products_by_reference)
        if quantity_questions:
            questions = [question for question in questions if not QUANTITY_QUESTION.search(question)] + quantity_questions
    margin_factor = _get_margin_factor(extra_margin_percentage)

    lines = grouped_versions(
        [
            _to_product_line(
                product_line=product_line,
                product=products_by_reference.get(normalize_product_reference(product_line.product_reference)),
                margin_factor=margin_factor,
                line_pricer=line_pricer,
            )
            for product_line in llm_quote.product_lines
        ]
    )
    lines += [
        _build_line(
            line_type=QuoteLineType.EXTRA,
            product_reference=None,
            description=offer_text(extra_line.description),
            quantity=extra_line.quantity,
            unit=extra_line.unit,
            base_unit_price=0,
            margin_factor=margin_factor,
        )
        for extra_line in llm_quote.extra_lines
    ]
    return Quote(
        customer=llm_quote.customer,
        company=llm_quote.company,
        contact=llm_quote.contact,
        salutation=llm_quote.salutation,
        title=llm_quote.title,
        scope_of_work=llm_quote.scope_of_work,
        terms=llm_quote.terms,
        lines=lines,
        total=round(sum(line.total for line in lines), PRICE_DECIMALS),
        language=llm_quote.language,
        currency=llm_quote.currency,
        missing_products=[product for product in llm_quote.missing_products if product.description.strip()],
        questions_for_sales=questions,
        customer_notes=customer_notes,
    )


# An article the request names no quantity for is quoted with the quantity of the first article that has one; the salesperson and the
# customer read it (Tim, 21.12.2026). Returns the lines for the salesperson and for the reply mail; a missing product keeps its line for
# the mail until the salesperson adds it.
def _take_quantities(llm_quote: _LLMQuote, products_by_reference: dict[str, Product]) -> tuple[list[str], list[str]]:
    def name(item: _LLMProductLine | MissingProduct) -> str:
        if isinstance(item, MissingProduct):
            return item.description.strip()
        product = products_by_reference.get(normalize_product_reference(item.product_reference))
        text = product.description.strip() if product is not None else ""
        return text.splitlines()[0] if text else item.product_reference.strip()

    items = [*llm_quote.product_lines, *(product for product in llm_quote.missing_products if product.description.strip())]
    own = next((item for item in items if item.quantity > 0 and not item.quantity_taken), None)
    if own is None:
        for item in items:
            item.quantity_taken = False
        return [], []
    questions, notes = [], []
    for item in items:
        if item.quantity > 0 and not item.quantity_taken:
            continue
        item.quantity, item.quantity_taken = own.quantity, True
        if name(item) == name(own):
            # Another version of the same article (e.g. a second colour).
            item.quantity_taken = False
            continue
        questions.append(
            f"{name(item)}: Keine eigene Menge angefragt; gerechnet mit {own.quantity:g} Stk. wie «{name(own)}». "
            "Die Antwortmail sagt das dem Kunden."
        )
        note = f"{name(item)}: In der Anfrage steht dafür keine Menge, darum offerieren wir {own.quantity:g} Stück wie bei «{name(own)}»."
        if isinstance(item, MissingProduct):
            item.customer_note = note
        else:
            notes.append(note)
    return list(dict.fromkeys(questions)), list(dict.fromkeys(notes))


def _get_margin_factor(extra_margin_percentage: float) -> float:
    return 1 + extra_margin_percentage / 100


# The spec (colours, material, delivery time, ...) goes along, so the quote can describe the product and answer questions about it.
def _describe_product(product: Product) -> str:
    price = f"{CURRENCY} {product.unit_price:.2f} per {product.unit or 'unit'}" if product.unit_price is not None else "no price"
    spec = "; ".join(f"{key}: {value}" for key, value in product.spec.items())
    # The prompt lists one product per line, so the lines of a description (title, "Farben: …", …) are joined with " / ".
    description = " / ".join(" ".join(line.split()) for line in product.description.splitlines() if line.strip())
    return f"- {product.product_reference} | {description} | {price}" + (f" | {spec}" if spec else "")


# A reference the catalogue does not know or cannot price is kept as an extra line at 0, so the person reviewing the quote notices it.
def _to_product_line(
    product_line: _LLMProductLine, product: Product | None, margin_factor: float, line_pricer: LinePricer | None = None
) -> QuoteLine:
    if product is None:
        return _build_line(
            line_type=QuoteLineType.EXTRA,
            product_reference=None,
            description=product_line.product_reference.strip(),
            quantity=product_line.quantity,
            unit="",
            base_unit_price=0,
            margin_factor=margin_factor,
            details=product_line.details.strip(),
            quantity_taken=product_line.quantity_taken,
        )
    finishing = product_line.finishing.strip()
    finishing_sides = max(product_line.finishing_sides, 0) if finishing else 0
    colour = product_line.colour.strip()
    # The colour named as the article's colour picks the shop variant before colour words in the details (e.g. a print colour).
    variant_text = f"Artikelfarbe {colour}\n{product_line.details}" if colour else product_line.details
    calculated_price = (
        line_pricer(product, product_line.quantity, finishing, finishing_sides, variant_text) if line_pricer is not None else None
    )
    unit_price = calculated_price if calculated_price is not None else product.unit_price
    # A product attribute the request chooses (e.g. «Minenfarbe: Schwarz»), the tools of a knife and the features from the shop
    # description («Details: …») go into the article text, before the packaging.
    description, details = with_chosen_attributes(
        offer_text(product.description),
        product_line.details.strip(),
        (*(label for label, _, _ in PRODUCT_ATTRIBUTES), TOOLS_LABEL, DETAILS_LABEL),
    )
    return _build_line(
        line_type=QuoteLineType.PRODUCT if unit_price is not None else QuoteLineType.EXTRA,
        product_reference=product.product_reference,
        description=description,
        quantity=product_line.quantity,
        unit=product.unit,
        base_unit_price=unit_price or 0,
        margin_factor=margin_factor,
        details=details,
        finishing=finishing if calculated_price is not None else "",
        finishing_sides=finishing_sides if calculated_price is not None else 0,
        colour=colour,
        quantity_taken=product_line.quantity_taken,
        colours_together=product_line.colours_together,
    )


def _build_line(
    line_type: QuoteLineType,
    product_reference: str | None,
    description: str,
    quantity: float,
    unit: str,
    base_unit_price: float,
    margin_factor: float,
    details: str = "",
    finishing: str = "",
    finishing_sides: int = 0,
    colour: str = "",
    quantity_taken: bool = False,
    colours_together: bool = False,
) -> QuoteLine:
    unit_price = round(base_unit_price * margin_factor, PRICE_DECIMALS)
    return QuoteLine(
        type=line_type,
        product_reference=product_reference,
        description=description,
        quantity=quantity,
        unit=unit,
        unit_price=unit_price,
        total=round(unit_price * quantity, PRICE_DECIMALS),
        details=details,
        finishing=finishing,
        finishing_sides=finishing_sides,
        colour=colour,
        quantity_taken=quantity_taken,
        colours_together=colours_together,
    )
