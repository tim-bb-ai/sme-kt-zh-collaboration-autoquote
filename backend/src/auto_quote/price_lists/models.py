from enum import StrEnum

from pydantic import BaseModel


# Supplier price lists hold purchase prices (EK), so everything here stays in the git-ignored data folder and never goes to the model.
# Amounts are in the currency of the price list; the exchange rate of the supplier converts them to CHF.


class PriceKind(StrEnum):
    # Our purchase price as it is.
    NET = "net"
    # A list price; our purchase price is the list price less the supplier discount.
    GROSS = "gross"


class PriceBasisSource(StrEnum):
    FILE_NAME = "file_name"
    DOCUMENT = "document"
    # A list price whose discount neither the file name nor the document gives: the supplier's Grundrabatt from bb's list.
    SUPPLIER_DISCOUNT = "supplier_discount"


class PriceBasis(BaseModel):
    """How the prices of one price list become our purchase price. The file name always wins over hints in the document; when both
    leave the discount on list prices open, the supplier's Grundrabatt counts."""

    kind: PriceKind
    # Only for gross prices; None when neither the file name, the document nor the Grundrabatt list says it: purchase price unknown.
    discount_percent: float | None = None
    source: PriceBasisSource
    # The words the basis was read from, e.g. "brutto -34%", to show where a purchase price comes from.
    hint: str

    @property
    def is_known(self) -> bool:
        return self.kind == PriceKind.NET or self.discount_percent is not None


class FinishingOption(BaseModel):
    """A finishing the supplier offers (e.g. pad printing in one colour), priced per printed side plus one-off costs per order."""

    id: str
    label: str
    price_per_side: float
    # Lower price per side from this quantity on (e.g. "> 2'000 St."); None if there is no such tier.
    tier_quantity: float | None = None
    tier_price_per_side: float | None = None
    # One-off costs per order and logo, e.g. {"Stempelkosten": 50, "Einrichtungskosten": 50}; spread over the quantity.
    setup_costs: dict[str, float] = {}
    note: str = ""


class CustomerDiscountTier(BaseModel):
    # bb-Rabatt: discount granted to the customer on the article from this quantity on.
    from_quantity: float
    percent: float


class SupplierConfig(BaseModel):
    """Read from lieferant.json in the supplier's folder, next to its price lists. Holds what the price lists do not say."""

    supplier_number: str
    supplier_name: str
    # Brand printed in the article title, e.g. "Victorinox" for «Victorinox Taschenmesser».
    brand: str
    # Product type per price list, by a part of its file name, e.g. {"Taschenmesser": "Taschenmesser"}; the first match wins.
    product_types: dict[str, str] = {}
    # CHF per unit of the list currency; CHF itself is always 1.
    exchange_rates: dict[str, float] = {}
    # Supplier factors (LF) of the ERP: price = EK × exchange rate × LF, for every component.
    article_factor: float
    finishing_factor: float
    setup_factor: float
    customer_discounts: list[CustomerDiscountTier] = []
    finishings: list[FinishingOption] = []
    # Our own article numbers for supplier articles already in the ERP, e.g. {"<supplier article>": "<our article>"}.
    bb_article_numbers: dict[str, str] = {}
    # Values not yet confirmed by purchasing; shown in the calculation so nobody mistakes them for final.
    provisional_note: str = ""


class SupplierArticle(BaseModel):
    supplier_number: str
    article_number: str
    name: str
    currency: str
    # As printed in the price list.
    list_price: float
    # Our purchase price (EK) in the list currency; None when the price basis is unknown.
    purchase_price: float | None
    basis: PriceBasis | None
    source_file: str
    origin: str = ""


class CatalogueEntry(BaseModel):
    """One catalogue product made from one or more articles of a price list (e.g. the colours of a pocket knife)."""

    product_reference: str
    supplier_number: str
    # The article the price is taken from, and all article numbers of the group by colour.
    main_article_number: str
    article_numbers: dict[str, str]


class PriceListData(BaseModel):
    suppliers: dict[str, SupplierConfig] = {}
    articles: list[SupplierArticle] = []
    # Keyed by the normalised product reference of the catalogue.
    catalogue: dict[str, CatalogueEntry] = {}


class ImportedFile(BaseModel):
    supplier: str
    file_name: str
    article_count: int
    basis: PriceBasis | None
    currency: str


class PriceListImportResult(BaseModel):
    files: list[ImportedFile]
    article_count: int
    articles_without_purchase_price: int
    created_products: int
    updated_products: int
    kept_products: int
    warnings: list[str]
