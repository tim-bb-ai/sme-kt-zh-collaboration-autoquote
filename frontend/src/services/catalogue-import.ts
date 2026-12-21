import { ApiClient } from "@/services/api";

// What an import read and how it changed the product catalogue. The counts are the ones the backend reports.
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

class CatalogueImportService extends ApiClient {
    // Reads the newest online shop export (takes about a minute).
    importOnlineshop(): Promise<ShopImportResult> {
        return this.post<ShopImportResult>("/onlineshop/import");
    }
}

export const catalogueImportService = new CatalogueImportService();
