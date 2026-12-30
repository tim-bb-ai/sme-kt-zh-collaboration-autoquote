from pydantic import BaseModel

from auto_quote.onlineshop.models import PriceTier, ShopArticle, ShopIndex, ShopVariant


# Prices of the export that are probably typing errors: a larger quantity that costs more per piece, a step that costs a fraction of the
# one before, or a price that changed a lot since the export before (Tim, 29.12.2026: the tool points them out, the salesperson decides).
# The hints name only the change in percent, never an amount.

# A step this much dearer than the one before is no rounding.
RISE = 1.05
FINISHING_RISE = 1.1
# A step below this share of the one before; print prices are left out, their first step carries a minimum charge.
FALL = 0.4
# Changes since the export before, up and down.
CHANGE_UP = 1.3
CHANGE_DOWN = 0.7
# Smaller differences are rounding, whatever their share.
SMALLEST_DIFFERENCE = 0.02
PURCHASE = "Einkaufspreis"
SALES = "Verkaufspreis"


# The price steps of the export before, only for the variants and techniques whose prices changed a lot; internal, kept next to the index
# in the git-ignored data.
class PreviousTiers(BaseModel):
    purchase: list[PriceTier] = []
    sales: list[PriceTier] = []


class PreviousPrices(BaseModel):
    # The exports compared: the current one and the one before.
    source_files: list[str] = []
    previous_files: list[str] = []
    variants: dict[str, PreviousTiers] = {}
    techniques: dict[str, PreviousTiers] = {}


# earlier is the comparison made when the export before came in: what it found stays as long as the price has not changed since.
def compare_exports(index: ShopIndex, previous: ShopIndex, earlier: PreviousPrices | None = None) -> PreviousPrices:
    if earlier is None or earlier.source_files != previous.source_files:
        earlier = PreviousPrices()
    before = {variant.sku: variant for article in previous.articles.values() for variant in article.variants}
    found = PreviousPrices(source_files=index.source_files, previous_files=previous.source_files)
    for article in index.articles.values():
        for variant in article.variants:
            tiers = _tiers_before(variant, before.get(variant.sku), earlier.variants.get(variant.sku))
            if tiers is not None:
                found.variants[variant.sku] = tiers
    for code, technique in index.techniques.items():
        tiers = _tiers_before(technique, previous.techniques.get(code), earlier.techniques.get(code))
        if tiers is not None:
            found.techniques[code] = tiers
    return found


# A price changed again, however little, was looked at: only an unchanged one keeps the steps of the earlier comparison.
def _tiers_before(current, before, earlier: PreviousTiers | None) -> PreviousTiers | None:
    if before is None:
        return None
    changed = _changed(current, before)
    if earlier is None:
        return changed
    purchase = earlier.purchase if current.purchase_tiers == before.purchase_tiers else changed.purchase if changed else []
    sales = earlier.sales if current.sales_tiers == before.sales_tiers else changed.sales if changed else []
    return PreviousTiers(purchase=purchase, sales=sales) if purchase or sales else None


def _changed(current, before) -> PreviousTiers | None:
    purchase = any(change_since(current.purchase_tiers, before.purchase_tiers, tier.from_quantity) for tier in current.purchase_tiers)
    sales = any(change_since(current.sales_tiers, before.sales_tiers, tier.from_quantity) for tier in current.sales_tiers)
    if not purchase and not sales:
        return None
    return PreviousTiers(purchase=before.purchase_tiers if purchase else [], sales=before.sales_tiers if sales else [])


# What looks wrong about the article's prices for the quantity, as one hint; "" when nothing does. sales_tiers are the prices the quote
# uses (the live shop's, so a price corrected there gives no hint any more).
def article_price_hint(
    article: ShopArticle, variant: ShopVariant, sales_tiers: list[PriceTier], quantity: float, before: PreviousTiers | None
) -> str:
    parts = [
        *_findings(PURCHASE, variant.purchase_tiers, quantity, before.purchase if before else [], RISE, FALL),
        *_findings(SALES, sales_tiers, quantity, before.sales if before else [], RISE, FALL),
    ]
    return _hint(f"Artikel {article.sku}", parts)


def finishing_price_hint(
    label: str, purchase_tiers: list[PriceTier], sales_tiers: list[PriceTier], quantity: float, before: PreviousTiers | None
) -> str:
    parts = [
        *_findings(PURCHASE, purchase_tiers, quantity, before.purchase if before else [], FINISHING_RISE, 0),
        *_findings(SALES, sales_tiers, quantity, before.sales if before else [], FINISHING_RISE, 0),
    ]
    return _hint(label, parts)


def _hint(name: str, parts: list[str]) -> str:
    return f"Preis im PIM prüfen, {name}: {'; '.join(parts).rstrip('.')}." if parts else ""


def _findings(name: str, tiers: list[PriceTier], quantity: float, before: list[PriceTier], rise: float, fall: float) -> list[str]:
    tiers = [tier for tier in tiers if tier.price > 0]
    if not tiers:
        return []
    number = max((number for number, tier in enumerate(tiers) if tier.from_quantity <= quantity), default=0)
    found = []
    pair = step_jump(tiers, number, rise, fall)
    if pair is not None:
        lower, upper = pair
        found.append(
            f"{name} ab {pieces(upper.from_quantity)} Stk. {change_text(upper.price / lower.price)} ab {pieces(lower.from_quantity)} Stk."
        )
    factor = change_since(tiers, before, tiers[number].from_quantity)
    if factor is not None:
        found.append(f"{name} ab {pieces(tiers[number].from_quantity)} Stk. {change_text(factor)} in einem früheren PIM-Export")
    return found


# The two neighbouring steps that do not fit together and make the step «number» doubtful, None when it looks right.
def step_jump(tiers: list[PriceTier], number: int, rise: float = RISE, fall: float = FALL) -> tuple[PriceTier, PriceTier] | None:
    def rises(index: int) -> bool:
        return 0 < index < len(tiers) and _differs(tiers[index - 1].price, tiers[index].price, rise)

    def falls(index: int) -> bool:
        lower, upper = tiers[index - 1].price, tiers[index].price if index < len(tiers) else 0
        return 0 < index < len(tiers) and upper < lower * fall and lower - upper >= SMALLEST_DIFFERENCE

    if rises(number):
        return tiers[number - 1], tiers[number]
    # After a step that is itself too dear, the normal price is no fall.
    if falls(number) and not rises(number - 1):
        return tiers[number - 1], tiers[number]
    if rises(number + 1) or (number == 0 and falls(1)):
        return tiers[number], tiers[number + 1]
    return None


# The price of the step against the same step of the export before, as a factor; None without a large change.
def change_since(tiers: list[PriceTier], before: list[PriceTier], from_quantity: float) -> float | None:
    now = next((tier for tier in tiers if tier.from_quantity == from_quantity and tier.price > 0), None)
    old = next((tier for tier in before if tier.from_quantity == from_quantity and tier.price > 0), None)
    if now is None or old is None or now.currency != old.currency or abs(now.price - old.price) < SMALLEST_DIFFERENCE:
        return None
    # A step that did not fit its neighbours before and does now was corrected.
    if _doubtful(before, old) and not _doubtful(tiers, now):
        return None
    factor = now.price / old.price
    return factor if factor >= CHANGE_UP or factor <= CHANGE_DOWN else None


def _doubtful(tiers: list[PriceTier], tier: PriceTier) -> bool:
    return step_jump(tiers, tiers.index(tier), FINISHING_RISE, FALL) is not None


def _differs(lower: float, upper: float, rise: float) -> bool:
    return upper >= lower * rise and upper - lower >= SMALLEST_DIFFERENCE


# «18 % höher als», «95 % tiefer als», «99-mal so hoch wie».
def change_text(factor: float) -> str:
    if factor >= 3:
        return f"{pieces(factor)}-mal so hoch wie"
    return f"{abs(factor - 1) * 100:.0f} % {'höher' if factor > 1 else 'tiefer'} als"


def pieces(value: float) -> str:
    return f"{value:,.0f}".replace(",", "'")
