import asyncio
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from math import ceil
from pathlib import Path

from loguru import logger

from auto_quote.errors import ConfigurationFileError
from auto_quote.models.product import Product, ProductDatabase, ProductInput
from auto_quote.models.quote import Quote, QuoteLineType, ShopAlternative
from auto_quote.models.quote_calculation import CalculatedComponent, CalculationComponent
from auto_quote.onlineshop.catalogue import build_shop_product, format_finishings, is_shop_product
from auto_quote.onlineshop.live import LiveArticle, LiveShopPrices
from auto_quote.onlineshop.models import (
    ExchangeRates,
    ImportedShopFile,
    LeadTime,
    ShopArticle,
    ShopConfig,
    ShopDeliveryTime,
    ShopImportResult,
    ShopIndex,
    ShopVariant,
)
from auto_quote.onlineshop.price_checks import PreviousPrices, compare_exports, pieces
from auto_quote.onlineshop.pricing import (
    ShopPricing,
    article_supplier,
    finishing_positions,
    handling_rule,
    is_setup,
    price_configuration,
    round_to_step,
    sales_exchange_rate,
    stock_text,
    tier_for,
    with_live_stock,
)
from auto_quote.onlineshop.reader import read_shop_export
from auto_quote.onlineshop.search import (
    ShopArticleInfo,
    ShopArticleOptions,
    ShopSearch,
    ShopSearchResult,
    article_info,
    article_options,
    supplier_number,
    variant_size,
)
from auto_quote.price_lists.calculation import calculate_components, decimal, round_cent
from auto_quote.price_lists.catalogue import is_price_list_product
from auto_quote.utils.delivery_dates import delivery_window
from auto_quote.utils.finishing_text import finishing_lines, finishing_text_lines, with_finishing_lines
from auto_quote.utils.offer_text import finishing_parts
from auto_quote.utils.product_reference import normalize_product_reference
from auto_quote.utils.request_checks import numbers_like_own, similar_numbers


# The newest file of each kind in the export folder is imported: the product export of the PIM (the RPA export with the articles, or the
# full export that also has the printing techniques, discount groups and suppliers) and, for exports without the techniques, their CSV.
PRODUCT_EXPORT_PATTERN = "export_*.json"
# A shop link carries the variant its page happened to show («?variant=…»), no colour the customer chose (Tim, 10.12.2026: the link of
# a real request showed a red pen, the request named no colour, so the text lists all colours). Such a number names no variant.
LINK_VARIANT = re.compile(r"[?&]variant=([\w-]+)", re.IGNORECASE)
TECHNIQUES_PATTERN = "Drucktechniken*.csv"
FINISHING_SEPARATOR = "+"
# A code starts with its supplier's number; a «+» elsewhere belongs to the code («<number>_a+_…»).
_CODE_BREAK = re.compile(r"\+(?=\s*\d+_)")
# The shop's configurator: under 3 days of the supplier and transport it takes 20 (its default).
SHOP_MINIMUM_DELIVERY_DAYS = 3
# How many larger quantity steps are quoted next to the first one when the request names no quantity (Tim, 15.12.2026).
FURTHER_QUANTITIES = 3
# Alternatives for an article the customer cannot get as asked: the two most similar of the closest candidates (Tim, 14.12.2026).
ALTERNATIVE_COUNT = 2
# Where the search for the quantity that fits a budget stops.
MAX_BUDGET_QUANTITY = 1_000_000
ALTERNATIVE_CANDIDATES = 20
SHOP_DEFAULT_DELIVERY_DAYS = 20
# Beside the index: the prices of the export before that changed a lot (see onlineshop/price_checks.py).
PREVIOUS_PRICES_FILE = "preise_vorher.json"
# How many alternatives are looked up in the shop for their stock of today; each takes a second or two.
LIVE_ALTERNATIVES = 4
FINISHING_TEXT_PREFIX = "Veredelung: "
UNNAMED_TECHNIQUE = "Druck"
_FINISHING_PART = re.compile(r"veredelung\s*\d*\s*:", re.IGNORECASE)
_ARTICLE_NUMBER = re.compile(r"[^0-9a-z]")
# Supplier article numbers in a text («Art.-Nr. AB1234-05», «1234.5678.00»): words without spaces and brackets; compared without
# separators, with at least one digit and five characters, so a postcode, a quantity or a size does not count.
_NUMBER_TOKEN = re.compile(r"[^\s,;()\[\]«»\"'<>|/]+")
# bb's own article numbers of the shop («100_02519»), also inside a shop link («…-100-02518?variant=100_02519»).
_COLOUR_COUNT = re.compile(r"(\d+)-farbig")
_SHOP_NUMBER = re.compile(r"(?<!\d)\d{3,4}[_-]\d{5}(?!\d)")
_REFILL_COLOUR = re.compile(r"\bMine:\s*([A-Za-zÄÖÜäöü]+)")
_REFILL_COLOURS = {"blue": "Blau", "black": "Schwarz", "red": "Rot", "green": "Grün"}
# A refill colour the request names: «blaue Mine», «Mine schwarz», «schwarzschreibend», «Minenfarbe: Blau».
_REFILL_NAMED = r"\b{stem}\w*[\s-]*(?:mine|schreibend)|\bmine\w*\s*:?\s*(?:in\s+)?{stem}"
_REFILL_STEMS = {"Blau": "blau", "Schwarz": "schwarz", "Rot": "rot", "Grün": "gr(?:ü|ue)n"}
PICTURE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif")
# The order number of a variant up to its colour or size: «AB1234-05», «1234.5678 Herren Hose ... - Grün / 114» -> «1234.5678».
_ORDER_NUMBER_END = re.compile(r"\s+/\s+|\s+-\s+|:\s|\s")
_SUPPLIER_PREFIX = re.compile(r"^\d+_")
MIN_NUMBER_KEY_LENGTH = 5
MAX_NUMBERED_ARTICLES = 5
SUPPLIER_NUMBER_REASON = "Lieferanten-Artikelnummer"
_WORD = re.compile(r"[\wäöüÄÖÜ]+")
_SIZE_LINE = re.compile(r"grösse:\s*((?:(?!grösse:)[^\n])+)", re.IGNORECASE)
_SIZE_PART = re.compile(r"(?:^|,)\s*(?:\d+\s*[x×]\s*)?([0-9A-Za-z]{1,5})\s*(?=,|$)")
# The colour of the print («Druckfarbe Schwarz», «1-farbig schwarz», «1 colour black», «Pantone 286»), not of the article: it must not
# pick the variant (test case 08.12.2026: a white pen with black print became the black pen).
_PRINT_COLOUR = re.compile(
    r"(?:druck|print|logo)[-\s]?(?:farben?|colou?rs?)\s*:?[^\n,;.]*"
    r"|\b\d+\s*-?\s*(?:farbig|colou?rs?|c)\b[^\n,;.]*"
    r"|\b(?:pantone|pms|hks)\b[^\n,;.]*",
    re.IGNORECASE,
)
# The colour of the article named as such («Artikelfarbe Weiss», «Farbe: Rot»): it counts before other colour words in the text.
_ARTICLE_COLOUR = re.compile(
    r"(?:artikel|produkt|article|product)[-\s]?(?:farbe|colou?r)\s*:?([^\n,;.]*)|\bfarbe\s*:([^\n,;.]*)", re.IGNORECASE
)


@dataclass
class ShopLineCalculation:
    components: list[CalculatedComponent]
    note: str
    cost_complete: bool
    # Points to check: prices that are probably typing errors in the PIM.
    price_hints: list[str] = field(default_factory=list)
    # Stock and delivery date as the shop shows them today.
    shop_info: str = ""


# How long the shop articles of an order take: the slowest one decides.
@dataclass
class OrderDelivery:
    time: ShopDeliveryTime
    # The shop shows the customer the date of every article.
    shown: bool


class OnlineshopController:
    """Turns the online shop export into the product catalogue and prices quote lines as the shop's configurator does.

    Shop articles are quoted at the price a customer gets when configuring the article with its finishing in the shop (article tier
    price, print price per position, one-off costs and handling per position), rounded as the ShopConfig says. Articles that are not in
    the shop are priced from the supplier price lists (see PriceListController)."""

    def __init__(self, product_database: ProductDatabase, source_folder: Path | None, data_file: Path, config_file: Path):
        self.product_database = product_database
        self.source_folder = source_folder
        self.data_file = data_file
        self.config_file = config_file
        # References of the lines that are no articles (postage, ancillary costs; see QuoteTemplate), set where the template is loaded.
        self.service_line_prefixes: list[str] = []
        self._index: ShopIndex | None = None
        self._index_mtime: float | None = None
        self._covered: set[str] = set()
        # Supplier article numbers (without separators) -> (shop article, variant or "" for the article number alone).
        self._numbers: dict[str, list[tuple[str, str]]] = {}
        self._live: LiveShopPrices | None = None
        self._previous: PreviousPrices | None = None
        self._previous_mtime: float | None = None
        self._search: ShopSearch | None = None
        self._supplier_name_index: ShopIndex | None = None
        self._supplier_name_cache: dict[str, str] = {}

    async def import_shop(self) -> ShopImportResult:
        product_file = self._newest(PRODUCT_EXPORT_PATTERN)
        assert product_file is not None
        techniques_file = self._newest(TECHNIQUES_PATTERN, required=False)
        logger.info(f"Importing online shop export {product_file.name}" + (f" with {techniques_file.name}" if techniques_file else ""))
        export = await asyncio.to_thread(read_shop_export, product_file, techniques_file)
        index = export.index

        existing = {
            normalize_product_reference(product.product_reference): product for product in await self.product_database.get_products()
        }
        created: list[ProductInput] = []
        updated: dict[str, ProductInput] = {}
        kept = 0
        seen = set()
        for sku, article in index.articles.items():
            key = normalize_product_reference(sku)
            seen.add(key)
            product_input = build_shop_product(article, export.texts[sku], product_file.name)
            product = existing.get(key)
            if product is None:
                created.append(product_input)
            elif is_shop_product(product.spec):
                updated[product.id] = product_input
            else:
                # Entered by hand (e.g. a test article with an agreed text): kept, but still priced from the shop.
                kept += 1
        removed = [product.id for key, product in existing.items() if is_shop_product(product.spec) and key not in seen]
        await self.product_database.apply_product_changes(created=created, updated=updated, deleted=removed)
        await asyncio.to_thread(self._save_previous_prices, index)
        await asyncio.to_thread(self._save, index)
        self.get_config()
        return ShopImportResult(
            files=[
                ImportedShopFile(file_name=product_file.name, records=export.records),
                *(
                    [ImportedShopFile(file_name=techniques_file.name, records=len(index.techniques))]
                    if techniques_file is not None and techniques_file.name in index.source_files
                    else []
                ),
            ],
            articles=len(index.articles),
            variants=sum(len(article.variants) for article in index.articles.values()),
            techniques=len(index.techniques),
            created_products=len(created),
            updated_products=len(updated),
            kept_products=kept,
            removed_products=len(removed),
            warnings=export.warnings,
        )

    def get_index(self) -> ShopIndex:
        if not self.data_file.is_file():
            return ShopIndex()
        mtime = self.data_file.stat().st_mtime
        if self._index is None or self._index_mtime != mtime:
            self._index = ShopIndex.model_validate_json(self.data_file.read_bytes())
            self._index_mtime = mtime
            self._covered = {key for article in self._index.articles.values() if (key := _supplier_article_key(article.supplier_id))}
            self._numbers = _supplier_numbers(self._index)
        return self._index

    @property
    def _previous_prices_file(self) -> Path:
        return self.data_file.parent / PREVIOUS_PRICES_FILE

    # The prices of the export before that changed a lot, for the points to check; empty without them.
    def _previous_prices(self) -> PreviousPrices:
        path = self._previous_prices_file
        mtime = path.stat().st_mtime if path.is_file() else None
        if self._previous is None or self._previous_mtime != mtime:
            self._previous = PreviousPrices()
            self._previous_mtime = mtime
            if mtime is not None:
                try:
                    self._previous = PreviousPrices.model_validate_json(path.read_bytes())
                except ValueError as e:
                    logger.warning(f"Previous shop prices not readable ({path}): {e}")
        return self._previous

    # Before the new index replaces the old one. The same export again keeps the comparison there is, a new one what still holds of it.
    def _save_previous_prices(self, index: ShopIndex) -> None:
        before = self.get_index()
        if not before.articles or before.source_files == index.source_files:
            return
        self._previous_prices_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._previous_prices_file.with_suffix(".tmp")
        temporary.write_text(compare_exports(index, before, self._previous_prices()).model_dump_json(), encoding="utf-8")
        temporary.replace(self._previous_prices_file)

    # Search by words for the salesperson and for alternatives; the words are built once per shop index (about a second).
    async def search(self, query: str, quantity: float, limit: int, exclude: set[str] | None = None) -> list[ShopSearchResult]:
        search = await self._get_search()
        # Articles the query names by their supplier article number come first.
        numbered = [reference for reference, _ in self.articles_by_supplier_number(query) if not exclude or reference not in exclude]
        found = [
            result.model_copy(update={"reason": SUPPLIER_NUMBER_REASON})
            for reference in numbered
            for result in search.search(reference, quantity, 1)
        ][:limit]
        if len(found) == limit:
            return found
        return found + search.search(query, quantity, limit - len(found), {*(exclude or set()), *numbered})

    async def similar(self, product_reference: str, quantity: float, limit: int) -> list[ShopSearchResult]:
        return (await self._get_search()).similar(product_reference.strip(), quantity, limit)

    # The most similar articles (same type, closest price) the customer can get as asked: from the minimum quantity on and, where the
    # PIM keeps the stock, enough in stock; when fewer fit, the closest of the others fill up.
    async def alternatives(self, product_reference: str, quantity: float, limit: int = ALTERNATIVE_COUNT) -> list[ShopAlternative]:
        found = await self.similar(product_reference, quantity, ALTERNATIVE_CANDIDATES)

        def fits(result: ShopSearchResult) -> bool:
            below_minimum = bool(result.min_quantity) and 0 < quantity < (result.min_quantity or 0)
            return not below_minimum and not self.stock_shortage(result.product_reference, quantity, live=False)

        # The stock of the export narrows the many candidates down, the shop's stock of today decides about the closest of them.
        fitting = [result for result in found if fits(result)]
        first = fitting[:LIVE_ALTERNATIVES]
        short = await asyncio.gather(*(asyncio.to_thread(self.stock_shortage, result.product_reference, quantity) for result in first))
        chosen = [result for result, shortage in zip(first, short, strict=True) if not shortage][:limit]
        chosen += fitting[LIVE_ALTERNATIVES:][: limit - len(chosen)]
        chosen += [result for result in found if result not in chosen][: limit - len(chosen)]
        return [
            ShopAlternative(
                product_reference=result.product_reference,
                name=result.name,
                price=result.price,
                min_quantity=result.min_quantity,
                stock=self._stock_of(result.product_reference),
                link=self.product_link(result.product_reference),
                reason=result.reason,
            )
            for result in chosen
        ]

    # More than the supplier has, where the PIM keeps the stock: stock plus the next incoming quantity of the variant the text names
    # (else of the colour, else of the best variant) below the quantity. The stock text, or "" when there is enough or no stock is kept.
    # The shop's stock of today, with live=False (or without the shop) the one of the export.
    def stock_shortage(self, product_reference: str, quantity: float, colour: str = "", text: str = "", live: bool = True) -> str:
        article = self.find_article(product_reference)
        if article is None or quantity <= 0 or not article.variants:
            return ""
        named = self.numbered_variant(product_reference, text) if text else None
        coloured = [variant for variant in article.variants if colour and variant.colour.casefold() == colour.strip().casefold()]
        variants = [named] if named is not None else coloured or article.variants
        today = self._live_article(article) if live else None
        if today is not None:
            variants = [with_live_stock(variant, today.variants.get(variant.sku)) for variant in variants]
        if any(variant.stock is None for variant in variants):
            return ""
        best = max(variants, key=lambda variant: (variant.stock or 0) + (variant.stock_incoming or 0))
        if (best.stock or 0) + (best.stock_incoming or 0) >= quantity:
            return ""
        return stock_text(self.get_index(), best, read_at=_read_at(today, best))

    # The stock of the variant with the most pieces (in stock and incoming), where the PIM keeps the stock.
    def _stock_of(self, product_reference: str) -> str:
        article = self.find_article(product_reference)
        if article is None:
            return ""
        today = self._live_article(article)
        variants = article.variants
        if today is not None:
            variants = [with_live_stock(variant, today.variants.get(variant.sku)) for variant in variants]
        kept = [variant for variant in variants if variant.stock is not None]
        best = max(kept, key=lambda variant: (variant.stock or 0) + (variant.stock_incoming or 0), default=None)
        return stock_text(self.get_index(), best, read_at=_read_at(today, best)) if best is not None else ""

    # What the shop shows of the article today; None when it cannot be read or the live prices are switched off.
    def _live_article(self, article: ShopArticle) -> LiveArticle | None:
        config = self.get_config()
        if not config.live_prices or not article.variants:
            return None
        return self._live_prices(config).get_article(article, _choose_variant(article, ""), config.live_cache_minutes)

    async def _get_search(self) -> ShopSearch:
        index = self.get_index()
        if self._search is None or self._search.index is not index:
            products = {product.product_reference: product for product in await self.product_database.get_products()}
            self._search = await asyncio.to_thread(ShopSearch, index, products)
        return self._search

    # Read on every use, so a changed rounding or exchange rate applies without restarting; written with the defaults if missing.
    def get_config(self) -> ShopConfig:
        if not self.config_file.is_file():
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            self.config_file.write_text(json.dumps(ShopConfig().model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")
            return ShopConfig()
        return ShopConfig.model_validate_json(self.config_file.read_text(encoding="utf-8"))

    # Only the rates change; the other settings of the file (and its notes) stay as they are.
    def set_exchange_rates(self, rates: ExchangeRates) -> ExchangeRates:
        self.get_config()
        raw = json.loads(self.config_file.read_text(encoding="utf-8"))
        raw["exchange_rates"] = rates.rates
        raw["quote_exchange_rates"] = rates.quote_rates
        ShopConfig.model_validate(raw)
        temporary = self.config_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.config_file)
        return self.get_exchange_rates()

    def get_exchange_rates(self) -> ExchangeRates:
        config = self.get_config()
        return ExchangeRates(rates=config.exchange_rates, quote_rates=config.quote_exchange_rates)

    # CHF per unit for a quote to the customer in that currency: the quote rate, else the purchase rate; None without either.
    def quote_exchange_rate(self, currency: str) -> float | None:
        return sales_exchange_rate(currency, self.get_config())

    # The company's rule for handling rows in that currency, also for supplier articles; None without one.
    def handling_rule(self, currency: str) -> dict | None:
        return handling_rule(currency, self.get_config())

    def find_article(self, product_reference: str) -> ShopArticle | None:
        return self.get_index().articles.get(product_reference.strip())

    # The shop article of an article or variant number.
    def article_for(self, product_reference: str) -> ShopArticle | None:
        reference = product_reference.strip()
        article = self.find_article(reference)
        if article is None and reference:
            article = next((item for item in self.get_index().articles.values() if any(v.sku == reference for v in item.variants)), None)
        return article

    # The article's page in the shop (Tim, 14.12.2026: every shop article has one). The export has no link field, but the shop builds
    # it from the German name and the number: «Tasse aus Keramik 300 ml» 140_00343 → /shop/tasse-aus-keramik-300-ml-140-00343, with
    # the variant of the colour (else the main variant) as ?variant=. Checked against the shop: a wrong name gives a 404.
    def product_link(self, product_reference: str, colour: str = "") -> str:
        reference = product_reference.strip()
        article = self.article_for(reference)
        if article is None or not article.name.strip():
            return ""
        wanted = colour.strip().casefold()
        variant = next((v.sku for v in article.variants if v.sku == reference), "") or next(
            (v.sku for v in article.variants if wanted and v.colour.strip().casefold() == wanted), ""
        )
        variant = variant or article.main_variant or article.sku
        base = self.get_config().shop_url.rstrip("/")
        return f"{base}/shop/{shop_slug(article.name)}-{article.sku.replace('_', '-')}?variant={variant}"

    def is_shop_article(self, product: Product) -> bool:
        return self.find_article(product.product_reference) is not None

    # A product of a supplier price list that is also in the shop: the shop article is quoted instead.
    def covers_price_list_product(self, product: Product) -> bool:
        if not is_price_list_product(product.spec):
            return False
        self.get_index()
        supplier = product.spec.get("Lieferant", "").split(" ")[0]
        numbers = [part.strip().split(" ")[-1] for part in product.spec.get("Lieferanten-Artikelnummern", "").split(";") if part.strip()]
        return any(_supplier_article_key(f"{supplier}_{number}") in self._covered for number in numbers)

    def article_options(self, product_reference: str) -> ShopArticleOptions | None:
        article = self.find_article(product_reference)
        return article_options(article, self.get_index()) if article is not None else None

    # Shop articles whose supplier article number the text names («AB1234-05» or «AB1234»), in the order of the text: the article
    # is in the shop although the request does not use its shop name (Tim's test 08.12.2026: a mug named by its supplier number was
    # quoted as an article to be bought in). bb's own numbers count too, also in a shop link (R01, 10.12.2026). Each with the variant
    # the number names, "" for the article number alone.
    def articles_by_supplier_number(self, text: str) -> list[tuple[str, str]]:
        self.get_index()
        found: dict[str, str] = {}
        text = LINK_VARIANT.sub(" ", text)
        for token in [*_NUMBER_TOKEN.findall(text), *_SHOP_NUMBER.findall(text)]:
            for article, variant in self._numbers.get(_number_key(token), []):
                if variant or article not in found:
                    found[article] = found.get(article) or variant
        return list(found.items())[:MAX_NUMBERED_ARTICLES]

    # The colour of the variant whose supplier article number the text names, "" if it names none of this article.
    def numbered_colour(self, product_reference: str, text: str) -> str:
        variant = self.numbered_variant(product_reference, text)
        return variant.colour if variant is not None else ""

    # The variant of the article whose number (bb's or the supplier's) the text names, None if it names none.
    # The refill colour line of a shop article (see refill_attributes); the variants of the chosen colour when there is one.
    def refill_attributes(self, product_reference: str, colour: str, request: str) -> list[str]:
        article = self.find_article(product_reference)
        if article is None:
            return []
        variants = [variant for variant in article.variants if colour and variant.colour == colour] or article.variants
        return refill_attributes(variants, request)

    def numbered_variant(self, product_reference: str, text: str) -> ShopVariant | None:
        article = self.find_article(product_reference)
        variant_sku = dict(self.articles_by_supplier_number(text)).get(product_reference.strip(), "") if article is not None else ""
        return next((variant for variant in article.variants if variant.sku == variant_sku), None) if article is not None else None

    # Numbers of the text written like the shop's own that no article has, each with the articles whose number is one typing error away
    # («100_0268» for «100_00268»).
    def unknown_numbers(self, text: str) -> list[tuple[str, list[ShopArticle]]]:
        articles = self.get_index().articles
        return [
            (number, [articles[reference] for reference in similar_numbers(number, articles)])
            for number in numbers_like_own(text)
            if self.article_for(number) is None
        ]

    # The colours the shop has for an article, in its order.
    def article_colours(self, product_reference: str) -> list[str]:
        article = self.find_article(product_reference)
        return list(dict.fromkeys(variant.colour for variant in article.variants if variant.colour)) if article is not None else []

    # The names of the techniques («Tampondruck») of these codes; without codes of all the shop offers for the article.
    def technique_names(self, product_reference: str, codes: list[str] | None = None) -> list[str]:
        article, index = self.find_article(product_reference), self.get_index()
        if article is None:
            return []
        if codes is None:
            main = next((variant for variant in article.variants if variant.sku == article.main_variant), None)
            known = main is not None and 0 <= main.position_set < len(index.position_sets)
            codes = [position.technique for position in index.position_sets[main.position_set]] if main is not None and known else []
        labels = [index.techniques[code].label for code in codes if code in index.techniques]
        return list(dict.fromkeys(label.split(",")[0].strip() for label in labels))

    # The supplier article numbers of the variants the text names, with their colour, for the quote prompt: «AB1234-05 (Grau)».
    def named_supplier_numbers(self, product_reference: str, text: str) -> str:
        article = self.find_article(product_reference)
        variant_sku = dict(self.articles_by_supplier_number(text)).get(product_reference.strip()) if article is not None else None
        if article is None or variant_sku is None:
            return ""
        if not variant_sku:
            return _SUPPLIER_PREFIX.sub("", article.supplier_id)
        variant = next(variant for variant in article.variants if variant.sku == variant_sku)
        number = _variant_numbers(variant)[0]
        return f"{number} ({variant.colour})" if variant.colour else number

    # The article colour a text names for a shop article (one of its variant colours), "" if it names none.
    def named_colour(self, product_reference: str, text: str) -> str:
        article = self.find_article(product_reference)
        variant = _named_variant(article, text) if article is not None and text.strip() else None
        return variant.colour if variant is not None else ""

    # Master data and variants for the P-Konfig, with the variant the details and colour of the position choose.
    def article_info(self, product_reference: str, variant_text: str) -> ShopArticleInfo | None:
        article = self.find_article(product_reference)
        if article is None:
            return None
        variant = _choose_variant(article, variant_text)
        info = article_info(article, variant, self._supplier_names().get(supplier_number(article), ""))
        return info.model_copy(update={"shop_url": self.product_link(variant.sku)})

    # Supplier names by supplier number, from the print techniques (the article export only has the number).
    def _supplier_names(self) -> dict[str, str]:
        index = self.get_index()
        if self._supplier_name_index is not index:
            counts: dict[str, Counter[str]] = {}
            for code, technique in index.techniques.items():
                if technique.supplier.strip():
                    counts.setdefault(code.split("_")[0], Counter())[technique.supplier.strip()] += 1
            self._supplier_name_cache = {number: _supplier_label(names.most_common(1)[0][0]) for number, names in counts.items()}
            self._supplier_name_index = index
        return self._supplier_name_cache

    # The details with the finishing lines of the chosen finishing, e.g. «Veredelung: Tampondruck, auf Clip, 1-farbig, «Muster AG»-Logo»
    # (see finishing_text_lines); without a finishing the lines go. An unknown technique leaves the details as they are.
    def finishing_details(self, product_reference: str, finishing: str, finishing_sides: int, details: str, logo: str = "") -> str:
        codes = _technique_codes(finishing, finishing_sides)
        if not codes:
            return with_finishing_lines(details, [])
        techniques = self.get_index().techniques
        if any(code not in techniques for code in codes):
            return details
        places = self.finishing_positions(product_reference, finishing, finishing_sides, details) or [""] * len(codes)
        known_parts = {part for technique in techniques.values() for part in finishing_parts(technique.label)}
        labels = [_written_label(techniques[code].label, known_parts) for code in codes]
        lines = finishing_text_lines(labels, places, finishing_lines(details), known_parts, logo)
        return with_finishing_lines(details, lines)

    def finishing_options(self, product_reference: str) -> str:
        article = self.find_article(product_reference)
        return format_finishings(article, self.get_index()) if article is not None else ""

    # tier_quantity: the total of an article ordered in several colours. Each colour then costs what the shop asks for the total, the
    # one-off costs spread over it. setup_quantity: the total of the colours finished alike, over which the setup is spread, as each
    # print colour needs its own (Tim, 21.12.2026).
    def price(
        self,
        product_reference: str,
        quantity: float,
        finishing: str,
        finishing_sides: int,
        details: str = "",
        tier_quantity: float = 0,
        setup_quantity: float = 0,
    ) -> float | None:
        pricing = self._price(product_reference, max(quantity, tier_quantity), finishing, finishing_sides, details)
        if pricing is None:
            return None
        if not 0 < setup_quantity < tier_quantity:
            return pricing.unit_price
        setup = sum(decimal(component.sales_price or 0) for component in pricing.components if is_setup(component))
        exact = (decimal(pricing.total) - setup) / decimal(tier_quantity) + setup / decimal(setup_quantity)
        return float(round_to_step(round_cent(exact), self.get_config()))

    # False when the article or its supplier is known to count each colour by its own quantity.
    def counts_colours_together(self, product_reference: str) -> bool:
        return self._colours_counted(product_reference) is not False

    def _colours_counted(self, product_reference: str) -> bool | None:
        article = self.find_article(product_reference)
        if article is None:
            return None
        rules = self.get_config().colours_counted_together
        return rules.get(article.sku, rules.get(article_supplier(article)))

    # What to check with the supplier when the colours of an article are priced by their total, with the purchase prices that would be
    # higher with each colour's own quantity. Always said (Tim, 23.12.2026), as no system keeps how a supplier counts; empty only where
    # the settings say that this one adds the colours up.
    def tier_hint(
        self, product_reference: str, quantity: float, finishing: str, finishing_sides: int, details: str, tier_quantity: float
    ) -> str:
        if self._colours_counted(product_reference):
            return ""
        own = self._price(product_reference, quantity, finishing, finishing_sides, details)
        total = self._price(product_reference, tier_quantity, finishing, finishing_sides, details)
        texts = []
        for alone, together in zip(own.components if own else [], total.components if total else [], strict=False):
            if not together.flat and round(alone.purchase_price - together.purchase_price, 2) > 0:
                texts.append(f"{together.label.split(' (')[0]} CHF {together.purchase_price:.2f} statt {alone.purchase_price:.2f}")
        if not texts:
            return (
                f"Preis mit der Staffel für {tier_quantity:g} Stk. gerechnet, alle Farben zusammen. "
                "Bitte beim Lieferanten klären, ob er die Farben zusammenzählt."
            )
        return (
            f"EK mit der Staffel für {tier_quantity:g} Stk. gerechnet, alle Farben zusammen: {'; '.join(dict.fromkeys(texts))} bei "
            f"{quantity:g} Stk. allein. Bitte beim Lieferanten klären, ob er die Farben zusammenzählt."
        )

    # What the shop would not sell like this (minimum quantities, unknown finishing), for a warning on the position.
    # The smallest quantity the shop sells of the article (its first price tier), 0 when it has none (Tim, 10.12.2026: a request below
    # it is quoted with this quantity).
    def minimum_quantity(self, product_reference: str, details: str = "") -> float:
        article = self.find_article(product_reference)
        if article is None:
            return 0
        variant = _choose_variant(article, details)
        config = self.get_config()
        live = self._live_prices(config).get(article, variant, config.live_cache_minutes) if config.live_prices else None
        tiers = live.article_tiers if live is not None and live.article_tiers is not None else variant.sales_tiers
        return tiers[0].from_quantity if tiers else 0

    # The smallest quantity the shop sells the article with these finishings: the article's first price tier, raised by a finishing the
    # shop sells only from a larger quantity on; 0 when the article has no price tiers.
    def orderable_minimum(self, product_reference: str, finishing: str, finishing_sides: int, details: str = "") -> float:
        article = self.find_article(product_reference)
        if article is None:
            return 0
        variant = _choose_variant(article, details)
        config = self.get_config()
        live = self._live_prices(config).get(article, variant, config.live_cache_minutes) if config.live_prices else None
        tiers = live.article_tiers if live is not None and live.article_tiers is not None else variant.sales_tiers
        if not tiers:
            return 0
        techniques = self.get_index().techniques
        minimum = tiers[0].from_quantity
        for code in _technique_codes(finishing, finishing_sides):
            technique = techniques.get(code)
            live_technique = live.techniques.get(code) if live is not None else None
            steps = live_technique.tiers if live_technique is not None else technique.sales_tiers if technique is not None else []
            minimum = max(minimum, steps[0].from_quantity if steps else 0)
        return minimum

    # The quantities quoted when the request names none (Tim, 15.12.2026): the shop's minimum quantity, or the first quantity step from
    # which the position reaches minimum_position_total, then the next larger steps of the article. A finishing the shop sells only from
    # a larger quantity on raises the minimum. Where no step reaches the total, the quantity that does is quoted; empty without steps.
    def quote_quantities(self, product_reference: str, finishing: str, finishing_sides: int, details: str = "") -> list[float]:
        article = self.find_article(product_reference)
        if article is None:
            return []
        variant = _choose_variant(article, details)
        config = self.get_config()
        live = self._live_prices(config).get(article, variant, config.live_cache_minutes) if config.live_prices else None
        tiers = live.article_tiers if live is not None and live.article_tiers is not None else variant.sales_tiers
        if not tiers:
            return []
        minimum = self.orderable_minimum(product_reference, finishing, finishing_sides, details)
        quantities = sorted({minimum, *(tier.from_quantity for tier in tiers if tier.from_quantity > minimum)})

        def total(quantity: float) -> float:
            return round((self.price(product_reference, quantity, finishing, finishing_sides, details) or 0) * quantity, 2)

        first = next((index for index, quantity in enumerate(quantities) if total(quantity) >= config.minimum_position_total), None)
        if first is not None:
            return quantities[first : first + 1 + FURTHER_QUANTITIES]
        largest = quantities[-1]
        reached = total(largest)
        while 0 < reached < config.minimum_position_total:
            largest = max(largest + 1, ceil(config.minimum_position_total / (reached / largest)))
            reached = total(largest)
        return [float(largest)]

    # The largest quantity whose total stays within the budget, at least the smallest one that is quoted without a quantity (see
    # quote_quantities), and that total (Tim, 28.12.2026: «as many as possible for CHF 1500»); None when the article has no price. Within a
    # price step the total grows with the quantity, so the steps are searched from the largest down.
    def budget_quantity(
        self, product_reference: str, finishing: str, finishing_sides: int, details: str, budget: float
    ) -> tuple[float, float] | None:
        article = self.find_article(product_reference)
        smallest = next(iter(self.quote_quantities(product_reference, finishing, finishing_sides, details)), 0)
        if article is None or smallest <= 0:
            return None

        def total(quantity: float) -> float:
            return round(round(self.price(product_reference, quantity, finishing, finishing_sides, details) or 0, 2) * quantity, 2)

        first_total = total(smallest)
        if first_total <= 0 or first_total >= budget:
            return (smallest, first_total) if first_total > 0 else None
        steps = {tier.from_quantity for tier in _choose_variant(article, details).sales_tiers}
        for code in _technique_codes(finishing, finishing_sides):
            technique = self.get_index().techniques.get(code)
            steps |= {tier.from_quantity for tier in technique.sales_tiers} if technique is not None else set()
        starts = sorted({smallest, *(ceil(step) for step in steps if step > smallest)}, reverse=True)
        end = starts[0]
        while end < MAX_BUDGET_QUANTITY and total(end) <= budget:
            end *= 2
        for start in starts:
            if total(start) <= budget:
                low, high = int(start), int(end)
                while low < high:
                    middle = (low + high + 1) // 2
                    low, high = (middle, high) if total(middle) <= budget else (low, middle - 1)
                return float(low), total(low)
            end = start - 1
        return smallest, first_total

    # What the sizes of the variant's colour cost at that quantity, without finishing: the price of the quoted variant with its sizes first,
    # then the other prices. Empty for articles without sizes.
    def size_prices(self, product_reference: str, quantity: float, details: str) -> list[tuple[float, list[str]]]:
        article = self.find_article(product_reference)
        if article is None:
            return []
        chosen = _choose_variant(article, details)
        prices: dict[float, list[str]] = {}
        for variant in [chosen, *article.variants]:
            size, tier = variant_size(variant), tier_for(variant.sales_tiers, quantity)
            if size and tier is not None and variant.colour == chosen.colour and size not in prices.setdefault(tier.price, []):
                prices[tier.price].append(size)
        options = article_options(article, self.get_index()).sizes
        order = {size: index for index, size in enumerate(options)}
        return [(price, sorted(sizes, key=lambda size: order.get(size, len(order)))) for price, sizes in prices.items() if sizes]

    # The same finishing with another number of print colours («1-farbig» → «2-farbig») where the article offers it, e.g. for the
    # colours of the customer's logo (Tim, 10.12.2026); a finishing without colours or without that option stays.
    # The print position each finishing of a line gets («Auf Schaft», «Vorderseite»), chosen as the pricing chooses it.
    def finishing_positions(self, product_reference: str, finishing: str, finishing_sides: int, details: str) -> list[str]:
        article = self.find_article(product_reference)
        if article is None or not finishing:
            return []
        variant = _choose_variant(article, details)
        index = self.get_index()
        positions = index.position_sets[variant.position_set] if 0 <= variant.position_set < len(index.position_sets) else []
        codes = _technique_codes(finishing, finishing_sides)
        return finishing_positions(positions, codes, _finishing_texts(details, len(codes)))

    def finishing_with_colours(self, product_reference: str, finishing: str, colours: int) -> str:
        article = self.find_article(product_reference)
        if article is None or not finishing:
            return finishing
        index = self.get_index()
        main = next(variant for variant in article.variants if variant.sku == article.main_variant)
        offered = (
            [position.technique for position in index.position_sets[main.position_set]]
            if 0 <= main.position_set < len(index.position_sets)
            else []
        )
        changed = []
        for code in split_finishing_codes(finishing):
            technique = index.techniques.get(code)
            found = _COLOUR_COUNT.search(technique.label) if technique is not None else None
            if technique is None or found is None or int(found.group(1)) == colours:
                changed.append(code)
                continue
            wanted = technique.label.replace(found.group(0), f"{colours}-farbig")
            other = next((option for option in dict.fromkeys(offered) if (t := index.techniques.get(option)) and t.label == wanted), None)
            changed.append(other or code)
        return FINISHING_SEPARATOR.join(changed)

    # With the colours of an order together the minimum counts for their total, the stock for the quantity of the colour.
    def warnings(
        self, product_reference: str, quantity: float, finishing: str, finishing_sides: int, details: str = "", tier_quantity: float = 0
    ) -> list[str]:
        pricing = self._price(product_reference, quantity, finishing, finishing_sides, details)
        if pricing is None or tier_quantity <= quantity:
            return pricing.warnings if pricing is not None else []
        together = self._price(product_reference, tier_quantity, finishing, finishing_sides, details)
        return [warning for warning in pricing.warnings if together is None or warning in together.warnings]

    # The delivery of the shop articles of a quote, the slowest one decides; None without one. An article that is not in the shop has no
    # date there.
    def quote_delivery(self, quote: Quote) -> OrderDelivery | None:
        times = [
            self.delivery_time(line.product_reference or "", line.quantity, line.finishing, line.finishing_sides, line.variant_text)
            for line in quote.lines
            if line.type == QuoteLineType.PRODUCT and not (line.product_reference or "").startswith(tuple(self.service_line_prefixes))
        ]
        known = [time for time in times if time is not None]
        if not known:
            return None
        slowest = max(known, key=lambda time: (time.earliest, time.latest))
        shown = not quote.missing_products and len(known) == len(times) and all(time.shown for time in known)
        return OrderDelivery(time=slowest, shown=shown)

    # «Onlineshop live: 34'548 Stk. an Lager, Lieferung ca. 05.02.2027 bis 08.02.2027 (Stand 29.12.2026 09:15)».
    def _shop_info(self, product_reference: str, quantity: float, finishing: str, finishing_sides: int, details: str) -> str:
        article = self.find_article(product_reference)
        time = self.delivery_time(product_reference, quantity, finishing, finishing_sides, details)
        if article is None or time is None:
            return ""
        variant = _choose_variant(article, details)
        today = self._live_article(article) if time.read_at is not None else None
        stock = with_live_stock(variant, today.variants.get(variant.sku) if today is not None else None).stock
        parts = []
        if stock is not None:
            parts.append(f"{pieces(stock)} Stk. an Lager" if stock > 0 else "nicht an Lager")
        elif time.read_at is not None:
            parts.append("meistens ab Lager lieferbar")
        if time.read_at is None:
            # The export does not know what the shop adds to every order, so its date would be too early.
            return f"Onlineshop nicht lesbar, Stand PIM-Export: {parts[0]}" if parts else "Onlineshop nicht lesbar"
        # More than there is in stock cannot be ordered in the shop, so it names no date for it.
        if stock is None or 0 < quantity <= stock:
            parts.append(f"Lieferung ca. {time.earliest:%d.%m.%Y} bis {time.latest:%d.%m.%Y}")
        else:
            parts.append(f"für {pieces(quantity)} Stk. kein Liefertermin im Shop")
        return f"Onlineshop live: {', '.join(parts)} (Stand {time.read_at:%d.%m.%Y %H:%M})"

    # The delivery time the shop's configurator shows (Tim, 14.12.2026: the tool picks the Liefertext, the salesperson confirms), read
    # from the shop like the prices (Tim, 29.12.2026), else from the export. The shop's rule (its script of 22.12.2026): the supplier's
    # longest time reached by the quantity plus the transport, the shop's default when that is under 3 days, less for an article the
    # supplier sends itself, plus what the shop adds to every order at the moment, plus the longest print time reached by the quantity of
    # the chosen techniques; all of it in working days without holidays. details name the variant.
    def delivery_time(
        self, product_reference: str, quantity: float, finishing: str, finishing_sides: int, details: str = ""
    ) -> ShopDeliveryTime | None:
        article = self.find_article(product_reference)
        if article is None or not article.variants:
            return None
        variant = _choose_variant(article, details)
        config = self.get_config()
        live = self._live_prices(config).get(article, variant, config.live_cache_minutes) if config.live_prices else None
        today = live.variant if live is not None else None
        techniques = self.get_index().techniques
        print_days, printed_live = 0, True
        for code in _technique_codes(finishing, finishing_sides):
            live_technique = live.techniques.get(code) if live is not None else None
            printed_live &= live_technique is not None
            technique = live_technique or techniques.get(code)
            print_days = max(print_days, _days_for(technique.lead_times, quantity) if technique is not None else 0)
        article_days = _days_for(today.lead_times if today is not None else article.lead_times, quantity)
        transport = today.transport_days if today is not None else int(article.transport_days or 0)
        default = article_days + transport < SHOP_MINIMUM_DELIVERY_DAYS
        if default:
            article_days, transport = SHOP_DEFAULT_DELIVERY_DAYS, 0
        days = article_days + transport
        dropshipping = 0
        if live is not None and live.article is not None and today is not None and today.dropshipping:
            dropshipping = max(1, days + live.article.dropshipping_days) - days
        extra = today.extra_days if today is not None else 0
        days += dropshipping + extra + print_days
        earliest, latest = delivery_window(days, date.today(), live.article.holidays if live is not None and live.article else ())
        return ShopDeliveryTime(
            days=days,
            article_days=article_days,
            transport_days=transport,
            dropshipping_days=dropshipping,
            extra_days=extra,
            print_days=print_days,
            default=default,
            earliest=earliest,
            latest=latest,
            read_at=live.fetched_at if live is not None and today is not None else None,
            shown=today is not None and printed_live and 0 < quantity <= (today.stock if today.stock is not None else quantity),
        )

    def calculate(
        self,
        product_reference: str,
        quantity: float,
        finishing: str,
        finishing_sides: int,
        details: str = "",
        tier_quantity: float = 0,
        setup_quantity: float = 0,
    ) -> ShopLineCalculation | None:
        pricing = self._price(product_reference, max(quantity, tier_quantity), finishing, finishing_sides, details)
        if pricing is None:
            return None
        components = pricing.components
        if tier_quantity > quantity > 0:
            # The position carries its share of the one-off costs of the whole order, of the setup that of the colours finished alike.
            components = [
                _with_share(component, quantity, setup_quantity or tier_quantity if is_setup(component) else tier_quantity)
                if component.flat
                else component
                for component in components
            ]
        note = "; ".join(pricing.notes)
        if not pricing.cost_complete:
            note += "; Einkaufspreis in Fremdwährung ohne Kurs (exchange_rates in der Shop-Konfiguration), DB nicht berechenbar"
        return ShopLineCalculation(
            components=calculate_components(components, quantity),
            note=note,
            cost_complete=pricing.cost_complete,
            price_hints=pricing.price_hints,
            shop_info=self._shop_info(product_reference, quantity, finishing, finishing_sides, details),
        )

    def _price(self, product_reference: str, quantity: float, finishing: str, finishing_sides: int, details: str) -> ShopPricing | None:
        article = self.find_article(product_reference)
        if article is None:
            return None
        variant = _choose_variant(article, details)
        config = self.get_config()
        live = self._live_prices(config).get(article, variant, config.live_cache_minutes) if config.live_prices else None
        codes = _technique_codes(finishing, finishing_sides)
        return price_configuration(
            self.get_index(),
            config,
            article,
            variant,
            quantity,
            codes,
            live=live,
            position_texts=_finishing_texts(details, len(codes)),
            previous=self._previous_prices(),
        )

    def _live_prices(self, config: ShopConfig) -> LiveShopPrices:
        if self._live is None or self._live.base_url != config.shop_url.rstrip("/"):
            self._live = LiveShopPrices(config.shop_url, product_id_file=self.data_file.parent / "shop_product_ids.json")
        return self._live

    def _newest(self, pattern: str, required: bool = True) -> Path | None:
        if self.source_folder is None or not self.source_folder.is_dir():
            raise ConfigurationFileError(f"Online shop export folder not found: {self.source_folder} (set ONLINESHOP_EXPORT_FOLDER)")
        files = sorted(self.source_folder.glob(pattern), key=lambda path: path.stat().st_mtime)
        if not files:
            if not required:
                return None
            raise ConfigurationFileError(f"No file {pattern} in {self.source_folder}")
        return files[-1]

    def _save(self, index: ShopIndex) -> None:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.data_file.with_suffix(".tmp")
        temporary.write_text(index.model_dump_json(), encoding="utf-8")
        temporary.replace(self.data_file)


# A one-off row with the share of this quantity in the order's quantity, rounded up in the last digit, so the sum of the rows never
# falls below a price of exactly half a cent.
def _with_share(component: CalculationComponent, quantity: float, order_quantity: float) -> CalculationComponent:
    if order_quantity <= quantity:
        return component
    part = ceil(quantity / order_quantity * 1e6) / 1e6
    note = f"Anteil {quantity:g} von {order_quantity:g} Stk.; {component.note}".strip("; ")
    return component.model_copy(update={"quantity": component.quantity * part, "note": note})


# The article numbers the model read, without a variant the mails name only in a shop link (see LINK_VARIANT).
# The colours of a variant for the article text: a multi-coloured one with the main colour first, «Tannengrün/Gold» (guide: «Mehrfarbig:
# Hauptfarbe zuerst, z.B. Schwarz/Grün»).
def variant_colour_text(variant: ShopVariant) -> str:
    return "/".join(variant.colours) if len(variant.colours) > 1 else variant.colour


# The refill colours of a pen as an attribute line (guide: «Minenfarbe:» before «Verpackung:»), from the order numbers of its variants
# («Mine: BLAU 1.0 mm»). A picture never shows the refill, so all colours the variants offer stand there, «Minenfarbe: Blau oder
# Schwarz», unless the request names one of them (Tim, 14.12.2026). Empty for articles without refill colours.
def refill_attributes(variants: list[ShopVariant], request: str) -> list[str]:
    colours = list(dict.fromkeys(colour for variant in variants if (colour := _refill_colour(variant))))
    if not colours:
        return []
    named = [
        colour
        for colour in colours
        if re.search(_REFILL_NAMED.format(stem=_REFILL_STEMS.get(colour, colour.casefold())), request, re.IGNORECASE)
    ]
    shown = named if len(named) == 1 else colours
    return [f"Minenfarbe: {', '.join(shown[:-1])} oder {shown[-1]}" if len(shown) > 1 else f"Minenfarbe: {shown[0]}"]


def _refill_colour(variant: ShopVariant) -> str:
    refill = _REFILL_COLOUR.search(variant.order_number)
    if refill is None:
        return ""
    word = refill.group(1).casefold()
    return _REFILL_COLOURS.get(word, word.capitalize())


# The numbers of shop variants in the names of pictures a customer sends, e.g. a visualisation from the shop's configurator
# «100_39166_100_39409_imageFront.jpg»: the customer shows the variant he wants (Tim, 14.12.2026).
def picture_variant_numbers(file_names: list[str]) -> str:
    pictures = [name for name in file_names if name.casefold().endswith(PICTURE_SUFFIXES)]
    return " ".join(number for name in pictures for number in _SHOP_NUMBER.findall(name))


def without_link_variants(numbers: str, texts: list[str]) -> str:
    linked = {match.group(1) for text in texts for match in LINK_VARIANT.finditer(text)}
    rest = " ".join(LINK_VARIANT.sub(" ", text) for text in texts).casefold()
    for number in linked:
        if number.casefold() not in rest:
            numbers = re.sub(re.escape(number), "", numbers, flags=re.IGNORECASE)
    return numbers


# A few techniques have no label in the export and carry their code instead; the customer reads the technique it names, else «Druck».
def _written_label(label: str, known_parts: set[str]) -> str:
    if "_" not in label:
        return label
    words = label.casefold().split("_")
    return next((part for part in sorted(known_parts) if part.casefold() in words and not part.isdigit()), UNNAMED_TECHNIQUE)


# The text of each finishing in the details («Veredelung: Siebdruck, Brust links ... / Veredelung: Siebdruck, auf Rücken ...»); when the
# details do not have one part per finishing, each finishing gets the whole details.
def _finishing_texts(details: str, count: int) -> list[str]:
    parts = [part for part in _FINISHING_PART.split(details)[1:] if part.strip()]
    return parts if len(parts) == count else [details] * count


# The longest of the working days whose quantity the order reaches (the shop takes the maximum, not the last tier).
# When the stock of the variant was read in the shop; None when it is the export's.
def _read_at(live: LiveArticle | None, variant: ShopVariant) -> datetime | None:
    return live.fetched_at if live is not None and variant.sku in live.variants else None


def _days_for(lead_times: list[LeadTime], quantity: float) -> int:
    return max((int(lead_time.days) for lead_time in lead_times if quantity >= lead_time.from_quantity), default=0)


# One code per finishing of «a+b».
def split_finishing_codes(finishing: str) -> list[str]:
    return [code.strip() for code in _CODE_BREAK.split(finishing) if code.strip()]


# "1238_tampondruck_r2_1" with 2 sides is the same technique on two positions; "a+b" are two positions with different techniques.
def _technique_codes(finishing: str, finishing_sides: int) -> list[str]:
    codes = split_finishing_codes(finishing)
    if len(codes) == 1 and finishing_sides > 1:
        return codes * finishing_sides
    return codes


# The variant whose colour the line names (e.g. "Farben: Rot" in the details), else the variant with the most common prices. Colours
# of several words ("Navy blau", "Dusty Rose") must appear as a whole; the longest named colour wins ("Dunkelblau" over "Blau").
def _choose_variant(article: ShopArticle, text: str) -> ShopVariant:
    main = next(variant for variant in article.variants if variant.sku == article.main_variant)
    chosen = _named_variant(article, text) or main
    # A textile: the first size named after «Grösse:» picks the variant of that size in the chosen colour (Tim, 30.11.2026).
    same_colour = [variant for variant in article.variants if variant.colour == chosen.colour]
    for wanted in _sizes_in_text(text):
        sized = [variant for variant in same_colour if variant_size(variant).casefold() == wanted]
        if sized:
            return sized[0]
    return chosen


# The variant whose colour the text names, None if it names none. Print colours do not count; a colour named as the article's colour
# («Artikelfarbe Weiss») goes before colour words elsewhere in the text.
def _named_variant(article: ShopArticle, text: str) -> ShopVariant | None:
    text = _PRINT_COLOUR.sub(" ", text)
    explicit = " ".join(part for match in _ARTICLE_COLOUR.findall(text) for part in match)
    main = next((variant for variant in article.variants if variant.sku == article.main_variant), None)
    for candidate in (explicit, text):
        words = f" {' '.join(_WORD.findall(candidate.casefold()))} "
        named = [
            variant for variant in article.variants if _colour_phrase(variant.colour) and f" {_colour_phrase(variant.colour)} " in words
        ]
        if named:
            longest = max(len(_colour_phrase(variant.colour)) for variant in named)
            named = [variant for variant in named if len(_colour_phrase(variant.colour)) == longest]
            return main if main in named else named[0]
    return None


# The sizes named in a position text: «Grösse: M» or «Grösse: 20× M, 30× L» (see DraftPosition.variant_text), in order. The last
# «Grösse:» counts: the size of the position comes at the end, an article text may name its dimensions before («Grösse: 8,4 cm»).
def _sizes_in_text(text: str) -> list[str]:
    found = _SIZE_LINE.findall(text)
    if not found:
        return []
    return [part.casefold() for part in _SIZE_PART.findall(found[-1])]


# "toppoint" -> "Toppoint"; names written properly ("SIGG Switzerland Bottles AG") stay as they are.
def _supplier_label(name: str) -> str:
    return name[:1].upper() + name[1:] if name.islower() else name


def _colour_phrase(colour: str) -> str:
    return " ".join(_WORD.findall(colour.casefold()))


def _number_key(token: str) -> str:
    key = _ARTICLE_NUMBER.sub("", token.casefold())
    return key if len(key) >= MIN_NUMBER_KEY_LENGTH and any(character.isdigit() for character in key) else ""


def _order_number_head(order_number: str) -> str:
    return _ORDER_NUMBER_END.split(order_number.strip(), maxsplit=1)[0]


# A variant's supplier article numbers: its own supplier number («AB1234-05») and the start of its order number, without the supplier.
def _variant_numbers(variant: ShopVariant) -> list[str]:
    numbers = [_SUPPLIER_PREFIX.sub("", variant.supplier_id), _order_number_head(variant.order_number)]
    return [number for number in numbers if number] or [""]


# The article numbers of the shop: the supplier numbers of each variant and of the article, without the supplier, and bb's own numbers.
def _supplier_numbers(index: ShopIndex) -> dict[str, list[tuple[str, str]]]:
    numbers: dict[str, list[tuple[str, str]]] = {}
    for article in index.articles.values():
        keys = [(_number_key(_SUPPLIER_PREFIX.sub("", article.supplier_id)), "")]
        # bb's own numbers of the article and its variants, as a shop link or a customer names them (Tim, 10.12.2026, R01).
        keys += [(_number_key(article.sku), ""), *((_number_key(variant.sku), variant.sku) for variant in article.variants)]
        keys += [(_number_key(number), variant.sku) for variant in article.variants for number in _variant_numbers(variant)]
        for key, variant in keys:
            if key and (article.sku, variant) not in numbers.setdefault(key, []):
                numbers[key].append((article.sku, variant))
    return numbers


# Supplier and article number compared without separators and trailing zeros: shop "1238_1_3703_00" and list "1238", "1.3703".
def _supplier_article_key(supplier_id: str) -> str:
    supplier, _, number = supplier_id.partition("_")
    digits = _ARTICLE_NUMBER.sub("", number.casefold()).rstrip("0")
    return f"{supplier}|{digits}" if supplier and digits else ""


# The shop's form of a name in its links: lower case, umlauts as ae/oe/ue, every other run of signs one hyphen.
def shop_slug(name: str) -> str:
    text = name.casefold()
    for umlaut, spelled in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        text = text.replace(umlaut, spelled)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")
