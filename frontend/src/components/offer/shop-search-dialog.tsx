import { useEffect, useState } from "react";
import type { FormEvent, FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle, Search } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ActionButton, formatChf, formatQuantity } from "@/components/offer/fields";
import { quoteDraftService } from "@/services/quote-draft";
import type { ShopSearchResult } from "@/services/quote-draft";

const RESULT_LIMIT = 12;

interface Props {
    title: string;
    initialQuery?: string;
    initialQuantity: number;
    // A free position without an article; left out where only an article fits (e.g. changing the article of a position).
    onPickFree?: () => void;
    onPick: (result: ShopSearchResult, quantity: number) => void;
    onClose: () => void;
}

// Search in the online shop by words or article number, with the shop price for the quantity (without finishing).
export const ShopSearchDialog: FunctionComponent<Props> = ({ title, initialQuery = "", initialQuantity, onPickFree, onPick, onClose }) => {
    const { t } = useTranslation();
    const [query, setQuery] = useState(initialQuery);
    const [quantity, setQuantity] = useState(String(initialQuantity));
    const [results, setResults] = useState<ShopSearchResult[] | null>(null);
    const [isSearching, setIsSearching] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const quantityNumber = Math.max(Number(quantity.replace(",", ".")) || 0, 0);

    const search = async () => {
        if (query.trim() === "") {
            return;
        }
        setIsSearching(true);
        setError(null);
        try {
            setResults(await quoteDraftService.searchShop(query.trim(), quantityNumber, RESULT_LIMIT));
        } catch (searchError) {
            setError(searchError instanceof Error ? searchError.message : String(searchError));
        } finally {
            setIsSearching(false);
        }
    };

    useEffect(() => {
        if (initialQuery.trim() !== "") {
            void search();
        }
        // Searches once for a given start text; later searches run from the form.
    }, []);

    const onSubmit = (event: FormEvent) => {
        event.preventDefault();
        void search();
    };

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
            <DialogContent className="flex max-h-[85vh] flex-col gap-4 sm:max-w-[720px]">
                <div className="flex flex-col gap-1">
                    <DialogTitle>{title}</DialogTitle>
                    <DialogDescription>{t("offer.search.description")}</DialogDescription>
                </div>
                <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-2">
                    <label className="flex min-w-[14rem] flex-1 flex-col gap-1">
                        <span className="text-xs text-muted-foreground">{t("offer.search.query")}</span>
                        <input
                            autoFocus
                            value={query}
                            onChange={(event) => setQuery(event.target.value)}
                            placeholder={t("offer.search.queryPlaceholder")}
                            className="rounded-md border border-input px-2.5 py-1.5 text-sm outline-none focus:border-ink"
                        />
                    </label>
                    <label className="flex w-24 flex-col gap-1">
                        <span className="text-xs text-muted-foreground">{t("offer.search.quantity")}</span>
                        <input
                            inputMode="decimal"
                            value={quantity}
                            onChange={(event) => setQuantity(event.target.value)}
                            className="rounded-md border border-input px-2.5 py-1.5 text-right text-sm outline-none focus:border-ink"
                        />
                    </label>
                    <ActionButton type="submit" variant="primary" disabled={isSearching || query.trim() === ""}>
                        {isSearching ? <LoaderCircle className="animate-spin" /> : <Search />}
                        {t("offer.search.search")}
                    </ActionButton>
                </form>
                {error !== null && <p className="text-sm text-destructive">{error}</p>}
                <div className="-mx-1 flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto px-1">
                    {results !== null && results.length === 0 && <p className="text-sm text-muted-foreground">{t("offer.search.noResults")}</p>}
                    {results?.map((result) => {
                        const belowMinimum = result.min_quantity !== null && quantityNumber > 0 && quantityNumber < result.min_quantity;
                        return (
                            <button
                                key={result.product_reference}
                                type="button"
                                onClick={() => onPick(result, quantityNumber > 0 ? quantityNumber : (result.min_quantity ?? 1))}
                                className="flex cursor-pointer items-start gap-3 rounded-md border border-border px-3 py-2 text-left hover:border-ink"
                            >
                                <span className="min-w-0 flex-1">
                                    <span className="block text-sm font-medium">{result.name}</span>
                                    <span className="block text-xs text-muted-foreground">
                                        {result.product_reference}
                                        {result.categories.length > 0 && ` · ${result.categories.slice(0, 2).join(", ")}`}
                                        {result.colours.length > 0 && ` · ${t("offer.search.colours", { count: result.colours.length })}`}
                                        {` · ${result.reason}`}
                                    </span>
                                    {belowMinimum && (
                                        <span className="mt-1 inline-block rounded bg-bb-gelb-50 px-1.5 text-xs">
                                            {t("offer.search.belowMinimum", { quantity: formatQuantity(result.min_quantity ?? 0) })}
                                        </span>
                                    )}
                                </span>
                                <span className="shrink-0 text-right">
                                    <span className="block text-sm font-semibold tabular-nums">{result.price !== null ? formatChf(result.price) : "–"}</span>
                                    <span className="block text-[0.7rem] text-muted-foreground">{t("offer.search.perUnit")}</span>
                                </span>
                            </button>
                        );
                    })}
                </div>
                {onPickFree !== undefined && (
                    <div className="flex items-center justify-between gap-3 border-t border-border pt-3">
                        <span className="text-xs text-muted-foreground">{t("offer.search.freeHint")}</span>
                        <ActionButton onClick={onPickFree}>{t("offer.search.free")}</ActionButton>
                    </div>
                )}
            </DialogContent>
        </Dialog>
    );
};
