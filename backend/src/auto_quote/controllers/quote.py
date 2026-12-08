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
from auto_quote.models.extraction import ExtractedField, SimilarDocument
from auto_quote.models.indexed_document import DocumentCategory
from auto_quote.models.product import Product, ProductDatabase
from auto_quote.models.quote import Quote
from auto_quote.models.quote_configuration import QuoteConfigurationDatabase
from auto_quote.onlineshop.catalogue import is_shop_product
from auto_quote.utils.product_selection import select_products
from auto_quote.utils.quote_prompt import (
    QUOTE_SYSTEM_PROMPT,
    SUPPLIER_NUMBER_SPEC_KEY,
    build_quote_prompt,
    build_quote_tool,
    format_product_catalogue,
    format_quote_adjustment,
    format_quote_request,
    parse_quote_result,
)


NO_SIMILAR_OFFERS = "No similar offers found."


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

    async def build_quote(self, message: str, extracted_fields: list[ExtractedField], similar_documents: list[SimilarDocument]) -> Quote:
        return await self._generate_quote(
            message=message, extracted_fields=extracted_fields, similar_documents=similar_documents, quote=None, feedback=None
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
    async def price_article(self, product: Product, quantity: float, finishing: str, finishing_sides: int, details: str) -> float | None:
        calculated_price = self._price_line(product, quantity, finishing, finishing_sides, details)
        price = calculated_price if calculated_price is not None else product.unit_price
        if price is None:
            return None
        quote_configuration = await self.quote_configuration_database.get_quote_configuration()
        return round(price * (1 + quote_configuration.extra_margin_percentage / 100), 2)

    def shop_warnings(self, product: Product, quantity: float, finishing: str, finishing_sides: int, details: str) -> list[str]:
        if self.onlineshop_controller is None or not self.onlineshop_controller.is_shop_article(product):
            return []
        return self.onlineshop_controller.warnings(product.product_reference, quantity, finishing, finishing_sides, details)

    def render_quote_pdf(self, quote: Quote, issue_date: date) -> bytes:
        return self.quote_renderer.render(quote=quote, issue_date=issue_date)

    async def _generate_quote(
        self,
        message: str,
        extracted_fields: list[ExtractedField],
        similar_documents: list[SimilarDocument],
        quote: Quote | None,
        feedback: str | None,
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
            )
        except ValidationError as e:
            logger.error(f"Error parsing the quote returned by the model: {e}")
            raise LLMResponseError("The model returned a quote that does not match the build_quote tool") from e
        return self.quote_completer(new_quote, quote) if self.quote_completer is not None else new_quote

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
        return [
            by_reference[reference]
            for reference, _ in self.onlineshop_controller.articles_by_supplier_number(text)
            if reference in by_reference
        ]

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

    def _price_line(self, product: Product, quantity: float, finishing: str, finishing_sides: int, details: str) -> float | None:
        if self.onlineshop_controller is not None and self.onlineshop_controller.is_shop_article(product):
            return self.onlineshop_controller.price(product.product_reference, quantity, finishing, finishing_sides, details)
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
