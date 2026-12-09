import json
from collections.abc import Callable
from pathlib import Path

from loguru import logger

from auto_quote.controllers.supplier_discounts import SupplierDiscounts
from auto_quote.errors import ConfigurationFileError
from auto_quote.models.product import Product, ProductDatabase, ProductInput
from auto_quote.models.quote_calculation import CalculatedComponent
from auto_quote.onlineshop.search import ShopSearchResult
from auto_quote.price_lists.calculation import (
    build_article_components,
    calculate_components,
    purchase_price_from_list,
    sales_price,
)
from auto_quote.price_lists.catalogue import build_catalogue_products, catalogue_key, is_price_list_product
from auto_quote.price_lists.models import (
    FinishingOption,
    ImportedFile,
    PriceBasis,
    PriceBasisSource,
    PriceKind,
    PriceListData,
    PriceListImportResult,
    SupplierArticle,
    SupplierConfig,
)
from auto_quote.price_lists.price_basis import detect_currency, detect_price_basis
from auto_quote.price_lists.readers import read_price_list
from auto_quote.utils.product_selection import text_words


SUPPLIER_CONFIG_FILE = "lieferant.json"
DEFAULT_CURRENCY = "CHF"
MODEL_SPEC = "Modell"


# «Victorinox Taschenmesser Bantam Alox»: the title of the article text with its model.
def _search_name(product: Product) -> str:
    title = product.description.splitlines()[0].strip() if product.description.strip() else product.product_reference
    model = product.spec.get(MODEL_SPEC, "").strip()
    return f"{title} {model}" if model and model.casefold() not in title.casefold() else title


class PriceListController:
    """Turns the supplier price lists into the product catalogue and prices quote lines from them.

    The source folder has one folder per supplier, with its price lists (Excel or PDF) and a lieferant.json with what the lists do not
    say (supplier number, factors, finishing prices). Our purchase price (EK) of every article is the net price of the list, or its list
    price less the discount named in the file name or, failing that, in the document or, failing both, the supplier's Grundrabatt from
    bb's list. Purchase prices are kept in the data file only; the catalogue gets the sales prices, so they never reach the model."""

    def __init__(
        self,
        product_database: ProductDatabase,
        source_folder: Path | None,
        data_file: Path,
        # The CFO's rates (CHF per unit), kept in the online shop configuration and editable in the admin; they win over a rate in
        # the supplier's lieferant.json.
        exchange_rates: Callable[[], dict[str, float]] | None = None,
        # bb's Grundrabatt per supplier (enventa export, local): the discount on list prices when a price list does not name it.
        supplier_discounts: SupplierDiscounts | None = None,
    ):
        self.product_database = product_database
        self.source_folder = source_folder
        self.data_file = data_file
        self.exchange_rates = exchange_rates
        self.supplier_discounts = supplier_discounts
        self._data: PriceListData | None = None
        self._data_mtime: float | None = None

    async def import_price_lists(self) -> PriceListImportResult:
        if self.source_folder is None or not self.source_folder.is_dir():
            raise ConfigurationFileError(f"Price list folder not found: {self.source_folder} (set PRICE_LISTS_FOLDER)")
        data = PriceListData()
        files: list[ImportedFile] = []
        warnings: list[str] = []
        catalogue_products = []
        for supplier_folder in sorted(path for path in self.source_folder.iterdir() if path.is_dir()):
            config_file = supplier_folder / SUPPLIER_CONFIG_FILE
            if not config_file.is_file():
                warnings.append(f"{supplier_folder.name}: keine {SUPPLIER_CONFIG_FILE}, Ordner übersprungen")
                continue
            supplier = SupplierConfig.model_validate_json(config_file.read_text(encoding="utf-8"))
            data.suppliers[supplier.supplier_number] = supplier
            articles = self._read_supplier_articles(supplier_folder, supplier, files, warnings)
            data.articles.extend(articles)
            for file_name in dict.fromkeys(article.source_file for article in articles):
                catalogue_products.extend(build_catalogue_products([a for a in articles if a.source_file == file_name], supplier))

        created, updated, kept = await self._update_catalogue(catalogue_products, data)
        self._save(data)
        return PriceListImportResult(
            files=files,
            article_count=len(data.articles),
            articles_without_purchase_price=sum(1 for article in data.articles if article.purchase_price is None),
            created_products=created,
            updated_products=updated,
            kept_products=kept,
            warnings=warnings,
        )

    def get_data(self) -> PriceListData:
        if not self.data_file.is_file():
            return PriceListData()
        mtime = self.data_file.stat().st_mtime
        if self._data is None or self._data_mtime != mtime:
            self._data = PriceListData.model_validate_json(self.data_file.read_text(encoding="utf-8"))
            self._data_mtime = mtime
        return self._data

    def is_priced_from_list(self, product: Product) -> bool:
        return is_price_list_product(product.spec) and catalogue_key(product.product_reference) in self.get_data().catalogue

    def finishings_for(self, product_reference: str) -> list[FinishingOption]:
        data = self.get_data()
        entry = data.catalogue.get(catalogue_key(product_reference))
        supplier = data.suppliers.get(entry.supplier_number) if entry is not None else None
        return supplier.finishings if supplier is not None else []

    def all_finishings(self) -> dict[str, list[FinishingOption]]:
        return {supplier.supplier_name: supplier.finishings for supplier in self.get_data().suppliers.values() if supplier.finishings}

    def calculate(
        self, product_reference: str, quantity: float, finishing_id: str, finishing_sides: int
    ) -> list[CalculatedComponent] | None:
        data = self.get_data()
        entry = data.catalogue.get(catalogue_key(product_reference))
        if entry is None:
            return None
        supplier = data.suppliers.get(entry.supplier_number)
        article = next(
            (a for a in data.articles if a.supplier_number == entry.supplier_number and a.article_number == entry.main_article_number), None
        )
        if supplier is None or article is None:
            return None
        finishing = next((option for option in supplier.finishings if option.id == finishing_id), None)
        if self.exchange_rates is not None:
            supplier = supplier.model_copy(update={"exchange_rates": {**supplier.exchange_rates, **self.exchange_rates()}})
        components = build_article_components(entry, article, supplier, quantity, finishing, finishing_sides)
        return calculate_components(components, quantity) if components is not None else None

    def price(self, product_reference: str, quantity: float, finishing_id: str, finishing_sides: int) -> float | None:
        components = self.calculate(product_reference, quantity, finishing_id, finishing_sides)
        return sales_price(components) if components is not None else None

    # Price list articles matching the words or the article number, best first, with the price for the quantity (for the source switch
    # «Preisliste» of a position). Shop articles from the same supplier are left out: the shop prices them.
    async def search(
        self, query: str, quantity: float, limit: int, exclude: Callable[[Product], bool] | None = None
    ) -> list[ShopSearchResult]:
        data = self.get_data()
        wanted = text_words(query)
        number = query.strip().casefold()
        if not wanted and not number:
            return []
        scored: list[tuple[float, Product]] = []
        for product in await self.product_database.get_products():
            if not self.is_priced_from_list(product) or (exclude is not None and exclude(product)):
                continue
            words = text_words(f"{product.product_reference} {product.description} {product.spec.get(MODEL_SPEC, '')}")
            score = len(wanted & words) / len(wanted) if wanted else 0.0
            if number and number in product.product_reference.casefold():
                score += 1
            if score > 0:
                scored.append((score, product))
        scored.sort(key=lambda item: (-item[0], len(_search_name(item[1])), item[1].product_reference))
        results = []
        for score, product in scored[:limit]:
            entry = data.catalogue.get(catalogue_key(product.product_reference))
            supplier = data.suppliers.get(entry.supplier_number) if entry is not None else None
            results.append(
                ShopSearchResult(
                    product_reference=product.product_reference,
                    name=_search_name(product),
                    categories=[supplier.supplier_name] if supplier is not None else [],
                    colours=sorted(entry.article_numbers) if entry is not None and len(entry.article_numbers) > 1 else [],
                    min_quantity=None,
                    price=self.price(product.product_reference, quantity, "", 0),
                    reason="Artikelnummer" if number in product.product_reference.casefold() else f"{round(score * 100)} % der Suchwörter",
                )
            )
        return results

    def provisional_note(self, product_reference: str) -> str:
        data = self.get_data()
        entry = data.catalogue.get(catalogue_key(product_reference))
        supplier = data.suppliers.get(entry.supplier_number) if entry is not None else None
        return supplier.provisional_note if supplier is not None else ""

    # A price list of list prices that names no discount (file name and document) takes the supplier's Grundrabatt (Tim, 09.12.2026).
    def _with_supplier_discount(self, basis: PriceBasis | None, supplier: SupplierConfig) -> PriceBasis | None:
        if basis is None or basis.kind != PriceKind.GROSS or basis.discount_percent is not None or self.supplier_discounts is None:
            return basis
        discount = self.supplier_discounts.for_supplier(supplier.supplier_number)
        if discount is None:
            return basis
        return PriceBasis(
            kind=PriceKind.GROSS,
            discount_percent=discount,
            source=PriceBasisSource.SUPPLIER_DISCOUNT,
            hint=f"{basis.hint}, Grundrabatt Lieferant {discount:g} %",
        )

    def _read_supplier_articles(
        self, folder: Path, supplier: SupplierConfig, files: list[ImportedFile], warnings: list[str]
    ) -> list[SupplierArticle]:
        articles: dict[str, SupplierArticle] = {}
        for path in sorted(folder.iterdir()):
            if not path.is_file() or path.name == SUPPLIER_CONFIG_FILE:
                continue
            try:
                content = read_price_list(path)
            except Exception as e:
                logger.warning(f"Skipping price list {path}: {e}")
                warnings.append(f"{folder.name}/{path.name}: nicht lesbar ({e})")
                continue
            if content is None:
                continue
            basis = self._with_supplier_discount(detect_price_basis(path.name, content.document_text), supplier)
            currency = detect_currency(path.name, content.document_text) or DEFAULT_CURRENCY
            files.append(
                ImportedFile(supplier=folder.name, file_name=path.name, article_count=len(content.articles), basis=basis, currency=currency)
            )
            if not content.articles:
                warnings.append(f"{folder.name}/{path.name}: keine Artikel gefunden")
            if basis is None or not basis.is_known:
                warnings.append(
                    f"{folder.name}/{path.name}: Einkaufspreis nicht bestimmbar (kein Rabatt oder «netto» im Dateinamen oder im Dokument, "
                    "kein Grundrabatt des Lieferanten)"
                )
            for raw in content.articles:
                purchase_price = None
                if basis is not None and basis.kind == PriceKind.NET:
                    purchase_price = raw.net_price or raw.list_price
                elif basis is not None and basis.discount_percent is not None and raw.list_price is not None:
                    purchase_price = purchase_price_from_list(raw.list_price, basis.discount_percent)
                article = SupplierArticle(
                    supplier_number=supplier.supplier_number,
                    article_number=raw.article_number,
                    name=raw.name,
                    currency=currency,
                    list_price=raw.list_price or raw.net_price or 0.0,
                    purchase_price=purchase_price,
                    basis=basis,
                    source_file=path.name,
                    origin=raw.origin,
                )
                # An article in several lists of the supplier is taken from the list that gives our purchase price, else the first.
                existing = articles.get(raw.article_number)
                if existing is None or (existing.purchase_price is None and purchase_price is not None):
                    articles[raw.article_number] = article
        return list(articles.values())

    # Products entered by hand (without the price list source) are never changed: e.g. an article with a price agreed in the ERP.
    async def _update_catalogue(self, catalogue_products: list, data: PriceListData) -> tuple[int, int, int]:
        existing = {catalogue_key(product.product_reference): product for product in await self.product_database.get_products()}
        created = updated = kept = 0
        seen = set()
        for catalogue_product in catalogue_products:
            key = catalogue_key(catalogue_product.product_reference)
            if key in seen:
                continue
            seen.add(key)
            data.catalogue[key] = catalogue_product.entry
            product_input = ProductInput.model_validate(catalogue_product.model_dump(exclude={"entry"}))
            product = existing.get(key)
            if product is None:
                await self.product_database.create_product(product_input)
                created += 1
            elif is_price_list_product(product.spec):
                await self.product_database.update_product(product.id, product_input)
                updated += 1
            else:
                kept += 1
        # Products of an earlier import whose articles are no longer in any list are removed.
        removed = [product.id for key, product in existing.items() if is_price_list_product(product.spec) and key not in seen]
        if removed:
            await self.product_database.delete_products(removed)
        return created, updated, kept

    def _save(self, data: PriceListData) -> None:
        self.data_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.data_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(data.model_dump(mode="json"), ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(self.data_file)
