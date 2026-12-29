from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, field_validator


# The online shop export (PIM) as the app keeps it: per shop article (head article) its variants with the sales price tiers of the
# shop and the purchase prices, and the print positions with the printing techniques that can be ordered on them. Purchase prices stay
# in this git-ignored data and never reach the model; the catalogue and the prompt only get the shop's sales prices.


class PriceTier(BaseModel):
    from_quantity: float
    price: float
    currency: str = "CHF"


class LeadTime(BaseModel):
    from_quantity: float
    days: float


class PrintTechnique(BaseModel):
    code: str
    # E.g. "Tampondruck, 1-seitig, 1-farbig", from "Veredelung: Tampondruck, 1-seitig, 1-farbig".
    label: str
    technique: str = ""
    colours: str = ""
    sales_tiers: list[PriceTier] = []
    purchase_tiers: list[PriceTier] = []
    # One-off costs per print position (Einrichtung, Klischee, Sieb): purchase price in its currency and the shop's sales price in CHF.
    setup_purchase: float = 0.0
    setup_currency: str = "CHF"
    setup_sales: float = 0.0
    supplier: str = ""
    # Working days the print takes, from a quantity on (lieferzeit_drucktechnik); empty when the export has none.
    lead_times: list[LeadTime] = []
    # The short name of the technique in the ERP (its ERP designation in the export): the article number there when the technique's own
    # code is too long. Empty when the export has none.
    erp_article: str = ""


class PrintPosition(BaseModel):
    position: str
    technique: str
    # Handling fee of the supplier per print position (e.g. 0.12 EUR); the shop adds it once to the one-off costs.
    handling: float = 0.0
    handling_currency: str = "EUR"


class ShopVariant(BaseModel):
    sku: str
    colour: str = ""
    # All colours of a multi-coloured variant, the main one first (filter_color_original, _2, _3 of the export: e.g. body, clip,
    # button), without repeats; empty for older indexes.
    colours: list[str] = []
    supplier_id: str = ""
    # The supplier's order number with its colour name, e.g. "1.3703 / style icon" (bestellnummer of the export).
    order_number: str = ""
    # Customs tariff number (warencode of the export), e.g. "8211.9300".
    customs_tariff: str = ""
    sales_tiers: list[PriceTier] = []
    purchase_tiers: list[PriceTier] = []
    # Index into ShopIndex.position_sets: variants of an article mostly share their print positions.
    position_set: int = -1
    # enventa's factors of the purchase price (einkaufspreis_afaktor, einkaufspreis_iq): Artikelfaktor and Importquote, shown in the
    # P-Konfig (VP brutto = EK × Kurs × LF × AF × IQ).
    article_factor: float = 1.0
    import_quota: float = 1.0
    # «VK fix» (prices_sales_manual): the shop's sales price is set by hand; the calculation is still shown, but does not change it.
    fixed_sales_price: bool = False
    # Sales discount group of enventa (vkrabattgruppe_code), e.g. "RG_A".
    discount_group: str = ""
    # The shop's «Einkaufsabschlag» in percent (custom_product_einkaufsabschlag, if the export has it): the supplier's discount on the
    # purchase price of the export, which is often the list price. 0: see ShopConfig.purchase_discounts.
    purchase_discount: float = 0.0
    # The supplier factor (LF) of the variant as the PIM keeps it (lieferant_zuschlag_grundpreis); 0 when the export has none.
    supplier_factor: float = 0.0
    # Stock of the supplier on the day of the export, for articles whose stock the PIM keeps (lagerverwaltung): pieces in stock and the
    # next incoming quantity with its date (ISO). None when the stock is not kept.
    stock: float | None = None
    stock_incoming: float | None = None
    stock_incoming_date: str = ""
    # Logistics of the PIM: net weight per piece in grams, the export carton (pieces, gross weight in kg, outer size in cm) and the
    # product's climate impact in kg CO2 per piece. None or empty when the export has none.
    weight_g: float | None = None
    carton_quantity: float | None = None
    carton_gross_kg: float | None = None
    carton_size_cm: list[float] = []
    co2_kg: float | None = None


class ShopArticle(BaseModel):
    sku: str
    name: str
    title: str = ""
    supplier_id: str = ""
    family: str = ""
    categories: list[str] = []
    # Country of origin (countryOfOrigin of the export, codes written out: "CN", "CHN", "CHINA" -> "China").
    origin: str = ""
    # Notes of purchasing for the P-Konfig (memo_pkonf), e.g. minimum order values and setup costs of the supplier; and the article
    # note (memo_artikelnotiz), e.g. who is responsible. Internal, never in a quote.
    supplier_note: str = ""
    article_note: str = ""
    variants: list[ShopVariant] = []
    # The variant whose prices most variants share; quoted when the request names no colour.
    main_variant: str = ""
    # Delivery of the PIM: the shortest delivery time in working days (lieferfrist_min) and the transport time (laufzeit_transport).
    delivery_days: float | None = None
    transport_days: float | None = None
    # The supplier's delivery time in working days from a quantity on (lieferfristen), without the transport.
    lead_times: list[LeadTime] = []
    # Codes of the PIM for the transport calculation: material (materialcode_bb) and transport route (transport_route).
    material_code: str = ""
    transport_route: str = ""
    # The supplier number in the ERP (lieferantennr_enventa), where it differs from the article number's prefix.
    erp_supplier_number: str = ""
    # Whether the supplier already compensates the CO2 of the article (already_compensated).
    compensated: bool = False


# A sales discount group of the ERP: the discount in percent from a position value in CHF on.
class DiscountStep(BaseModel):
    from_value: float
    percent: float


# The factors the PIM keeps per supplier (family «lieferant»): on the article's purchase price and on print and setup.
class SupplierFactors(BaseModel):
    name: str = ""
    article_factor: float = 0.0
    print_factor: float = 0.0


class ShopIndex(BaseModel):
    articles: dict[str, ShopArticle] = {}
    techniques: dict[str, PrintTechnique] = {}
    position_sets: list[list[PrintPosition]] = []
    source_files: list[str] = []
    # From a full PIM export (families «rabattgruppe» and «lieferant»); empty with an export of articles only. Internal values, kept only
    # in the git-ignored index.
    discount_groups: dict[str, list[DiscountStep]] = {}
    suppliers: dict[str, SupplierFactors] = {}


class RoundingMode(StrEnum):
    # The shop price to the cent, not rounded (bb's rule since 30.11.2026).
    EXACT = "exact"
    # The next step strictly below the shop price: 23.95 -> 23.90, 23.52 -> 23.50.
    BELOW = "below"
    DOWN = "down"
    HALF_UP = "half_up"
    UP = "up"


# The exchange rates bb's CFO sets (CHF per unit of the currency), editable in the admin under «Artikel und Preise». They price the
# purchase prices of the shop, the price lists and the supplier articles (URL, offer), see Kurs in the P-Konfig.
class ExchangeRates(BaseModel):
    # Purchase rates: for the purchase prices (shop, price lists, supplier articles).
    rates: dict[str, float]
    # Quote rates: for a quote to the customer in that currency (PDF); a currency without one uses its purchase rate.
    quote_rates: dict[str, float] = {}

    @field_validator("rates", "quote_rates")
    @classmethod
    def _check_rates(cls, rates: dict[str, float]) -> dict[str, float]:
        checked = {}
        for currency, rate in rates.items():
            code = currency.strip().upper()
            if len(code) != 3 or not code.isalpha() or code == "CHF":
                raise ValueError(f"Ungültige Währung «{currency}» (drei Buchstaben, nicht CHF)")
            if rate <= 0:
                raise ValueError(f"Kurs für {code} muss grösser als 0 sein")
            checked[code] = rate
        return checked


class ShopConfig(BaseModel):
    # The quoted unit price is the shop's price per piece (one-off costs included, to the cent), rounded to rounding_step in
    # rounding_mode. bb's rule (Tim, 30.11.2026): always the exact shop price, no rounding.
    rounding_step: float = 0.05
    rounding_mode: RoundingMode = RoundingMode.EXACT
    # The shop converts the supplier's handling fee per print position (in EUR) with this factor. bb's value is internal and lives only
    # in the local data/onlineshop/konfiguration.json (git-ignored).
    handling_factor: float = 1.0
    # The company's own rule for every handling row (shop articles and supplier articles): sales = fee × sales rate × markup, instead
    # of the shop's fee (shop articles) or the supplier's factor. None: no rule of its own. Only in the local konfiguration.json too.
    handling_markup: float | None = None
    # Today's purchase rates (CHF per unit of the currency, the rate of the supplier invoices): for the purchase prices in the P-Konfig
    # (contribution margin), the price lists and the supplier articles.
    exchange_rates: dict[str, float] = {}
    # The rates the shop used when the export was made. The shop derives the sales price of an article bought in EUR or USD from the
    # purchase price and the rate, so it re-prices these articles when the rate changes; the export keeps the old prices. With both
    # rates set, such sales prices are converted by the sales rate / export_exchange_rates (sales rate: quote_exchange_rates, else
    # exchange_rates; see pricing.sales_exchange_rate). The live shop then matches to the cent or
    # within 1 to 2 Rappen per tier, as the export only has rounded prices.
    export_exchange_rates: dict[str, float] = {}
    # Rates towards customers (CHF per unit): the PDF of a quote in that currency divides the CHF prices by it, and the shop prices its
    # articles bought in that currency with it. A currency without one uses exchange_rates. bb's values are internal and live only in
    # the local konfiguration.json.
    quote_exchange_rates: dict[str, float] = {}
    # The shop's markup on finishings bought in EUR or USD (print tiers, setup): sales = purchase × rate × markup. Finishings whose
    # export price does not follow it are fixed CHF prices and are not converted. bb's value is internal and lives only in the local
    # data/onlineshop/konfiguration.json (git-ignored).
    finishing_markup: float = 1.0
    # The shop's «Einkaufsabschlag» in percent by supplier number, for articles whose export has none: the shop takes it off the
    # article's purchase price (price − price / 100 × percent), not off print and setup. bb's values are internal and live only in the
    # local data/onlineshop/konfiguration.json (git-ignored).
    purchase_discounts: dict[str, float] = {}
    # Print techniques (code prefixes) whose setup the shop charges per print colour (one screen or cliché each) when the live shop
    # cannot say so: the live data marks them as «NumberOfColours». bb's list lives only in the local konfiguration.json.
    setup_per_colour: list[str] = []
    # Price shop articles from today's prices on the shop (see onlineshop/live.py); the export is the fallback. Kept for cache_minutes.
    live_prices: bool = True
    shop_url: str = "https://bbtrading.ch"
    live_cache_minutes: float = 60
    # The smallest total in CHF a position is quoted with when the request names no quantity (see OnlineshopController.quote_quantities).
    # The company's value lives only in the local konfiguration.json.
    minimum_position_total: float = 0
    # Whether the colours of an article add up for its price tiers, by supplier number or article number (the article's own entry wins):
    # false when each colour has the tier of its own quantity. Those not listed count as adding up, with a point to check where the
    # purchase price differs (Tim, 21.12.2026). Only in the local konfiguration.json.
    colours_counted_together: dict[str, bool] = {}
    note: str = ""


class ImportedShopFile(BaseModel):
    file_name: str
    records: int


class ShopImportResult(BaseModel):
    files: list[ImportedShopFile]
    articles: int
    variants: int
    techniques: int
    created_products: int
    updated_products: int
    kept_products: int
    removed_products: int
    warnings: list[str]


# The delivery time the shop shows for an article, in working days: the supplier's time for the quantity plus the transport (less for an
# article the supplier sends itself), what the shop adds to every order at the moment and the longest print time for the quantity.
# «default» when the PIM has no usable time and the shop's default applies. earliest and latest are the shop's range for an order of
# today (see utils/delivery_dates.py).
class ShopDeliveryTime(BaseModel):
    days: int
    article_days: int
    transport_days: int = 0
    dropshipping_days: int = 0
    extra_days: int = 0
    print_days: int = 0
    default: bool = False
    earliest: date
    latest: date
    # When the shop was read; None for a time from the export, which does not know what the shop adds at the moment.
    read_at: datetime | None = None
    # The shop shows the customer this date: read live, and not more than it has in stock.
    shown: bool = False
