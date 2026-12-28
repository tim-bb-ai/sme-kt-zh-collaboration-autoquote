import re
from collections.abc import Callable
from datetime import date

from loguru import logger
from pydantic import ValidationError

from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.price_list import PriceListController
from auto_quote.documents.reader.document_reader import DocumentReader, DocumentType
from auto_quote.documents.reader.document_text import read_document_text
from auto_quote.documents.renderer.quote_renderer import QuoteRenderer
from auto_quote.errors import LLMResponseError
from auto_quote.llm.llm import LLM, LLMMessage, LLMRole
from auto_quote.models.document_file import DocumentFileStorage
from auto_quote.models.extraction import ExtractedField, FieldStatus, SimilarDocument
from auto_quote.models.indexed_document import DocumentCategory
from auto_quote.models.product import Product, ProductDatabase
from auto_quote.models.quote import Quote, QuoteCurrency, QuoteLine, QuoteLineType, ShopAlert
from auto_quote.models.quote_configuration import QuoteConfigurationDatabase
from auto_quote.onlineshop.catalogue import is_shop_product
from auto_quote.utils.finishing_text import finishing_key
from auto_quote.utils.offer_text import finishing_with_positions
from auto_quote.utils.order_tiers import OrderedColour, OrderQuantities, order_quantities, raised_to_minimum
from auto_quote.utils.product_selection import select_products
from auto_quote.utils.quote_prompt import (
    PRICE_DECIMALS,
    QUANTITY_QUESTION,
    QUOTE_SYSTEM_PROMPT,
    SUPPLIER_NUMBER_SPEC_KEY,
    build_quote_prompt,
    build_quote_tool,
    format_product_catalogue,
    format_quote_adjustment,
    format_quote_request,
    parse_quote_result,
)
from auto_quote.utils.request_checks import is_worn, money, names_article


NO_SIMILAR_OFFERS = "No similar offers found."
# A line that is no part of an order in several colours: its own quantity counts.
OWN_QUANTITY = OrderQuantities()
# An article ordered in several colours of which one is below the shop's minimum quantity (Tim, 21.12.2026: the total counts).
COLOUR_MINIMUM_REACHED = (
    "{title}: Einzelne Farben liegen unter der Mindestmenge von {minimum:g} Stk.; gezählt ist das Total aller Farben ({total:g} Stk.). "
    "Bitte beim Lieferanten klären, ob er die Farben zusammenzählt."
)
COLOUR_MINIMUM_RAISED = (
    "{title}: Kunde wünscht {total:g} Stk. in mehreren Farben, im Onlineshop erst ab {minimum:g} Stk. bestellbar; im gleichen Verhältnis "
    "erhöht und mit {split} Stk. offeriert. Die Antwortmail sagt das dem Kunden."
)
COLOUR_MINIMUM_NOTE = (
    "{title}: Mindestbestellmenge {minimum:g} Stück über alle Farben, darum offerieren wir {split} statt zusammen {total:g} Stück."
)
# The line a logo picture adds to the request (see mail/logo_colours.py): «Logo «x.png»: 2 Druckfarben erkannt (Rot, Schwarz)».
LOGO_COLOURS_LINE = re.compile(r"^Logo «(.+)»: (\d+) Druckfarben? erkannt \((.*)\)$", re.MULTILINE)
COLOUR_COUNT = re.compile(r"\b\d+-farbig\b")
# The model's own questions on what the tool settles below (number of print colours, a quantity under the minimum).
COLOUR_QUESTION = re.compile(r"druckfarbe|farbig", re.IGNORECASE)
MINIMUM_QUESTION = re.compile(r"mindest|mindermenge", re.IGNORECASE)
# A line of the article text that tells the customer the minimum quantity («Hinweise: Mindestbestellmenge 500 Stück»).
MINIMUM_NOTE_LINE = re.compile(r"^\s*hinweis\w*:\s*mindest[^\n]*\n?", re.IGNORECASE | re.MULTILINE)
# A budget instead of a quantity (Tim, 28.12.2026): the quantity that fits it is quoted.
BUDGET_FIELD_KEYS = ("budget",)
ARTICLE_FIELD_KEYS = ("artikel", "article")
SIZE_FIELD_KEYS = ("groessen", "sizes")
BUDGET_FITS = (
    "{title}: Keine Menge angefragt, aber ein Budget von CHF {budget}. Dafür gibt es {quantity} Stk., total CHF {total} ohne MWST und "
    "Porto. Die Antwortmail sagt das dem Kunden."
)
BUDGET_FITS_NOTE = "{title}: keine Menge genannt; offeriert ist die Menge, die in das Budget von CHF {budget} passt: {quantity} Stück."
BUDGET_TOO_SMALL = (
    "{title}: Das Budget von CHF {budget} reicht nicht. Offeriert ist die kleinste Menge, {quantity} Stk. für CHF {total} (ohne MWST und "
    "Porto). Die Antwortmail sagt das dem Kunden."
)
BUDGET_TOO_SMALL_NOTE = "{title}: Das Budget von CHF {budget} reicht nicht; offeriert ist die kleinste mögliche Menge, {quantity} Stück."
BUDGET_SHARED = "Der Kunde nennt ein Budget von CHF {budget} für mehrere Artikel."
CURRENCY_SET = (
    "Der Kunde wünscht die Offerte in {currency}, sie ist auf {currency} gestellt. Gerechnet wird weiter in CHF, das PDF rechnet um."
)
CURRENCY_WITHOUT_RATE = "Der Kunde wünscht die Offerte in {currency}. Dafür ist kein Kurs hinterlegt, sie bleibt in CHF."


class QuoteController:
    def __init__(
        self,
        quote_configuration_database: QuoteConfigurationDatabase,
        product_database: ProductDatabase,
        document_file_storage: DocumentFileStorage,
        document_readers: dict[DocumentType, DocumentReader],
        quote_renderer: QuoteRenderer,
        llm: LLM,
        # Adds what the model cannot know (e.g. the quote number and the address of a quote template); gets the new and the previous quote.
        quote_completer: Callable[[Quote, Quote | None], Quote] | None = None,
        # Prices products from supplier price lists for the quantity and finishing (see PriceListController); None keeps catalogue prices.
        price_list_controller: PriceListController | None = None,
        # Prices online shop articles as the shop's configurator does (see OnlineshopController); they win over the price lists.
        onlineshop_controller: OnlineshopController | None = None,
    ):
        self.quote_configuration_database = quote_configuration_database
        self.product_database = product_database
        self.document_file_storage = document_file_storage
        self.document_readers = document_readers
        self.quote_renderer = quote_renderer
        self.llm = llm
        self.quote_completer = quote_completer
        self.price_list_controller = price_list_controller
        self.onlineshop_controller = onlineshop_controller

    # quantity_missing: the request names no quantity, so shop articles are quoted with the shop's smallest quantity and the next larger
    # ones (see OnlineshopController.quote_quantities).
    async def build_quote(
        self,
        message: str,
        extracted_fields: list[ExtractedField],
        similar_documents: list[SimilarDocument],
        quantity_missing: bool = False,
    ) -> Quote:
        return await self._generate_quote(
            message=message,
            extracted_fields=extracted_fields,
            similar_documents=similar_documents,
            quote=None,
            feedback=None,
            quantity_missing=quantity_missing,
        )

    # The budget of a request (field «budget»), in CHF; None without one or in a currency without a rate.
    def budget_of(self, fields: list[ExtractedField]) -> float | None:
        given = next((money(str(field.value)) for field in fields if field.key in BUDGET_FIELD_KEYS and field.value), None)
        if given is None or self.onlineshop_controller is None:
            return None
        amount, currency = given
        rate = 1.0 if currency == QuoteCurrency.CHF else self.onlineshop_controller.quote_exchange_rate(currency)
        return round(amount * rate, 2) if rate else None

    # Whether the sizes are still open: the request names none, and it is for a textile to wear or for a shop article that comes in sizes.
    def sizes_open(self, fields: list[ExtractedField], lines: list[QuoteLine]) -> bool:
        sizes = next((field for field in fields if field.key in SIZE_FIELD_KEYS), None)
        if sizes is None or sizes.status not in (FieldStatus.MISSING, FieldStatus.PARTIAL):
            return False
        shop = self.onlineshop_controller
        options = [shop.article_options(line.product_reference or "") for line in lines] if shop is not None else []
        article = next((str(field.value) for field in fields if field.key in ARTICLE_FIELD_KEYS and field.value), "")
        return is_worn(article) or any(option is not None and len(option.sizes) > 1 for option in options)

    # Whether a quote made without a requested quantity can stand: a shop article gave its minimum quantity and no article is left at 0.
    def has_minimum_quantities(self, quote: Quote) -> bool:
        shop = self.onlineshop_controller
        if shop is None:
            return False
        articles = [line for line in quote.lines if line.type == QuoteLineType.PRODUCT]
        return all(line.quantity > 0 for line in articles) and any(
            line.product_reference and shop.find_article(line.product_reference) is not None for line in articles
        )

    async def adjust_quote(
        self, message: str, extracted_fields: list[ExtractedField], similar_documents: list[SimilarDocument], quote: Quote, feedback: str
    ) -> Quote:
        return await self._generate_quote(
            message=message, extracted_fields=extracted_fields, similar_documents=similar_documents, quote=quote, feedback=feedback
        )

    async def find_product(self, product_reference: str) -> Product | None:
        return await self.product_database.find_product_by_reference(product_reference)

    def is_shop_article(self, product: Product) -> bool:
        return self.onlineshop_controller is not None and self.onlineshop_controller.is_shop_article(product)

    # Unit price of an article for the quantity and finishing, with the extra margin, as a new quote prices it (see parse_quote_result):
    # shop or price list first, else the catalogue price. None when the article cannot be priced.
    async def price_article(
        self, product: Product, quantity: float, finishing: str, finishing_sides: int, details: str, order: OrderQuantities = OWN_QUANTITY
    ) -> float | None:
        calculated_price = self._price_line(product, quantity, finishing, finishing_sides, details, order)
        price = calculated_price if calculated_price is not None else product.unit_price
        if price is None:
            return None
        quote_configuration = await self.quote_configuration_database.get_quote_configuration()
        return round(price * (1 + quote_configuration.extra_margin_percentage / 100), 2)

    def shop_warnings(
        self, product: Product, quantity: float, finishing: str, finishing_sides: int, details: str, tier_quantity: float = 0
    ) -> list[str]:
        if self.onlineshop_controller is None or not self.onlineshop_controller.is_shop_article(product):
            return []
        return self.onlineshop_controller.warnings(product.product_reference, quantity, finishing, finishing_sides, details, tier_quantity)

    def render_quote_pdf(self, quote: Quote, issue_date: date) -> bytes:
        return self.quote_renderer.render(quote=quote, issue_date=issue_date)

    async def _generate_quote(
        self,
        message: str,
        extracted_fields: list[ExtractedField],
        similar_documents: list[SimilarDocument],
        quote: Quote | None,
        feedback: str | None,
        quantity_missing: bool = False,
    ) -> Quote:
        quote_configuration = await self.quote_configuration_database.get_quote_configuration()
        products = await self.product_database.get_products()
        request = format_quote_request(message=message, extracted_fields=extracted_fields)
        # Products are selected by the message and the extracted values, not by the field labels ("Artikel", "Menge", "Veredelung"
        # would match products like "Artikel-Finder"). The quote being adjusted keeps its products available, and the feedback can
        # name another one.
        selection_text = " ".join(
            [
                message,
                *(str(field.value) for field in extracted_fields if field.value is not None),
                feedback or "",
                *(line.product_reference or "" for line in (quote.lines if quote is not None else [])),
            ]
        )
        # A price list article that is also in the shop is quoted as the shop article, so the price list product is left out.
        offered_products = [product for product in products if not self._is_covered_by_shop(product)]
        selected = select_products(offered_products, selection_text, self._is_bulk_product)
        # A shop article named by its supplier article number always goes along, with that number, also when the request does not
        # use its shop name.
        numbered = self._shop_products_by_supplier_number(offered_products, selection_text)
        prompt_products = [
            self._with_shop_finishings(product, selection_text)
            for product in [*numbered, *(product for product in selected if product not in numbered)]
        ]
        adjustment = (
            format_quote_adjustment(quote=quote, feedback=feedback, extra_margin_percentage=quote_configuration.extra_margin_percentage)
            if quote is not None and feedback is not None
            else None
        )
        prompt = build_quote_prompt(
            configuration=quote_configuration,
            request=request,
            products=format_product_catalogue(prompt_products),
            finishings=self._format_finishings(),
            similar_offers=await self._read_similar_offers(similar_documents),
            adjustment=adjustment,
        )
        result = await self.llm.call_tool(
            messages=[LLMMessage(role=LLMRole.SYSTEM, content=QUOTE_SYSTEM_PROMPT), LLMMessage(role=LLMRole.USER, content=prompt)],
            tool=build_quote_tool(),
        )
        try:
            new_quote = parse_quote_result(
                result=result,
                products=products,
                extra_margin_percentage=quote_configuration.extra_margin_percentage,
                line_pricer=self._price_line if self.price_list_controller is not None or self.onlineshop_controller is not None else None,
                quantity_missing=quantity_missing,
            )
        except ValidationError as e:
            logger.error(f"Error parsing the quote returned by the model: {e}")
            raise LLMResponseError("The model returned a quote that does not match the build_quote tool") from e
        new_quote = self._with_order_tiers(
            self._with_shop_rules(
                new_quote, message, products, quantity_missing, self.budget_of(extracted_fields) if quantity_missing else None
            ),
            products,
        )
        new_quote = await self._with_alternatives(self._with_known_currency(new_quote, quote), quote)
        return self.quote_completer(new_quote, quote) if self.quote_completer is not None else new_quote

    # A shop article ordered in several colours together costs what the total costs (Tim, 21.12.2026), unless its supplier is known to
    # price each colour by itself.
    def _with_order_tiers(self, quote: Quote, products: list[Product]) -> Quote:
        shop = self.onlineshop_controller
        if shop is None or not any(line.colours_together for line in quote.lines):
            return quote
        by_reference = {product.product_reference: product for product in products}
        lines = [
            line.model_copy(
                update={"colours_together": line.colours_together and shop.counts_colours_together(line.product_reference or "")}
            )
            for line in quote.lines
        ]
        orders = order_quantities([self._ordered_colour(line) for line in lines])
        for index, (line, order) in enumerate(zip(lines, orders, strict=True)):
            product = by_reference.get(line.product_reference or "")
            if not order.tier or product is None:
                continue
            text = _variant_text(line)
            alone = self._price_line(product, line.quantity, line.finishing, line.finishing_sides, text)
            together = self._price_line(product, line.quantity, line.finishing, line.finishing_sides, text, order)
            if not alone or together is None:
                continue
            # Keeps an extra margin the line had over the shop price.
            unit_price = round(together * line.unit_price / alone, PRICE_DECIMALS)
            lines[index] = line.model_copy(
                update={
                    "tier_quantity": order.tier,
                    "setup_quantity": order.setup,
                    "unit_price": unit_price,
                    "total": round(unit_price * line.quantity, PRICE_DECIMALS),
                }
            )
        return quote.model_copy(update={"lines": lines, "total": round(sum(line.total for line in lines), PRICE_DECIMALS)})

    def _ordered_colour(self, line: QuoteLine) -> OrderedColour:
        shop = self.onlineshop_controller
        reference = line.product_reference or ""
        counts = line.colours_together and shop is not None and shop.find_article(reference) is not None
        return OrderedColour(
            article=(reference, line.finishing, line.finishing_sides) if counts else None,
            colour=line.colour,
            quantity=line.quantity,
            finishing=finishing_key(line.details),
        )

    # The shop's minimum quantity counts for the total of an article ordered in several colours (Tim, 21.12.2026), unless its supplier
    # is known to take each colour by itself: the quantity to quote for each line of such an order (raised in proportion where the total
    # is below the minimum), None for every other line, and what the salesperson and the customer read about it.
    def _colour_minimums(self, lines: list[QuoteLine]) -> tuple[list[float | None], list[str], list[str]]:
        shop = self.onlineshop_controller
        quantities: list[float | None] = [None] * len(lines)
        questions, notes = [], []
        if shop is None or not any(line.colours_together for line in lines):
            return quantities, questions, notes
        colours = [self._ordered_colour(line) for line in lines]
        orders = order_quantities(colours)
        for article in dict.fromkeys(colour.article for colour, order in zip(colours, orders, strict=True) if order.tier):
            members = [index for index, colour in enumerate(colours) if colour.article == article]
            reference = lines[members[0]].product_reference or ""
            minimum = max(shop.minimum_quantity(reference, _variant_text(lines[index])) for index in members)
            wanted = [lines[index].quantity for index in members]
            if not shop.counts_colours_together(reference) or min(wanted) >= minimum:
                continue
            raised = raised_to_minimum(wanted, minimum)
            for index, quantity in zip(members, raised, strict=True):
                quantities[index] = quantity
            title = _line_title(lines[members[0]])
            if raised == wanted:
                questions.append(COLOUR_MINIMUM_REACHED.format(title=title, minimum=minimum, total=sum(wanted)))
                continue
            split = " + ".join(f"{quantity:g}" for quantity in raised)
            questions.append(COLOUR_MINIMUM_RAISED.format(title=title, minimum=minimum, total=sum(wanted), split=split))
            notes.append(COLOUR_MINIMUM_NOTE.format(title=title, minimum=minimum, total=sum(wanted), split=split))
        return quantities, questions, notes

    # The currency the customer asks for (Tim, 21.12.2026) is set, and the salesperson reads it. Without a rate for it the quote stays
    # in CHF.
    def _with_known_currency(self, quote: Quote, previous: Quote | None) -> Quote:
        if quote.currency == QuoteCurrency.CHF or (previous is not None and previous.currency == quote.currency):
            return quote
        rate = self.onlineshop_controller.quote_exchange_rate(quote.currency) if self.onlineshop_controller is not None else None
        text = CURRENCY_SET if rate else CURRENCY_WITHOUT_RATE
        questions = [*quote.questions_for_sales, text.format(currency=quote.currency)]
        return quote.model_copy(
            update={"currency": quote.currency if rate else QuoteCurrency.CHF, "questions_for_sales": list(dict.fromkeys(questions))}
        )

    # The pop-up of articles the customer cannot get as asked gets the two most similar shop articles; an adjustment keeps the alerts
    # of the quote it replaces for articles still in it (its quantity is already the minimum, so the rule does not find them again).
    async def _with_alternatives(self, quote: Quote, previous: Quote | None) -> Quote:
        if self.onlineshop_controller is None:
            return quote
        references = {line.product_reference for line in quote.lines}
        found = {alert.product_reference for alert in quote.shop_alerts}
        kept = [
            alert
            for alert in (previous.shop_alerts if previous is not None else [])
            if alert.product_reference in references and alert.product_reference not in found
        ]
        alerts = []
        for alert in [*quote.shop_alerts, *kept]:
            if not alert.alternatives:
                alternatives = await self.onlineshop_controller.alternatives(alert.product_reference, alert.quantity)
                alert = alert.model_copy(update={"alternatives": alternatives})
            alerts.append(alert)
        return quote.model_copy(update={"shop_alerts": alerts})

    # Shop articles follow the shop (Tim, 10.12.2026, R01): a quantity below the shop's minimum is quoted with the minimum, told to sales
    # and to the customer; a print gets as many colours as the customer's logos have, when the article offers that.
    # budget: what the customer wants to spend when the request names no quantity.
    def _with_shop_rules(
        self, quote: Quote, message: str, products: list[Product], quantity_missing: bool = False, budget: float | None = None
    ) -> Quote:
        if self.onlineshop_controller is None:
            return quote
        shop = self.onlineshop_controller
        by_reference = {product.product_reference: product for product in products}
        logos = LOGO_COLOURS_LINE.findall(message)
        colours = max((int(count) for _, count, _ in logos), default=0)
        logo_text = "; ".join(f"«{name}» {count}-farbig ({names})" for name, count, names in logos)
        lines: list[QuoteLine] = []
        questions = list(quote.questions_for_sales)
        notes = list(quote.customer_notes)
        alerts: list[ShopAlert] = []
        drop_colour_questions = drop_quantity_questions = False
        # Versions of an article that already stand in their quantities (see quote_quantities): the model may have written several.
        in_quantities: set[tuple[str, str, str, str]] = set()
        colour_quantities, colour_questions, colour_notes = self._colour_minimums([] if quantity_missing else quote.lines)
        questions += colour_questions
        notes += colour_notes
        drop_minimum_questions = bool(colour_questions)
        # A budget sets the quantity of one article; how several share it, the request does not say.
        shop_articles = {
            line.product_reference
            for line in quote.lines
            if line.type == QuoteLineType.PRODUCT and shop.find_article(line.product_reference or "") is not None
        }
        for index, line in enumerate(quote.lines):
            product = by_reference.get(line.product_reference or "")
            description = line.description
            if line.type != QuoteLineType.PRODUCT or product is None or not shop.is_shop_article(product):
                lines.append(line)
                continue
            title = _line_title(line)
            variant_text = _variant_text(line)
            of_order = colour_quantities[index] if index < len(colour_quantities) else None
            # Without a quantity in the request, one the model wrote is made up.
            quantity = 0 if quantity_missing else line.quantity
            finishing, details = line.finishing, line.details
            if colours and finishing:
                changed = shop.finishing_with_colours(product.product_reference, finishing, colours)
                if changed != finishing:
                    finishing = changed
                    details = COLOUR_COUNT.sub(f"{colours}-farbig", details)
                    drop_colour_questions = True
                    questions.append(f"{title}: Druck {colours}-farbig gerechnet, wie die Logos im Anhang ({logo_text}); bitte prüfen.")
            details = finishing_with_positions(
                details, shop.finishing_positions(product.product_reference, finishing, line.finishing_sides, variant_text)
            )
            minimum = shop.minimum_quantity(product.product_reference, variant_text)
            reasons = []
            if minimum and 0 < quantity < minimum and of_order is None:
                reasons.append(f"Gewünscht sind {quantity:g} Stk., im Onlineshop ist der Artikel erst ab {minimum:g} Stk. bestellbar.")
            shortage = shop.stock_shortage(product.product_reference, quantity, line.colour, variant_text)
            if shortage:
                reasons.append(f"Nicht genug an Lager für {quantity:g} Stk.: {shortage}.")
            if reasons:
                alerts.append(
                    ShopAlert(product_reference=product.product_reference, title=title, quantity=quantity, reason=" ".join(reasons))
                )
            quantities = [quantity if of_order is None else of_order]
            if minimum and quantity <= 0:
                # No quantity in the request: the shop's smallest quantity and the next larger ones, each its own position, and the
                # salesperson asks the customer (Tim, 14. and 15.12.2026); the quote itself says nothing about it.
                drop_minimum_questions = drop_quantity_questions = True
                details = MINIMUM_NOTE_LINE.sub("", details).rstrip("\n")
                description = MINIMUM_NOTE_LINE.sub("", description).rstrip("\n")
                version = (product.product_reference, line.colour, finishing, " ".join(details.split()))
                if version in in_quantities:
                    continue
                in_quantities.add(version)
                price_before = self._price_line(product, line.quantity, line.finishing, line.finishing_sides, variant_text)
                share = line.unit_price / price_before if price_before else 1.0
                fitting = (
                    shop.budget_quantity(product.product_reference, finishing, line.finishing_sides, variant_text, budget / share)
                    if budget and share > 0 and len(shop_articles) == 1
                    else None
                )
                if fitting is not None and budget:
                    quantities = [fitting[0]]
                    question, note = _budget_texts(title, budget, fitting[0], round(fitting[1] * share, 2))
                    questions.append(question)
                    notes.append(note)
                else:
                    quantities = shop.quote_quantities(product.product_reference, finishing, line.finishing_sides, variant_text) or [
                        minimum
                    ]
                    price = self._price_line(product, minimum, finishing, line.finishing_sides, variant_text) or 0
                    least = shop.get_config().minimum_position_total
                    question = _quantity_question(title, quantities, minimum, least if round(price * minimum, 2) < least else 0)
                    questions.append(f"{question} {BUDGET_SHARED.format(budget=_francs(budget))}" if budget else question)
            elif minimum and quantity < minimum and of_order is None:
                drop_minimum_questions = True
                wanted = "Übernommen sind" if line.quantity_taken else "Kunde wünscht"
                questions.append(
                    f"{title}: {wanted} {quantity:g} Stk., im Onlineshop erst ab {minimum:g} Stk. bestellbar; "
                    f"offeriert mit der Mindestmenge {minimum:g} Stk. Die Antwortmail sagt das dem Kunden."
                )
                notes.append(f"{title}: Mindestbestellmenge {minimum:g} Stück, darum offerieren wir {minimum:g} statt {quantity:g} Stück.")
                quantities = [minimum]
            if (quantities, finishing) == ([line.quantity], line.finishing):
                lines.append(line.model_copy(update={"description": description, "details": details}))
                continue
            before = self._price_line(product, line.quantity, line.finishing, line.finishing_sides, variant_text)
            for quantity in quantities:
                after = self._price_line(product, quantity, finishing, line.finishing_sides, variant_text)
                if after is None:
                    lines.append(line)
                    break
                # Keeps an extra margin the line had over the shop price.
                unit_price = round(after * (line.unit_price / before if before else 1.0), PRICE_DECIMALS)
                lines.append(
                    line.model_copy(
                        update={
                            "quantity": quantity,
                            "finishing": finishing,
                            "description": description,
                            "details": details,
                            "unit_price": unit_price,
                            "total": round(unit_price * quantity, PRICE_DECIMALS),
                        }
                    )
                )
        model_questions = [
            question
            for question in quote.questions_for_sales
            if not (drop_colour_questions and COLOUR_QUESTION.search(question))
            and not (drop_minimum_questions and MINIMUM_QUESTION.search(question))
            and not (drop_quantity_questions and QUANTITY_QUESTION.search(question))
        ]
        own_questions = questions[len(quote.questions_for_sales) :]
        return quote.model_copy(
            update={
                "lines": lines,
                "total": round(sum(line.total for line in lines), PRICE_DECIMALS),
                "questions_for_sales": [*model_questions, *own_questions],
                "customer_notes": notes,
                "shop_alerts": alerts,
            }
        )

    # Products of whole price lists or of the shop export: too many for the prompt, so only those matching the request go along.
    def _is_bulk_product(self, product: Product) -> bool:
        if self.onlineshop_controller is not None and is_shop_product(product.spec):
            return True
        return self.price_list_controller is not None and self.price_list_controller.is_priced_from_list(product)

    def _is_covered_by_shop(self, product: Product) -> bool:
        return self.onlineshop_controller is not None and self.onlineshop_controller.covers_price_list_product(product)

    def _shop_products_by_supplier_number(self, products: list[Product], text: str) -> list[Product]:
        if self.onlineshop_controller is None:
            return []
        by_reference = {product.product_reference: product for product in products}
        references = [reference for reference, _ in self.onlineshop_controller.articles_by_supplier_number(text)]
        # A mistyped number of our own: the article goes along when the text also names it; sales reads that the number is not known
        # (see QuoteDraftController._checks_of_request).
        for _, similar in self.onlineshop_controller.unknown_numbers(text):
            references += [article.sku for article in similar if article.sku not in references and names_article(text, article.name)]
        return [by_reference[reference] for reference in references if reference in by_reference]

    # The finishings of a shop article, and the supplier article number the request names, are added for the prompt only; the
    # catalogue keeps the product as imported.
    def _with_shop_finishings(self, product: Product, request: str = "") -> Product:
        if self.onlineshop_controller is None:
            return product
        added = {
            "Veredelungen": self.onlineshop_controller.finishing_options(product.product_reference),
            SUPPLIER_NUMBER_SPEC_KEY: self.onlineshop_controller.named_supplier_numbers(product.product_reference, request),
        }
        added = {key: value for key, value in added.items() if value}
        return product.model_copy(update={"spec": {**product.spec, **added}}) if added else product

    def _price_line(
        self, product: Product, quantity: float, finishing: str, finishing_sides: int, details: str, order: OrderQuantities = OWN_QUANTITY
    ) -> float | None:
        if self.onlineshop_controller is not None and self.onlineshop_controller.is_shop_article(product):
            return self.onlineshop_controller.price(
                product.product_reference, quantity, finishing, finishing_sides, details, order.tier, order.setup
            )
        if self.price_list_controller is None or not self.price_list_controller.is_priced_from_list(product):
            return None
        return self.price_list_controller.price(product.product_reference, quantity, finishing, finishing_sides)

    def _format_finishings(self) -> str:
        if self.price_list_controller is None:
            return ""
        return "\n".join(
            f"- {supplier}: " + "; ".join(f"{option.id}: {option.label}" for option in options)
            for supplier, options in self.price_list_controller.all_finishings().items()
        )

    async def _read_similar_offers(self, similar_documents: list[SimilarDocument]) -> str:
        offer_texts = []
        for similar_document in similar_documents:
            if similar_document.category != DocumentCategory.OFFER:
                continue
            # An offer deleted or unreadable since indexing must not fail the whole run; the other offers are still used.
            try:
                offer_text = await read_document_text(
                    document_file_storage=self.document_file_storage,
                    document_readers=self.document_readers,
                    file_name=similar_document.file_name,
                )
            except Exception as e:
                logger.warning(f"Skipping similar offer {similar_document.file_name}: {e}")
                continue
            offer_texts.append(f"### {similar_document.file_name}\n{offer_text}")
        return "\n\n".join(offer_texts) or NO_SIMILAR_OFFERS


# What the salesperson reads when the request names no quantity: the quantities quoted, and why they start above the shop's minimum:
# least is the smallest total of a position when the minimum stays below it, 0 when the finishing needs more pieces.
def _line_title(line: QuoteLine) -> str:
    return line.description.strip().splitlines()[0] if line.description.strip() else line.product_reference or ""


# The text that picks the variant of a shop article: its colour and its details.
def _variant_text(line: QuoteLine) -> str:
    return f"Artikelfarbe {line.colour}\n{line.details}" if line.colour else line.details


def _francs(amount: float) -> str:
    return f"{amount:,.2f}".replace(",", "'").removesuffix(".00")


# What sales and the customer read about the quantity a budget gives.
def _budget_texts(title: str, budget: float, quantity: float, total: float) -> tuple[str, str]:
    values = {"title": title, "budget": _francs(budget), "quantity": f"{quantity:g}", "total": _francs(total)}
    if total > budget:
        return BUDGET_TOO_SMALL.format(**values), BUDGET_TOO_SMALL_NOTE.format(**values)
    return BUDGET_FITS.format(**values), BUDGET_FITS_NOTE.format(**values)


def _quantity_question(title: str, quantities: list[float], minimum: float, least: float) -> str:
    texts = [f"{quantity:g}" for quantity in quantities]
    listed = " und ".join([", ".join(texts[:-1]), texts[-1]]) if len(texts) > 1 else texts[0]
    if quantities[0] == minimum:
        start = "ab der Mindestmenge im Onlineshop"
    elif least:
        start = f"die Mindestmenge im Onlineshop, {minimum:g} Stk., liegt unter CHF {least:g} Totalwert"
    else:
        start = f"der Artikel hat im Onlineshop die Mindestmenge {minimum:g} Stk., diese Veredelung erst ab {quantities[0]:g} Stk."
    return f"{title}: Keine Menge angefragt; offeriert mit {listed} Stk. ({start}). Bitte beim Kunden nachfragen (z. B. telefonisch)."
