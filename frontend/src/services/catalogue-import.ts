import { ApiClient } from "@/services/api";

// What an import read and how it changed the product catalogue. Both imports answer with the counts the backend reports.
export interface ShopImportResult {
    articles: number;
    variants: number;
    techniques: number;
    created_products: number;
    updated_products: number;
    kept_products: number;
    removed_products: number;
    warnings: string[];
}

export interface PriceListImportResult {
    article_count: number;
    articles_without_purchase_price: number;
    created_products: number;
    updated_products: number;
    kept_products: number;
    warnings: string[];
}

class CatalogueImportService extends ApiClient {
    // Reads the newest online shop export (takes about a minute).
    importOnlineshop(): Promise<ShopImportResult> {
        return this.post<ShopImportResult>("/onlineshop/import");
    }

    // Reads all supplier price lists again.
    importPriceLists(): Promise<PriceListImportResult> {
        return this.post<PriceListImportResult>("/price-lists/import");
    }
}

export const catalogueImportService = new CatalogueImportService();
