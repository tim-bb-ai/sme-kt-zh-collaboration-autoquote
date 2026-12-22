from decimal import ROUND_HALF_UP, Decimal

from auto_quote.models.quote_calculation import CalculatedComponent, CalculationComponent, ComponentGroup
from auto_quote.price_lists.models import CatalogueEntry, CustomerDiscountTier, FinishingOption, SupplierArticle, SupplierConfig


# The calculation of the ERP product configurator (P-Kon): every component, whether article, finishing or print setup costs, is priced
# EK × exchange rate × LF = gross price (Brutto-VP); less the customer discount (bb-Rabatt) = sales price per unit (Betrag). The article
# price is the sum of its components. Every row is calculated with all decimals and only shown rounded to the cent; the sum of the rows,
# the price, is rounded to the cent at the end (Tim, 03.12.2026: as enventa calculates).

CENT = Decimal("0.01")
HUNDRED = Decimal(100)
EXCHANGE_RATE_LABEL = "Kurs"
SUPPLIER_FACTOR_LABEL = "LF"
SETUP_LABEL = "Drucknebenkosten"
PRICE_LIST_SOURCE = "Preisliste"
ARTICLE_POSITION = 10
# Words of an ERP component (calculation file) that tell its group when the file gives none, e.g. "Transport frei Haus",
# "myclimate-Beitrag", "Nicht vorkalkulierte Kosten", "Drucknebenkosten pro Farbe/Motiv".
GROUP_WORDS = [
    (ComponentGroup.TRANSPORT, ("transport",)),
    (ComponentGroup.CUSTOMS, ("zoll",)),
    (ComponentGroup.ANCILLARY, ("nebenkosten", "myclimate", "co2", "nachkalk", "nicht vorkalkuliert", "porto")),
]


# A row of the ERP's product configurator has no quantity to enter (Tim, 21.12.2026): it is for one piece, or as a flat amount for all
# pieces of the position. Several pieces of a row, or a share of a one-off cost, therefore stand in its amounts.
def _for_one_piece(component: CalculationComponent) -> CalculationComponent:
    if component.quantity == 1:
        return component
    pieces = decimal(component.quantity)

    def times(amount: float | None) -> float | None:
        return None if amount is None else float(decimal(amount) * pieces)

    return component.model_copy(
        update={
            "quantity": 1.0,
            "list_price": times(component.list_price),
            "purchase_price": times(component.purchase_price),
            "purchase_price_in_currency": times(component.purchase_price_in_currency),
            "sales_price": times(component.sales_price),
        }
    )


def calculate_component(component: CalculationComponent, quantity: Decimal) -> CalculatedComponent:
    component = _for_one_piece(component)
    if component.list_price is not None:
        purchase_price = decimal(component.list_price) * (1 - decimal(component.supplier_discount_percent) / HUNDRED)
    else:
        purchase_price = decimal(component.purchase_price)
    purchase_price_per_unit = purchase_price / quantity if component.flat else purchase_price
    if component.sales_price is not None:
        given_price = decimal(component.sales_price)
        gross_price = given_price / quantity if component.flat else given_price
    else:
        gross_price = purchase_price_per_unit
        for name, factor in component.factors.items():
            # A row with a factor of its own is sold at the sales rate; its cost price keeps the purchase rate.
            is_sales_rate = name == EXCHANGE_RATE_LABEL and component.fixed_factor and component.sales_exchange_rate is not None
            gross_price *= decimal(component.sales_exchange_rate if is_sales_rate else factor)
    gross_price_per_unit = gross_price
    sales_price_per_unit = gross_price_per_unit * (1 - decimal(component.discount_percent) / HUNDRED)
    exchange_rate = component.factors.get(EXCHANGE_RATE_LABEL)
    cost_price_per_unit = purchase_price_per_unit * decimal(exchange_rate) if exchange_rate else purchase_price_per_unit
    group = component.group or _infer_group(component)
    return CalculatedComponent(
        **component.model_dump(exclude={"group", "key"}),
        group=group,
        key=component.key or f"{group}|{component.reference}",
        purchase_price_per_unit=float(purchase_price_per_unit),
        cost_price_per_unit=float(cost_price_per_unit),
        gross_price_per_unit=float(gross_price_per_unit),
        sales_price_per_unit=float(sales_price_per_unit),
    )


def calculate_components(components: list[CalculationComponent], quantity: float) -> list[CalculatedComponent]:
    quantity_decimal = decimal(quantity) if quantity > 0 else Decimal(1)
    calculated = [calculate_component(component, quantity_decimal) for component in sorted(components, key=lambda item: item.position)]
    # The same finishing on two positions gives two rows with the same reference; each row keeps its own key ("…#2").
    seen: dict[str, int] = {}
    unique = []
    for component in calculated:
        seen[component.key] = seen.get(component.key, 0) + 1
        count = seen[component.key]
        unique.append(component if count == 1 else component.model_copy(update={"key": f"{component.key}#{count}"}))
    return unique


# The rows the salesperson changed or added in the P-Konfig over the calculated rows: a changed row replaces the calculated row with its key
# (and goes when that row goes, e.g. with another finishing), an added row is appended.
def apply_component_edits(
    components: list[CalculatedComponent], edits: list[CalculationComponent], quantity: float
) -> list[CalculatedComponent]:
    if not edits:
        return components
    quantity_decimal = decimal(quantity) if quantity > 0 else Decimal(1)
    changed = {edit.key: edit for edit in edits if edit.key and not edit.manual}
    merged = [
        calculate_component(changed[component.key], quantity_decimal) if component.key in changed else component for component in components
    ]
    merged += [calculate_component(edit, quantity_decimal) for edit in edits if edit.manual]
    return sorted(merged, key=lambda component: component.position)


# The price of the components: their rows with all decimals, the sum rounded to the cent.
def sales_price(components: list[CalculatedComponent]) -> float:
    return float(round_cent(sum((decimal(component.sales_price_per_unit) for component in components), Decimal(0))))


# The components of one catalogue product for a quote line: the article, and with a finishing the printing per side and the
# one-off print setup costs (Drucknebenkosten), spread over the quantity. None when our purchase price of the article is unknown.
def build_article_components(
    entry: CatalogueEntry,
    article: SupplierArticle,
    supplier: SupplierConfig,
    quantity: float,
    finishing: FinishingOption | None,
    finishing_sides: int,
) -> list[CalculationComponent] | None:
    if article.purchase_price is None:
        return None
    exchange_rate = exchange_rate_for(supplier, article.currency)
    if exchange_rate is None:
        return None
    basis = article.basis
    is_gross = basis is not None and basis.discount_percent is not None
    components = [
        CalculationComponent(
            position=ARTICLE_POSITION,
            reference=f"{supplier.supplier_number} / {article.article_number}",
            label=article.name,
            group=ComponentGroup.ARTICLE,
            supplier=supplier.supplier_number,
            supplier_name=supplier.supplier_name,
            list_price=article.list_price if is_gross else None,
            supplier_discount_percent=basis.discount_percent if is_gross and basis.discount_percent is not None else 0.0,
            purchase_price=article.purchase_price,
            factors={EXCHANGE_RATE_LABEL: exchange_rate, SUPPLIER_FACTOR_LABEL: supplier.article_factor},
            discount_percent=customer_discount_percent(supplier.customer_discounts, quantity),
            purchase_currency=article.currency,
            exchange_rate=exchange_rate,
            source=PRICE_LIST_SOURCE,
            note=_article_note(article, entry),
        )
    ]
    if finishing is not None and finishing_sides > 0:
        is_tier = finishing.tier_quantity is not None and finishing.tier_price_per_side is not None and quantity > finishing.tier_quantity
        price_per_side = (
            finishing.tier_price_per_side if is_tier and finishing.tier_price_per_side is not None else finishing.price_per_side
        )
        components.append(
            CalculationComponent(
                position=20,
                reference=finishing.id,
                label=f"{finishing.label}, {finishing_sides}-seitig",
                group=ComponentGroup.FINISHING,
                supplier=supplier.supplier_number,
                supplier_name=supplier.supplier_name,
                purchase_price=price_per_side * finishing_sides,
                factors={EXCHANGE_RATE_LABEL: exchange_rate, SUPPLIER_FACTOR_LABEL: supplier.finishing_factor},
                purchase_currency=article.currency,
                exchange_rate=exchange_rate,
                source=PRICE_LIST_SOURCE,
                note=f"{price_per_side:.2f} pro bedruckte Seite × {finishing_sides}; {finishing.note}".strip("; "),
            )
        )
        if finishing.setup_costs:
            components.append(
                CalculationComponent(
                    position=30,
                    reference=f"{finishing.id}_setup",
                    label=SETUP_LABEL,
                    group=ComponentGroup.ANCILLARY,
                    supplier=supplier.supplier_number,
                    supplier_name=supplier.supplier_name,
                    purchase_price=sum(finishing.setup_costs.values()),
                    flat=True,
                    factors={EXCHANGE_RATE_LABEL: exchange_rate, SUPPLIER_FACTOR_LABEL: supplier.setup_factor},
                    purchase_currency=article.currency,
                    exchange_rate=exchange_rate,
                    source=PRICE_LIST_SOURCE,
                    note=" + ".join(f"{label} {amount:.2f}" for label, amount in finishing.setup_costs.items()) + f"; {finishing.note}",
                )
            )
    return components


def customer_discount_percent(tiers: list[CustomerDiscountTier], quantity: float) -> float:
    applicable = [tier for tier in tiers if quantity >= tier.from_quantity]
    return max(applicable, key=lambda tier: tier.from_quantity).percent if applicable else 0.0


def exchange_rate_for(supplier: SupplierConfig, currency: str) -> float | None:
    if currency == "CHF":
        return 1.0
    return supplier.exchange_rates.get(currency)


def purchase_price_from_list(list_price: float, discount_percent: float) -> float:
    return float(round_cent(decimal(list_price) * (1 - decimal(discount_percent) / HUNDRED)))


def round_cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def decimal(value: float) -> Decimal:
    return Decimal(str(value))


def _infer_group(component: CalculationComponent) -> ComponentGroup:
    if component.position <= ARTICLE_POSITION:
        return ComponentGroup.ARTICLE
    text = f"{component.reference} {component.label}".casefold()
    return next((group for group, words in GROUP_WORDS if any(word in text for word in words)), ComponentGroup.FINISHING)


def _article_note(article: SupplierArticle, entry: CatalogueEntry) -> str:
    basis = article.basis
    source = f"{article.source_file}"
    if basis is None:
        return source
    where = "Dateiname" if basis.source == "file_name" else "Dokument"
    colours = (
        f"; Farben: {', '.join(f'{colour} {number}' for colour, number in entry.article_numbers.items())}"
        if len(entry.article_numbers) > 1
        else ""
    )
    return f"{source} ({where}: «{basis.hint}»){colours}"
