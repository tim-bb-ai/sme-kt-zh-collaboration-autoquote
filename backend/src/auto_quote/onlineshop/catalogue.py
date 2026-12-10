from auto_quote.models.product import ProductInput
from auto_quote.onlineshop.models import ShopArticle, ShopIndex
from auto_quote.onlineshop.reader import ArticleText, country_name
from auto_quote.utils.offer_text import origin_detail


# Catalogue products made from the shop export carry this spec value, so a new import can tell them from products entered by hand
# (never changed) and from products of supplier price lists.
SOURCE_SPEC_KEY = "Quelle"
SOURCE_PREFIX = "Onlineshop"
# The shop description of knives and multitools, for the line «Werkzeuge:» of the quote text.
DESCRIPTION_SPEC_KEY = "Beschreibung"
UNIT = "Stk"
MAX_TIERS_IN_SPEC = 8
MAX_COLOURS = 30


def is_shop_product(spec: dict[str, str]) -> bool:
    return spec.get(SOURCE_SPEC_KEY, "").startswith(SOURCE_PREFIX)


def build_shop_product(article: ShopArticle, text: ArticleText, source_file: str) -> ProductInput:
    main = next(variant for variant in article.variants if variant.sku == article.main_variant)
    return ProductInput(
        product_reference=article.sku,
        description=describe(article, text),
        unit=UNIT,
        unit_price=main.sales_tiers[0].price if main.sales_tiers else None,
        spec=_spec(article, text, source_file),
    )


# Article text in the structure of bb's guide (title without shop name, then one attribute per line, the product-related attributes
# before the packaging), as the RPA builds it from the PIM. The colours are all listed here (up to MAX_COLOURS) so the model can pick
# one; the quote's text writes them as the guide says (see utils.offer_text).
def describe(article: ShopArticle, text: ArticleText) -> str:
    lines = []
    if text.colours:
        colours = text.colours[:MAX_COLOURS]
        more = len(text.colours) - len(colours)
        lines.append(f"Farben: {', '.join(colours)}" + (f" und {more} weitere" if more else ""))
    if text.materials:
        lines.append(f"Material: {', '.join(text.materials[:3])}")
    if text.size:
        lines.append(f"Grösse: {text.size}")
    if origin := origin_detail(country_name(text.origin)) if text.origin else "":
        lines.append(f"Details: {origin}")
    lines.extend(f"{label}: {value}" for label, value in text.attributes)
    if text.packaging:
        lines.append(f"Verpackung: {text.packaging}")
    title = text.title or text.name or article.sku
    return "\n".join([title, *lines])


def _spec(article: ShopArticle, text: ArticleText, source_file: str) -> dict[str, str]:
    main = next(variant for variant in article.variants if variant.sku == article.main_variant)
    tiers = main.sales_tiers[:MAX_TIERS_IN_SPEC]
    spec = {
        "Shopname": text.name,
        "Staffelpreise Artikel": "; ".join(f"ab {tier.from_quantity:g}: {tier.price:.2f}" for tier in tiers),
        "Mindestmenge": f"{main.sales_tiers[0].from_quantity:g} Stk." if main.sales_tiers else "",
    }
    other_prices = [variant.colour or variant.sku for variant in article.variants if _tiers(variant) != _tiers(main)]
    if other_prices:
        spec["Farben mit anderem Preis"] = ", ".join(dict.fromkeys(other_prices))
    if text.tool_description:
        spec[DESCRIPTION_SPEC_KEY] = text.tool_description
    spec[SOURCE_SPEC_KEY] = f"{SOURCE_PREFIX} {source_file}"
    return {key: value for key, value in spec.items() if value}


# The finishing options of a shop article for the prompt: technique code, label and the positions that offer it.
# The finishings of the article's main variant: code (as QuoteLine.finishing), label and print places.
def finishing_choices(article: ShopArticle, index: ShopIndex) -> list[tuple[str, str, list[str]]]:
    main = next((variant for variant in article.variants if variant.sku == article.main_variant), None)
    if main is None:
        return []
    positions = index.position_sets[main.position_set] if 0 <= main.position_set < len(index.position_sets) else []
    by_code: dict[str, list[str]] = {}
    for position in positions:
        by_code.setdefault(position.technique, []).append(position.position.replace("_", " "))
    return [
        (code, index.techniques[code].label, list(dict.fromkeys(places))) for code, places in by_code.items() if code in index.techniques
    ]


def format_finishings(article: ShopArticle, index: ShopIndex) -> str:
    main = next(variant for variant in article.variants if variant.sku == article.main_variant)
    positions = index.position_sets[main.position_set] if 0 <= main.position_set < len(index.position_sets) else []
    by_code: dict[str, list[str]] = {}
    for position in positions:
        by_code.setdefault(position.technique, []).append(position.position.replace("_", " "))
    options = []
    for code, places in by_code.items():
        technique = index.techniques.get(code)
        if technique is None:
            continue
        options.append(f"{code}: {technique.label} [{', '.join(dict.fromkeys(places))}]")
    return "; ".join(options)


def _tiers(variant) -> tuple:
    return tuple((tier.from_quantity, tier.price) for tier in variant.sales_tiers)
