import math
import re
from collections import Counter

from pydantic import BaseModel

from auto_quote.models.product import Product
from auto_quote.onlineshop.models import ShopArticle, ShopIndex, ShopVariant
from auto_quote.onlineshop.pricing import tier_for
from auto_quote.utils.product_selection import text_words, with_close_matches


# Search in the online shop for the salesperson (search field of a position) and for alternatives when no shop article fits a request.
# By words, without the model and without asking the shop: names weigh more than descriptions, rare words more than common ones. The
# price shown is the shop's article price for the quantity from the last export, without finishing.

NAME_WEIGHT = 3
# Categories whose code ends in seven zeros are themes (Sommer, Weihnachten, Swiss made); codes starting with 000 are brands. The others
# say what the article is (Kugelschreiber, Küchenzubehör).
THEME_SUFFIX = "0000000"
BRAND_PREFIX = "000"
TYPE_SUFFIX = "00000"
# An alternative costs at most this factor more or less than the article it replaces.
PRICE_CLASS_FACTOR = 2.0
# How much the price difference counts against the words in common when ranking similar articles.
PRICE_DISTANCE_WEIGHT = 0.3
# Articles the customer cannot order in the requested quantity (below the minimum) count less.
BELOW_MINIMUM_FACTOR = 0.5
# So many letters at the end of two compounds are the same thing («Regenschirm», «Stockschirm»).
MIN_KIND_LENGTH = 6


class ShopSearchResult(BaseModel):
    product_reference: str
    name: str
    # The article types of the shop, e.g. "kugelschreiber", "prodir".
    categories: list[str]
    colours: list[str]
    min_quantity: float | None
    # Shop price of the article for the quantity (without finishing), from the last export; None without price.
    price: float | None
    # Why it was found, shown to the salesperson.
    reason: str


class ShopFinishing(BaseModel):
    # Code of the print technique, stored as the position's finishing.
    code: str
    label: str
    places: list[str]


# What the position card offers to choose for a shop article.
class ShopArticleOptions(BaseModel):
    product_reference: str
    name: str
    colours: list[str]
    # Sizes of a textile (from the variants' order numbers, «Basic-T - Weiss 000 / M»); empty for articles without sizes.
    sizes: list[str] = []
    min_quantity: float | None
    finishings: list[ShopFinishing]


class ShopVariantInfo(BaseModel):
    sku: str
    colour: str
    # The supplier's article number of the variant, e.g. "1238_1_3703_00".
    supplier_article: str
    # The supplier's order number, e.g. "1.3703 / style icon", and the customs tariff number.
    order_number: str
    customs_tariff: str
    # «VK fix» in the shop and the sales discount group of enventa.
    fixed_sales_price: bool = False
    discount_group: str = ""


# Master data of a shop article for the P-Konfig: supplier, article groups, origin, and the variants (order number and colour).
class ShopArticleInfo(BaseModel):
    product_reference: str
    name: str
    supplier: str
    supplier_name: str
    categories: list[str]
    family: str
    origin: str
    # Of the selected variant (the export has it per variant).
    customs_tariff: str
    # Purchasing notes (memo_pkonf) and article note (memo_artikelnotiz) of the export.
    supplier_note: str
    article_note: str
    min_quantity: float | None
    variants: list[ShopVariantInfo]
    # The variant the price is calculated for (the colour of the position, else the main variant).
    selected_variant: str
    # The article's page in the shop, to compare the price and the handling there.
    shop_url: str = ""


class ShopSearch:
    """Words of every shop article, built once per shop index (see OnlineshopController.search)."""

    def __init__(self, index: ShopIndex, products: dict[str, Product]):
        self.index = index
        self.words: dict[str, tuple[set[str], set[str]]] = {
            reference: _article_words(article, products.get(reference)) for reference, article in index.articles.items()
        }
        # A colour in a name («Tasse mit schwarzer Aussenseite») says less than the article type anywhere in the text: with the weight of a
        # name, «Regenschirme schwarz» would find cups.
        self.colour_words = text_words(" ".join({variant.colour for article in index.articles.values() for variant in article.variants}))
        self.name_words = Counter(word for names, _ in self.words.values() for word in names - self.colour_words)
        self.vocabulary: set[str] = set().union(*(all_words for _, all_words in self.words.values())) if self.words else set()

    def search(self, query: str, quantity: float, limit: int, exclude: set[str] | None = None) -> list[ShopSearchResult]:
        query = query.strip()
        if not query:
            return []
        exact = self.index.articles.get(query)
        if exact is not None:
            return [_result(exact, quantity, "Artikelnummer")]
        query_words = with_close_matches(text_words(query), self.vocabulary)
        if not query_words:
            return []
        query_words |= self._same_kind(query_words)
        frequency = Counter(word for _, all_words in self.words.values() for word in all_words & query_words)
        weight = {word: math.log((len(self.words) + 1) / (count + 1)) + 1 for word, count in frequency.items()}
        scored = []
        for reference, (names, all_words) in self.words.items():
            if exclude and reference in exclude:
                continue
            matched = all_words & query_words
            if not matched:
                continue
            in_name = (names & matched) - self.colour_words
            score = NAME_WEIGHT * sum(weight[word] for word in in_name) + sum(weight[word] for word in matched - in_name)
            if not _orderable(self.index.articles[reference], quantity):
                score *= BELOW_MINIMUM_FACTOR
            scored.append((score, reference, sorted(matched)))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [
            _result(self.index.articles[reference], quantity, "passt zu: " + ", ".join(words[:4])) for _, reference, words in scored[:limit]
        ]

    # What the shop calls by another compound: «Regenschirme» are its «Stockschirme» and «Taschenschirme», «Caps» its «Baseballcaps».
    # Only for words no name has; the end of a German compound says what the thing is. A short word ends unrelated ones too («Airscape»),
    # so it stands for the most frequent only.
    def _same_kind(self, query_words: set[str]) -> set[str]:
        found = set()
        for word in query_words - self.name_words.keys() - self.colour_words:
            if not word.isalpha():
                continue
            kind = word.removesuffix("s") if len(word) <= MIN_KIND_LENGTH else word[-MIN_KIND_LENGTH:]
            names = [name for name in self.name_words if name.endswith(kind)]
            found |= set(names) if len(kind) == MIN_KIND_LENGTH else set(sorted(names, key=lambda name: (-self.name_words[name], name))[:1])
        return found

    # Articles of the same type (deepest shop category) in the same price class; the most words in common with the article (names
    # weigh more) and the closest price first (Tim, 14.12.2026: the two most similar articles, not only the closest price).
    def similar(self, reference: str, quantity: float, limit: int) -> list[ShopSearchResult]:
        article = self.index.articles.get(reference)
        if article is None:
            return []
        categories = type_categories(article)
        if not categories:
            return []
        # The article type one level below the main group (300100000 kugelschreiber, not 300100200 prodir), so other brands come too.
        types = [category for category in categories if category.split("_")[0].endswith(TYPE_SUFFIX)]
        target = max(types or categories)
        price = _price(article, quantity)
        names, all_words = self.words.get(reference, (set(), set()))
        candidates = []
        for other_reference, other in self.index.articles.items():
            if other_reference == reference or target not in other.categories:
                continue
            other_price = _price(other, quantity)
            if price and other_price and not (price / PRICE_CLASS_FACTOR <= other_price <= price * PRICE_CLASS_FACTOR):
                continue
            other_names, other_words = self.words.get(other_reference, (set(), set()))
            common = NAME_WEIGHT * len(names & other_names) + len(all_words & other_words)
            total = NAME_WEIGHT * len(names | other_names) + len(all_words | other_words)
            price_distance = abs(math.log(other_price / price)) if price and other_price else 1.0
            distance = (1 - common / total if total else 1.0) + PRICE_DISTANCE_WEIGHT * price_distance
            if not _orderable(other, quantity):
                distance += 1.0
            candidates.append((distance, other_reference))
        candidates.sort()
        label = _label(target)
        return [
            _result(self.index.articles[other], quantity, f"gleiche Kategorie ({label}), ähnliche Beschreibung und Preis")
            for _, other in candidates[:limit]
        ]


def article_options(article: ShopArticle, index: ShopIndex) -> ShopArticleOptions:
    from auto_quote.onlineshop.catalogue import finishing_choices

    return ShopArticleOptions(
        product_reference=article.sku,
        name=article.name,
        colours=sorted({variant.colour for variant in article.variants if variant.colour}),
        sizes=article_sizes(article),
        min_quantity=_min_quantity(article),
        finishings=[ShopFinishing(code=code, label=label, places=places) for code, label, places in finishing_choices(article, index)],
    )


def article_info(article: ShopArticle, selected: ShopVariant, supplier_name: str) -> ShopArticleInfo:
    return ShopArticleInfo(
        product_reference=article.sku,
        name=article.title or article.name,
        supplier=supplier_number(article),
        supplier_name=supplier_name,
        categories=[_label(category) for category in type_categories(article)],
        family=article.family,
        origin=article.origin,
        customs_tariff=selected.customs_tariff
        or next((variant.customs_tariff for variant in article.variants if variant.customs_tariff), ""),
        supplier_note=article.supplier_note,
        article_note=article.article_note,
        min_quantity=_min_quantity(article),
        variants=[
            ShopVariantInfo(
                sku=variant.sku,
                colour=variant.colour,
                supplier_article=variant.supplier_id,
                order_number=variant.order_number,
                customs_tariff=variant.customs_tariff,
                fixed_sales_price=variant.fixed_sales_price,
                discount_group=variant.discount_group,
            )
            for variant in article.variants
        ],
        selected_variant=selected.sku,
    )


def supplier_number(article: ShopArticle) -> str:
    return article.supplier_id.split("_")[0] if "_" in article.supplier_id else article.supplier_id


def type_categories(article: ShopArticle) -> list[str]:
    return [
        category
        for category in article.categories
        if not category.startswith(BRAND_PREFIX) and not category.split("_")[0].endswith(THEME_SUFFIX)
    ]


def _label(category: str) -> str:
    return category.split("_", 1)[-1].replace("_", " ")


def _article_words(article: ShopArticle, product: Product | None) -> tuple[set[str], set[str]]:
    names = text_words(f"{article.name} {article.title}")
    categories = " ".join(_label(category) for category in type_categories(article))
    description = product.description if product is not None else ""
    return names, names | text_words(f"{categories} {description} {article.sku}")


def _main_variant(article: ShopArticle) -> ShopVariant | None:
    main = next((variant for variant in article.variants if variant.sku == article.main_variant), None)
    return main or (article.variants[0] if article.variants else None)


def _price(article: ShopArticle, quantity: float) -> float | None:
    variant = _main_variant(article)
    tier = tier_for(variant.sales_tiers, quantity) if variant is not None else None
    return tier.price if tier is not None else None


def _min_quantity(article: ShopArticle) -> float | None:
    variant = _main_variant(article)
    return variant.sales_tiers[0].from_quantity if variant is not None and variant.sales_tiers else None


def _orderable(article: ShopArticle, quantity: float) -> bool:
    minimum = _min_quantity(article)
    return minimum is None or quantity <= 0 or quantity >= minimum


def _result(article: ShopArticle, quantity: float, reason: str) -> ShopSearchResult:
    return ShopSearchResult(
        product_reference=article.sku,
        name=article.name,
        categories=[_label(category) for category in type_categories(article)],
        colours=sorted({variant.colour for variant in article.variants if variant.colour}),
        min_quantity=_min_quantity(article),
        price=_price(article, quantity),
        reason=reason,
    )


SIZE_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "XXL", "2XL", "3XL", "XXXL", "4XL", "5XL", "6XL"]
# What the export writes as a size: XS to 6XL, 36, K42 / L42 (short and long fit of work trousers), 32/34, 36-38, 120, one size.
_SIZE = re.compile(r"^(?:\d?X{0,4}[SML]|X{1,4}L|[KLU]?\d{2,3}|\d{1,3}[/-]\d{1,3}|one ?size|uni)$", re.IGNORECASE)


# The size of a textile variant from the end of its order number: «M» in «Basic-T - Weiss 000 / M» or in «... / Anthrazitgrau/ M».
# The export also puts colours and shapes there («6006-03: weiss / eckig»); those are not sizes.
def variant_size(variant: ShopVariant) -> str:
    _, separator, suffix = variant.order_number.rpartition(" / ")
    if not separator:
        return ""
    for candidate in (suffix.strip(), suffix.rpartition("/")[2].strip()):
        if _SIZE.match(candidate):
            return candidate
    return ""


# The sizes of a textile in the usual order (XS, S, M, ...); empty when the article has fewer than two sizes or when its variants
# differ in something else than size and colour.
def article_sizes(article: ShopArticle) -> list[str]:
    sizes = list(dict.fromkeys(size for variant in article.variants if (size := variant_size(variant))))
    if len(sizes) < 2 or any(" / " in variant.order_number and not variant_size(variant) for variant in article.variants):
        return []
    return sorted(
        sizes, key=lambda size: (SIZE_ORDER.index(size.upper()) if size.upper() in SIZE_ORDER else len(SIZE_ORDER), sizes.index(size))
    )
