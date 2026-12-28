import { useMemo, useState } from "react";
import type { FunctionComponent } from "react";
import { PlusIcon, SearchIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { AdminSection } from "@/components/admin/admin-section";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatUnitPrice } from "@/lib/products";
import { cn } from "@/lib/utils";
import type { Product } from "@/services/product";

// The catalogue has thousands of articles; the table shows the first ones that match the search.
const MAX_ROWS = 100;
const NUMBER_FORMAT = new Intl.NumberFormat("de-CH");
const COLUMNS_CLASS_NAME = "grid grid-cols-[minmax(200px,1fr)_80px_110px_120px] gap-x-4";

interface Props {
    products: Product[];
    onSelectProduct: (productId: Product["id"]) => void;
    onAddProduct: () => void;
}

export const ProductsTable: FunctionComponent<Props> = (props: Props) => {
    const { products, onSelectProduct, onAddProduct } = props;
    const { t } = useTranslation();
    const [query, setQuery] = useState("");

    const matchingProducts = useMemo(() => {
        const words = query
            .toLowerCase()
            .split(/\s+/)
            .filter((word) => word !== "");
        if (words.length === 0) {
            return products;
        }
        return products.filter((product) => {
            const text = `${product.product_reference} ${product.description}`.toLowerCase();
            return words.every((word) => text.includes(word));
        });
    }, [products, query]);
    const shownProducts = matchingProducts.slice(0, MAX_ROWS);

    return (
        <AdminSection
            id="products-title"
            title={t("admin.products.title")}
            text={t("admin.products.count", { count: products.length, total: NUMBER_FORMAT.format(products.length) })}
            actions={
                <Button variant="outline" size="sm" onClick={onAddProduct}>
                    <PlusIcon />
                    {t("admin.products.add")}
                </Button>
            }
        >
            {products.length > 0 && (
                <div className="flex flex-wrap items-center gap-3">
                    <div className="relative max-w-md flex-1">
                        <SearchIcon aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
                        <Input
                            type="search"
                            value={query}
                            onChange={(event) => setQuery(event.target.value)}
                            placeholder={t("admin.products.searchPlaceholder")}
                            aria-label={t("admin.products.searchPlaceholder")}
                            className="pl-9"
                        />
                    </div>
                    <span className="text-sm text-muted-foreground">
                        {matchingProducts.length > MAX_ROWS
                            ? t("admin.products.shownOf", { shown: MAX_ROWS, total: NUMBER_FORMAT.format(matchingProducts.length) })
                            : t("admin.products.matches", { count: matchingProducts.length, total: NUMBER_FORMAT.format(matchingProducts.length) })}
                    </span>
                </div>
            )}
            {products.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("admin.products.empty")}</p>
            ) : (
                <div className="overflow-x-auto">
                    <div className="min-w-[560px]">
                        <div aria-hidden="true" className={cn(COLUMNS_CLASS_NAME, "pb-2 text-xs leading-4 text-muted-foreground")}>
                            <span>{t("admin.products.columns.product")}</span>
                            <span>{t("admin.products.columns.unit")}</span>
                            <span className="text-right">{t("admin.products.columns.unitPrice")}</span>
                            <span className="text-right">{t("admin.products.columns.spec")}</span>
                        </div>
                        {shownProducts.map((product) => (
                            <button
                                key={product.id}
                                type="button"
                                onClick={() => onSelectProduct(product.id)}
                                className={cn(
                                    COLUMNS_CLASS_NAME,
                                    "w-full cursor-pointer items-start border-t border-border py-3 text-left leading-5 hover:bg-bb-blau-25/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary",
                                )}
                            >
                                <span className="flex min-w-0 flex-col">
                                    <span className="text-sm font-semibold break-all">{product.product_reference}</span>
                                    <span className="text-sm break-words text-muted-foreground">
                                        {product.description
                                            .split("\n")
                                            .filter((line) => line.trim() !== "")
                                            .join(" · ")}
                                    </span>
                                </span>
                                <span className="text-sm">{product.unit === "" ? t("admin.products.emptyValue") : product.unit}</span>
                                <span className="text-right text-sm tabular-nums">
                                    {product.unit_price === null ? <Badge variant="warning">{t("admin.products.noPrice")}</Badge> : formatUnitPrice(product.unit_price)}
                                </span>
                                <span className="text-right text-sm text-muted-foreground">{t("admin.products.specCount", { count: Object.keys(product.spec).length })}</span>
                            </button>
                        ))}
                    </div>
                </div>
            )}
        </AdminSection>
    );
};
