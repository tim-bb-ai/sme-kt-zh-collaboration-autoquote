import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

from auto_quote.models.quote_calculation import CalculationComponent, ComponentGroup
from auto_quote.onlineshop.live import LivePrices, LiveTechnique, LiveVariant
from auto_quote.onlineshop.models import (
    PriceTier,
    PrintPosition,
    PrintTechnique,
    RoundingMode,
    ShopArticle,
    ShopConfig,
    ShopIndex,
    ShopVariant,
)
from auto_quote.onlineshop.price_checks import PreviousPrices, article_price_hint, finishing_price_hint, pieces
from auto_quote.price_lists.calculation import EXCHANGE_RATE_LABEL, SUPPLIER_FACTOR_LABEL, decimal, round_cent


# The price the shop's configurator shows, checked against bbtrading.ch (Climber 85, 100, 137 and 2500 pieces, two positions;
# insulated bottle with laser engraving; compass and bag with handling fees):
#   total = quantity × (article price + print price of every position) + one-off costs of every position + handling of every position
# The article and print prices are the tiers whose "from" quantity is reached (the shop's "from", not "from_calculated"); one-off
# costs (setup_sales) and the handling fee are charged once per print position. The shop shows total / quantity, rounded to the cent;
# the quote rounds the price per piece by the ShopConfig (bb includes the one-off costs in the price per piece).
# With live prices (see live.py) the tiers, setup and handling are today's prices of the shop; without them, or for a part the shop did
# not return, the export's prices are used, converted to today's exchange rate.

SHOP_LABEL = "Onlineshop"
# Article numbers of the shop's own range (articles of several suppliers); other shop article numbers start with the supplier's number.
SHOP_OWN_RANGE = "100"
SETUP_LABEL = "Einrichtekosten"
SETUP_REFERENCE_SUFFIX = "_setup"
HANDLING_LABEL = "Handling"
CHF = "CHF"
LIVE_SOURCE = "Shop live"
EXPORT_SOURCE = "Shop-Export"
# How far (CHF) a finishing price may be from purchase × export rate × finishing_markup to count as derived: the export rounds both
# prices to the cent. 2 Rappen keep fixed CHF setup prices fixed; checked on 49 articles (27.11.2026).
DERIVED_TOLERANCE = 0.02
_EXPORT_DATE = re.compile(r"(20\d\d)-(\d\d)-(\d\d)")
_ROUNDING = {RoundingMode.DOWN: ROUND_FLOOR, RoundingMode.HALF_UP: ROUND_HALF_UP, RoundingMode.UP: ROUND_CEILING}
# Words of a print position and of the finishing text, so the position the text names is chosen («auf Rücken» -> «Hinten», «5. Segment»
# -> «Auf 5. Segment»; test cases 08.12.2026). A place (back, chest, ...) counts twice as much as a side (left, top, ...).
_PLACE_WORDS = {
    "back": ("rueckseite", "ruecken", "hinten", "back", "rear"),
    "front": ("vorderseite", "vorne", "vorn", "front"),
    "chest": ("brust", "chest"),
    "sleeve": ("aermel", "arm", "sleeve"),
    "neck": ("nacken", "neck"),
    "lid": ("deckel", "lid"),
    "shaft": ("schaft", "barrel"),
    "clip": ("clip",),
}
_SIDE_WORDS = {
    "left": ("links", "linke", "linken", "linkem", "left"),
    "right": ("rechts", "rechte", "rechten", "rechtem", "right"),
    "top": ("oben", "obere", "oberen", "top"),
    "bottom": ("unten", "untere", "unteren", "bottom"),
    "middle": ("mittig", "mitte", "center", "centre"),
}
DEFAULT_PLACE = "front"
_PLACE = {word: place for place, words in _PLACE_WORDS.items() for word in words}
_SIDE = {word: side for side, words in _SIDE_WORDS.items() for word in words}
_SEGMENT = re.compile(r"(\d+)\s*\.?\s*segment|segment[\s_]*(\d+)")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_PLACE_WORD = re.compile(r"[a-z]+")


@dataclass
class ShopPricing:
    total: float
    shop_unit_price: float
    unit_price: float
    components: list[CalculationComponent]
    # False when a purchase price is in a currency without exchange rate: the margin cannot be shown then.
    cost_complete: bool
    notes: list[str] = field(default_factory=list)
    # Quantities the shop does not sell (minimum quantity of the article or of a print technique); shown as a warning (Tim, 02.12.2026).
    warnings: list[str] = field(default_factory=list)
    # Prices that are probably typing errors in the PIM (see price_checks.py), as points to check.
    price_hints: list[str] = field(default_factory=list)


# The one-off setup of a finishing, not its handling.
def is_setup(component: CalculationComponent) -> bool:
    return component.flat and component.reference.endswith(SETUP_REFERENCE_SUFFIX)


# «Lager 328 Stk. (Schwarz) laut Shop, Stand 29.12.2026 09:15; Eingang 1'000 Stk. am 22.01.2027»; read_at is when the shop was read,
# None for the stock of the export («laut Export vom 11.12.2026»).
def stock_text(index: ShopIndex, variant: ShopVariant, with_colour: bool = True, read_at: datetime | None = None) -> str:
    colour = f" ({variant.colour})" if variant.colour and with_colour else ""
    found = _EXPORT_DATE.search(" ".join(index.source_files))
    source = f" laut Export vom {found[3]}.{found[2]}.{found[1]}" if found else ""
    if read_at is not None:
        source = f" laut Shop, Stand {read_at:%d.%m.%Y %H:%M}"
    text = f"Lager {pieces(variant.stock or 0)} Stk.{colour}{source}"
    if variant.stock_incoming:
        date = variant.stock_incoming_date
        when = f" am {date[8:10]}.{date[5:7]}.{date[:4]}" if len(date) == 10 else ""
        text += f"; Eingang {pieces(variant.stock_incoming)} Stk.{when}"
    return text


# The variant with the stock the shop shows today; unchanged when the shop could not be read.
def with_live_stock(variant: ShopVariant, live: LiveVariant | None) -> ShopVariant:
    if live is None:
        return variant
    return variant.model_copy(
        update={"stock": live.stock, "stock_incoming": live.stock_incoming, "stock_incoming_date": live.stock_incoming_date}
    )


def price_configuration(
    index: ShopIndex,
    config: ShopConfig,
    article: ShopArticle,
    variant: ShopVariant,
    quantity: float,
    technique_codes: list[str],
    live: LivePrices | None = None,
    # The text of each finishing in order (e.g. «Siebdruck auf Rücken»): picks the print position it names.
    position_texts: list[str] | None = None,
    # The prices of the export before, for the points to check.
    previous: PreviousPrices | None = None,
) -> ShopPricing:
    quantity_decimal = decimal(quantity) if quantity > 0 else Decimal(1)
    previous = previous or PreviousPrices()
    notes: list[str] = []
    warnings: list[str] = []
    cost_complete = True

    converted: set[str] = set()
    article_purchase = tier_for(variant.purchase_tiers, quantity)
    live_article = live is not None and live.article_tiers is not None
    sales_tiers = live.article_tiers if live is not None and live.article_tiers is not None else variant.sales_tiers
    article_tier = tier_for(sales_tiers, quantity)
    if not live_article:
        article_tier = _current_sales_tier(article_tier, article_purchase, config, converted)
    minimum = sales_tiers[0].from_quantity if sales_tiers else 0
    if quantity < minimum:
        notes.append(f"Mindestmenge im Shop {minimum:g} Stk., Preis der ersten Staffel")
        warnings.append(f"Artikel im Shop erst ab {minimum:g} Stk. bestellbar")
    price_hints = [article_price_hint(article, variant, sales_tiers, quantity, previous.variants.get(variant.sku))]
    # The supplier's stock, where the PIM keeps it: more than in stock may take longer (Tim, 11.12.2026). Today's from the shop (Tim,
    # 29.12.2026), else the one of the export.
    live_variant = live.variant if live is not None else None
    stocked = with_live_stock(variant, live_variant)
    read_at = live.fetched_at if live is not None and live_variant is not None else None
    stock_note = stock_text(index, stocked, with_colour=False, read_at=read_at) if stocked.stock is not None else ""
    if stocked.stock is not None and quantity > stocked.stock:
        warnings.append(f"Mehr bestellt als an Lager: {stock_text(index, stocked, read_at=read_at)}")
    # The cost price as the shop's «eNVenta Offerte» computes it: the export's purchase price less the Einkaufsabschlag (test cases
    # 08.12.2026: for some suppliers the export price is the list price, the real cost price lower). Only the cost, not the sales price.
    discount = purchase_discount(article, variant, config)
    cost_tier = _discounted(article_purchase, discount)
    purchase, complete = _purchase_in_chf(cost_tier, config)
    cost_complete &= complete
    components = [
        CalculationComponent(
            position=10,
            # The shop article as enventa knows it (100_02518_P in the P-Konfig, Tim 10.12.2026); the variant is named in the note.
            reference=article.sku,
            label=article.title or article.name,
            group=ComponentGroup.ARTICLE,
            supplier=article_supplier(article),
            supplier_name=SHOP_LABEL,
            purchase_price=purchase,
            sales_price=article_tier.price if article_tier else 0.0,
            factors={"AF": variant.article_factor, "IQ": variant.import_quota},
            fixed_price=variant.fixed_sales_price,
            source=LIVE_SOURCE if live_article else EXPORT_SOURCE,
            note="; ".join(part for part in (_tier_note(article_tier, variant.colour, discount), stock_note) if part),
            **_purchase_display(cost_tier, config),
        )
    ]
    total = quantity_decimal * decimal(article_tier.price if article_tier else 0.0)

    positions = index.position_sets[variant.position_set] if 0 <= variant.position_set < len(index.position_sets) else []
    used: set[int] = set()
    for number, code in enumerate(technique_codes, start=1):
        technique = index.techniques.get(code)
        position_text = position_texts[number - 1] if position_texts and len(position_texts) >= number else ""
        position_index = _find_position(positions, code, used, position_text)
        if technique is None or position_index is None:
            notes.append(f"Veredelung {code} gibt es für diesen Artikel im Shop nicht; nicht eingerechnet")
            warnings.append(f"Veredelung {number} ({code}) gibt es für diesen Artikel im Shop nicht")
            continue
        used.add(position_index)
        position = positions[position_index]
        technique_purchase = tier_for(technique.purchase_tiers, quantity)
        live_technique = live.techniques.get(code) if live is not None else None
        if live_technique is not None:
            print_tier = tier_for(live_technique.tiers, quantity)
            technique_minimum = live_technique.tiers[0].from_quantity if live_technique.tiers else 0
        else:
            technique_minimum = technique.sales_tiers[0].from_quantity if technique.sales_tiers else 0
            if live is not None and live.techniques:
                notes.append(f"{technique.label}: im Shop für diese Variante nicht angeboten, Exportpreis")
            print_tier = _current_sales_tier(
                tier_for(technique.sales_tiers, quantity), technique_purchase, config, converted, config.finishing_markup
            )
        if quantity < technique_minimum:
            notes.append(f"{technique.label}: im Shop erst ab {technique_minimum:g} Stk. bestellbar, Preis der ersten Staffel")
            warnings.append(f"Veredelung {number} ({technique.label}) im Shop erst ab {technique_minimum:g} Stk. bestellbar")
        print_tiers = live_technique.tiers if live_technique is not None else technique.sales_tiers
        price_hints.append(
            finishing_price_hint(technique.label, technique.purchase_tiers, print_tiers, quantity, previous.techniques.get(code))
        )
        print_purchase, complete = _purchase_in_chf(technique_purchase, config)
        technique_source = LIVE_SOURCE if live_technique is not None else EXPORT_SOURCE
        cost_complete &= complete
        base = 10 + 10 * number
        # Each finishing position has its own Nebenkosten rows, named after it, so the costs of each stay apart (Tim, 02.12.2026).
        finishing_name = f"Veredelung {number}: {technique.label} ({_position_label(position.position)})"
        components.append(
            CalculationComponent(
                position=base,
                reference=code,
                label=f"{technique.label} ({_position_label(position.position)})",
                group=ComponentGroup.FINISHING,
                supplier=code.split("_")[0],
                supplier_name=technique.supplier,
                purchase_price=print_purchase,
                sales_price=print_tier.price if print_tier else 0.0,
                source=technique_source,
                note=_tier_note(print_tier, ""),
                **_purchase_display(technique_purchase, config),
            )
        )
        total += quantity_decimal * decimal(print_tier.price if print_tier else 0.0)
        setup_colours = _setup_colours(technique, live_technique, config)
        setup_purchase_tier = PriceTier(from_quantity=1, price=technique.setup_purchase * setup_colours, currency=technique.setup_currency)
        setup_sales = round(
            setup_colours
            * (
                live_technique.setup
                if live_technique is not None
                else _current_sales(
                    technique.setup_sales,
                    PriceTier(from_quantity=1, price=technique.setup_purchase, currency=technique.setup_currency),
                    config,
                    converted,
                    config.finishing_markup,
                )
            ),
            2,
        )
        setup_purchase, complete = _purchase_in_chf(setup_purchase_tier, config)
        cost_complete &= complete
        components.append(
            CalculationComponent(
                position=base + 1,
                reference=f"{code}{SETUP_REFERENCE_SUFFIX}",
                label=f"{SETUP_LABEL} {finishing_name}",
                group=ComponentGroup.ANCILLARY,
                supplier=code.split("_")[0],
                supplier_name=technique.supplier,
                purchase_price=setup_purchase,
                sales_price=setup_sales,
                flat=True,
                source=technique_source,
                note=f"einmalig CHF {setup_sales:.2f} pro Position" if setup_sales else "im Shop inklusive",
                **_purchase_display(setup_purchase_tier, config),
            )
        )
        total += decimal(setup_sales)
        handling_sales = (
            round_cent(decimal(live_technique.handling))
            if live_technique is not None
            else round_cent(decimal(position.handling) * decimal(config.handling_factor))
        )
        rule = handling_rule(position.handling_currency, config) if position.handling else None
        if rule is not None:
            # The company's own rule instead of the shop's fee: the row is calculated from the fee in its currency, with all decimals.
            purchase_rate = 1.0 if position.handling_currency == CHF else config.exchange_rates.get(position.handling_currency)
            cost_complete &= purchase_rate is not None
            rates = {} if purchase_rate is None else {EXCHANGE_RATE_LABEL: purchase_rate}
            sales_rate = rule["sales_exchange_rate"]
            components.append(
                CalculationComponent(
                    position=base + 2,
                    reference=f"{code}_handling",
                    label=f"{HANDLING_LABEL} {finishing_name}",
                    group=ComponentGroup.ANCILLARY,
                    supplier=code.split("_")[0],
                    supplier_name=technique.supplier,
                    purchase_price=position.handling,
                    purchase_currency=position.handling_currency,
                    purchase_price_in_currency=position.handling,
                    exchange_rate=purchase_rate,
                    flat=True,
                    source=technique_source,
                    note=f"{position.handling:g} {position.handling_currency} × {sales_rate:g} × {config.handling_markup:g}, "
                    f"einmalig pro Position (Shop: {handling_sales:.2f})",
                    **{**rule, "factors": {**rates, **rule["factors"]}},
                )
            )
            total += decimal(position.handling) * decimal(sales_rate) * decimal(config.handling_markup or 1)
        elif handling_sales:
            handling_purchase_tier = PriceTier(from_quantity=1, price=position.handling, currency=position.handling_currency)
            handling_purchase, complete = _purchase_in_chf(handling_purchase_tier, config)
            cost_complete &= complete
            components.append(
                CalculationComponent(
                    position=base + 2,
                    reference=f"{code}_handling",
                    label=f"{HANDLING_LABEL} {finishing_name}",
                    group=ComponentGroup.ANCILLARY,
                    supplier=code.split("_")[0],
                    supplier_name=technique.supplier,
                    purchase_price=handling_purchase,
                    sales_price=float(handling_sales),
                    flat=True,
                    source=technique_source,
                    **_purchase_display(handling_purchase_tier, config),
                    note=(
                        "Handling laut Shop, einmalig pro Position"
                        if live_technique is not None
                        else f"{position.handling:g} {position.handling_currency} × {config.handling_factor:g}, einmalig pro Position"
                    ),
                )
            )
            total += handling_sales

    total = round_cent(total)
    if live is not None:
        notes.append(f"Preise live von bbtrading.ch, Stand {live.fetched_at:%d.%m.%Y %H:%M}")
        if not live_article:
            notes.append("Artikelpreis im Shop nicht lesbar: Exportpreis")
    elif config.live_prices:
        notes.append("Shop nicht erreichbar: Preise aus dem Export")
    if converted:
        notes.append(
            "Shoppreise mit aktuellem Kurs umgerechnet: "
            + ", ".join(
                f"{c} {config.export_exchange_rates[c]:g} (Export) -> {sales_exchange_rate(c, config):g}" for c in sorted(converted)
            )
        )
    exact_unit_price = total / quantity_decimal
    shop_unit_price = round_cent(exact_unit_price)
    unit_price = round_to_step(shop_unit_price, config)
    notes.append(
        f"Shop: CHF {total:.2f} für {quantity:g} Stk. = {shop_unit_price:.2f}/Stk. (Nebenkosten eingerechnet); "
        f"Offerte {unit_price:.2f} ({_rounding_text(config)})"
    )
    return ShopPricing(
        total=float(total),
        shop_unit_price=float(shop_unit_price),
        unit_price=float(unit_price),
        components=components,
        cost_complete=cost_complete,
        notes=notes,
        warnings=warnings,
        price_hints=[hint for hint in dict.fromkeys(price_hints) if hint],
    )


def tier_for(tiers: list[PriceTier], quantity: float) -> PriceTier | None:
    if not tiers:
        return None
    reached = [tier for tier in tiers if quantity >= tier.from_quantity]
    return reached[-1] if reached else tiers[0]


def round_to_step(value: Decimal, config: ShopConfig) -> Decimal:
    if config.rounding_mode == RoundingMode.EXACT:
        return round_cent(value)
    step = decimal(config.rounding_step) if config.rounding_step > 0 else Decimal("0.01")
    if config.rounding_mode == RoundingMode.BELOW:
        below = ((value / step).quantize(Decimal(1), rounding=ROUND_CEILING) - 1) * step
        # A price of one step or less (e.g. 0.05) stays as it is rather than becoming 0.
        return round_cent(below) if below > 0 else value
    steps = (value / step).quantize(Decimal(1), rounding=_ROUNDING[config.rounding_mode])
    return round_cent(steps * step)


def _rounding_text(config: ShopConfig) -> str:
    if config.rounding_mode == RoundingMode.EXACT:
        return "exakter Shoppreis"
    if config.rounding_mode == RoundingMode.BELOW:
        return f"auf {config.rounding_step:.2f} unter dem Shoppreis abgerundet"
    mode = {RoundingMode.DOWN: "abgerundet", RoundingMode.HALF_UP: "gerundet", RoundingMode.UP: "aufgerundet"}[config.rounding_mode]
    return f"{mode} auf {config.rounding_step:.2f}"


# The same technique on two positions (e.g. front and back) needs two different positions offering it. Of the free positions the one
# the finishing text names wins; without a named place the front (Tim, 10.12.2026: by default bb prints on the front, not the back),
# else the first free one (the shop's order).
def _find_position(positions: list[PrintPosition], code: str, used: set[int], text: str = "") -> int | None:
    candidates = [i for i, position in enumerate(positions) if position.technique == code]
    free = [i for i in candidates if i not in used]
    wanted = (_place_words(text) if text else {}) if free else {}
    if free and not any(word in _PLACE_WORDS or word.startswith("segment") for word in wanted):
        wanted = {**wanted, DEFAULT_PLACE: 2}
    if wanted:
        scores = [
            (sum(weight for word, weight in _place_words(positions[i].position).items() if word in wanted), -order, i)
            for order, i in enumerate(free)
        ]
        best = max(scores)
        if best[0] > 0:
            return best[2]
    return free[0] if free else (candidates[0] if candidates else None)


# The places and sides a text names, with their weight: {"back": 2, "left": 1, "segment5": 2}.
def _place_words(text: str) -> dict[str, int]:
    text = text.casefold().translate(_UMLAUTS)
    words = {f"segment{first or second}": 2 for first, second in _SEGMENT.findall(text)}
    for word in _PLACE_WORD.findall(text):
        if word in _PLACE:
            words[_PLACE[word]] = 2
        elif word in _SIDE:
            words[_SIDE[word]] = 1
    return words


def _purchase_currency(tiers: list[PriceTier]) -> str:
    return tiers[0].currency if tiers else CHF


# The rate the shop prices its sales prices with: bb's rate towards customers (quote rate), else the purchase rate (Tim, 02.12.2026:
# the shop's prices follow the customer rate, the purchase prices the supplier rate).
def sales_exchange_rate(currency: str, config: ShopConfig) -> float | None:
    return config.quote_exchange_rates.get(currency) or config.exchange_rates.get(currency)


# The company's rule for a handling row in this currency: the sales rate and the markup as the row's own factor (fixed_factor). None
# without a markup or a rate.
def handling_rule(currency: str, config: ShopConfig) -> dict | None:
    code = currency.strip().upper() or CHF
    rate = 1.0 if code == CHF else sales_exchange_rate(code, config)
    if config.handling_markup is None or rate is None:
        return None
    return {"sales_exchange_rate": rate, "factors": {SUPPLIER_FACTOR_LABEL: config.handling_markup}, "fixed_factor": True}


# The factor from the export's rate to today's rate for sales prices of articles bought in this currency; None if there is nothing to
# convert (CHF, a rate missing, or the same rate).
def _rate_change(currency: str, config: ShopConfig) -> Decimal | None:
    current, exported = sales_exchange_rate(currency, config), config.export_exchange_rates.get(currency)
    if currency == CHF or not current or not exported or current == exported:
        return None
    return decimal(current) / decimal(exported)


# The sales price with today's rate (see ShopConfig.export_exchange_rates). A finishing (markup given) follows the rate only when the
# shop derives its price from the purchase price, i.e. purchase × export rate × finishing_markup within 2 Rappen; a finishing priced at a
# fixed CHF amount (e.g. some setup costs) stays as it is, as the shop keeps it. Converted currencies
# are added to `converted` for the note.
def _current_sales(price: float, purchase: PriceTier | None, config: ShopConfig, converted: set[str], markup: float | None = None) -> float:
    currency = purchase.currency if purchase is not None else CHF
    factor = _rate_change(currency, config)
    if factor is None or not price:
        return price
    if markup is not None and purchase is not None:
        expected = purchase.price * config.export_exchange_rates[currency] * markup
        if expected <= 0 or abs(price - expected) > DERIVED_TOLERANCE:
            return price
    converted.add(currency)
    return float(round_cent(decimal(price) * factor))


def _current_sales_tier(
    tier: PriceTier | None, purchase: PriceTier | None, config: ShopConfig, converted: set[str], markup: float | None = None
) -> PriceTier | None:
    if tier is None:
        return None
    price = _current_sales(tier.price, purchase, config, converted, markup)
    return tier if price == tier.price else tier.model_copy(update={"price": price})


def _purchase_in_chf(tier: PriceTier | None, config: ShopConfig) -> tuple[float, bool]:
    if tier is None:
        return 0.0, False
    if tier.currency == CHF:
        return tier.price, True
    rate = config.exchange_rates.get(tier.currency)
    if rate is None:
        return 0.0, False
    return float(round_cent(decimal(tier.price) * decimal(rate))), True


# The purchase price as the supplier charges it, with the rate used for CHF (shown in the P-Konfig only).
def _purchase_display(tier: PriceTier | None, config: ShopConfig) -> dict:
    if tier is None:
        return {}
    rate = 1.0 if tier.currency == CHF else config.exchange_rates.get(tier.currency)
    sales_rate = None if tier.currency == CHF else sales_exchange_rate(tier.currency, config)
    return {
        "purchase_currency": tier.currency,
        "purchase_price_in_currency": tier.price,
        "exchange_rate": rate,
        # The shop prices its sales prices with the quote rate (sales_exchange_rate); shown in the P-Konfig when it differs.
        "sales_exchange_rate": sales_rate if sales_rate != rate else None,
    }


def _tier_note(tier: PriceTier | None, colour: str, discount: float = 0.0) -> str:
    parts = [f"Shop-Staffel ab {tier.from_quantity:g} Stk." if tier else "keine Shop-Staffel"]
    if colour:
        parts.append(f"Variante {colour}")
    if discount:
        parts.append(f"EK abzüglich Einkaufsabschlag {discount:g} % wie im Shop")
    return ", ".join(parts)


# The Einkaufsabschlag of a variant in percent: from the export, else the configured one of its supplier, else 0.
def purchase_discount(article: ShopArticle, variant: ShopVariant, config: ShopConfig) -> float:
    if variant.purchase_discount:
        return variant.purchase_discount
    supplier = article.supplier_id.split("_")[0] if "_" in article.supplier_id else article.supplier_id
    return config.purchase_discounts.get(supplier, 0.0)


# The shop rounds the article's purchase tier to the cent, also without a discount (three decimals -> two), and takes the percent off without
# rounding again (nextag-product.js, 08.12.2026).
def _discounted(tier: PriceTier | None, percent: float) -> PriceTier | None:
    if tier is None:
        return tier
    price = round_cent(decimal(tier.price))
    return tier.model_copy(update={"price": float(price - price / 100 * decimal(percent) if percent else price)})


# The print position each finishing code gets, in the order of the codes («Auf Schaft», «Vorderseite»); "" where there is none.
def finishing_positions(positions: list[PrintPosition], codes: list[str], texts: list[str]) -> list[str]:
    used: set[int] = set()
    found = []
    for number, code in enumerate(codes):
        index = _find_position(positions, code, used, texts[number] if number < len(texts) else "")
        if index is not None:
            used.add(index)
        found.append(_position_label(positions[index].position) if index is not None else "")
    return found


# The supplier number of a shop article: from the supplier's article number («<supplier>_…»), else from the shop article number, which
# starts with the supplier's number outside the shop's own range; some suppliers' exports carry only their own article number
# (Tim, 10.12.2026, R02).
def article_supplier(article: ShopArticle) -> str:
    if "_" in article.supplier_id:
        return article.supplier_id.split("_")[0]
    prefix = article.sku.split("_")[0] if "_" in article.sku else ""
    return prefix if prefix.isdigit() and prefix != SHOP_OWN_RANGE else ""


# How many times the shop charges the setup of a technique: once per print colour where the setup counts per colour (live «type», else
# the local list setup_per_colour), otherwise once per print position.
def _setup_colours(technique: PrintTechnique, live_technique: LiveTechnique | None, config: ShopConfig) -> int:
    per_colour = (
        live_technique.per_colour
        if live_technique is not None
        else any(technique.code.startswith(prefix) for prefix in config.setup_per_colour if prefix)
    )
    return int(technique.colours) if per_colour and technique.colours.isdigit() and int(technique.colours) > 0 else 1


# "vorderseite_oben" -> "Vorderseite oben"; positions of bb's own articles are already written out ("Vorderseite").
def _position_label(position: str) -> str:
    text = position.replace("_", " ").strip()
    return text[:1].upper() + text[1:]
