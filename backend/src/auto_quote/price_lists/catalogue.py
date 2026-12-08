import re
from collections import defaultdict

from auto_quote.models.product import ProductInput
from auto_quote.price_lists.calculation import build_article_components, calculate_components, sales_price
from auto_quote.price_lists.models import CatalogueEntry, SupplierArticle, SupplierConfig
from auto_quote.utils.product_reference import normalize_product_reference


# Catalogue products made from price lists carry this spec key, so a new import can tell them from products entered by hand,
# which it never changes.
SOURCE_SPEC_KEY = "Quelle"
SOURCE_PREFIX = "Preisliste"
UNIT = "Stk"

_SIZE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(mm|cm)$", re.IGNORECASE)
_BLISTER = "blister"
_SWISS_ORIGIN = "CH"


class CatalogueProduct(ProductInput):
    entry: CatalogueEntry


def is_price_list_product(spec: dict[str, str]) -> bool:
    return spec.get(SOURCE_SPEC_KEY, "").startswith(SOURCE_PREFIX)


# Articles that differ only in colour (e.g. "Spartan, 91 mm, rot" and "Spartan, 91 mm, schwarz", same price) become one catalogue
# product listing the colours, as bb's article texts do; packaging variants (blister) and other prices stay separate products.
def build_catalogue_products(articles: list[SupplierArticle], supplier: SupplierConfig) -> list[CatalogueProduct]:
    groups: dict[tuple, list[tuple[SupplierArticle, str]]] = defaultdict(list)
    for article in articles:
        model, size, colour, is_blister = _split_name(article.name)
        groups[(article.source_file, model, size, article.list_price, is_blister)].append((article, colour))

    products = []
    for (source_file, model, size, _, is_blister), members in groups.items():
        members.sort(key=lambda member: (len(member[0].article_number), member[0].article_number))
        main_article = members[0][0]
        colours = {(colour or article.article_number): article.article_number for article, colour in members}
        bb_number = next(
            (supplier.bb_article_numbers[a.article_number] for a, _ in members if a.article_number in supplier.bb_article_numbers), None
        )
        # Not the «_N» number of new supplier articles (SupplierArticleData.reference): the catalogue needs one number per product, and
        # many products of a list share the first four digits of their article numbers (08.12.2026).
        reference = bb_number or f"{supplier.supplier_number}_{main_article.article_number}"
        entry = CatalogueEntry(
            product_reference=reference,
            supplier_number=supplier.supplier_number,
            main_article_number=main_article.article_number,
            article_numbers=colours,
        )
        products.append(
            CatalogueProduct(
                product_reference=reference,
                description=_describe(
                    supplier, source_file, model, size, [colour for _, colour in members if colour], is_blister, main_article
                ),
                unit=UNIT,
                unit_price=_article_price(entry, main_article, supplier),
                spec=_spec(supplier, source_file, model, colours),
                entry=entry,
            )
        )
    return products


def catalogue_key(product_reference: str) -> str:
    return normalize_product_reference(product_reference)


def _split_name(name: str) -> tuple[str, str, str, bool]:
    parts = [part.strip() for part in name.split(",") if part.strip()]
    if not parts:
        return name, "", "", False
    model, rest = parts[0], parts[1:]
    size = next((part for part in rest if _SIZE.match(part)), "")
    is_blister = any(part.casefold() == _BLISTER for part in rest)
    colour = ", ".join(part for part in rest if part != size and part.casefold() != _BLISTER)
    return model, size, colour, is_blister


# Article text in the structure of bb's guide: title (brand and product type, without the model), an empty line, then "Key: value" lines.
def _describe(
    supplier: SupplierConfig, source_file: str, model: str, size: str, colours: list[str], is_blister: bool, article: SupplierArticle
) -> str:
    product_type = next((value for key, value in supplier.product_types.items() if key.casefold() in source_file.casefold()), "")
    title = f"{supplier.brand} {product_type or model}"
    lines = []
    if colours:
        lines.append(f"Farben: {', '.join(_capitalise(colour) for colour in dict.fromkeys(colours))}")
    if size_text := _format_size(size):
        lines.append(f"Grösse: {size_text}")
    if article.origin == _SWISS_ORIGIN:
        lines.append("Details: Hergestellt in der Schweiz")
    if is_blister:
        lines.append("Verpackung: Blister")
    return "\n".join([title, "", *lines]) if lines else title


def _spec(supplier: SupplierConfig, source_file: str, model: str, colours: dict[str, str]) -> dict[str, str]:
    return {
        "Modell": model,
        "Lieferant": f"{supplier.supplier_number} {supplier.supplier_name}",
        "Lieferanten-Artikelnummern": "; ".join(f"{_capitalise(colour)} {number}" for colour, number in colours.items()),
        "Veredelungen": ", ".join(finishing.label for finishing in supplier.finishings) or "keine hinterlegt",
        SOURCE_SPEC_KEY: f"{SOURCE_PREFIX} {source_file}",
    }


# The catalogue shows the sales price of the article alone for one piece; the quote recalculates it for the quantity and finishing.
def _article_price(entry: CatalogueEntry, article: SupplierArticle, supplier: SupplierConfig) -> float | None:
    components = build_article_components(entry, article, supplier, quantity=1, finishing=None, finishing_sides=0)
    if components is None:
        return None
    return sales_price(calculate_components(components, quantity=1))


# "91 mm" becomes "9,1 cm (Länge)": the guide writes sizes in cm with a decimal comma.
def _format_size(size: str) -> str:
    match = _SIZE.match(size)
    if match is None:
        return ""
    value = float(match.group(1).replace(",", "."))
    centimetres = value / 10 if match.group(2).lower() == "mm" else value
    return f"{centimetres:g} cm (Länge)".replace(".", ",")


def _capitalise(text: str) -> str:
    return text[:1].upper() + text[1:]
