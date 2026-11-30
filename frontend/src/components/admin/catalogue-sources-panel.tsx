import { useState } from "react";
import type { FunctionComponent, ReactNode } from "react";
import { LoaderCircleIcon, RefreshCwIcon, ShoppingBagIcon, TruckIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { catalogueImportService } from "@/services/catalogue-import";

interface SourceState {
    isRunning: boolean;
    summary: string | null;
    warnings: string[];
    error: string | null;
}

const IDLE: SourceState = { isRunning: false, summary: null, warnings: [], error: null };
const MAX_WARNINGS_SHOWN = 3;

const getErrorDetail = (error: unknown): string => (error instanceof Error ? error.message : String(error));

interface Props {
    onImported: () => Promise<void>;
}

// The two sources of the product catalogue: the online shop export and the supplier price lists. Each can be read again here.
export const CatalogueSourcesPanel: FunctionComponent<Props> = (props: Props) => {
    const { onImported } = props;
    const { t } = useTranslation();
    const [shop, setShop] = useState<SourceState>(IDLE);
    const [priceLists, setPriceLists] = useState<SourceState>(IDLE);
    const isBusy = shop.isRunning || priceLists.isRunning;

    const importShop = async () => {
        setShop({ ...IDLE, isRunning: true });
        try {
            const result = await catalogueImportService.importOnlineshop();
            setShop({
                ...IDLE,
                summary: t("admin.sources.shop.result", {
                    articles: result.articles,
                    created: result.created_products,
                    updated: result.updated_products,
                    removed: result.removed_products,
                }),
                warnings: result.warnings,
            });
            await onImported();
        } catch (error) {
            setShop({ ...IDLE, error: t("admin.sources.error", { detail: getErrorDetail(error) }) });
        }
    };

    const importPriceLists = async () => {
        setPriceLists({ ...IDLE, isRunning: true });
        try {
            const result = await catalogueImportService.importPriceLists();
            setPriceLists({
                ...IDLE,
                summary: t("admin.sources.priceLists.result", {
                    articles: result.article_count,
                    created: result.created_products,
                    updated: result.updated_products,
                    withoutPrice: result.articles_without_purchase_price,
                }),
                warnings: result.warnings,
            });
            await onImported();
        } catch (error) {
            setPriceLists({ ...IDLE, error: t("admin.sources.error", { detail: getErrorDetail(error) }) });
        }
    };

    return (
        <section aria-labelledby="sources-title" className="flex flex-col gap-4">
            <h2 id="sources-title" className="text-xl font-bold">
                {t("admin.sources.title")}
            </h2>
            <div className="grid gap-4 md:grid-cols-2">
                <SourceCard
                    icon={<ShoppingBagIcon />}
                    tileClassName="bg-bb-blau"
                    title={t("admin.sources.shop.title")}
                    text={t("admin.sources.shop.text")}
                    runningText={t("admin.sources.shop.running")}
                    state={shop}
                    isDisabled={isBusy}
                    onRun={() => void importShop()}
                />
                <SourceCard
                    icon={<TruckIcon />}
                    tileClassName="bg-bb-gruen"
                    title={t("admin.sources.priceLists.title")}
                    text={t("admin.sources.priceLists.text")}
                    runningText={t("admin.sources.priceLists.running")}
                    state={priceLists}
                    isDisabled={isBusy}
                    onRun={() => void importPriceLists()}
                />
            </div>
        </section>
    );
};

interface SourceCardProps {
    icon: ReactNode;
    tileClassName: string;
    title: string;
    text: string;
    runningText: string;
    state: SourceState;
    isDisabled: boolean;
    onRun: () => void;
}

const SourceCard: FunctionComponent<SourceCardProps> = (props: SourceCardProps) => {
    const { icon, tileClassName, title, text, runningText, state, isDisabled, onRun } = props;
    const { t } = useTranslation();
    const hiddenWarnings = state.warnings.length - MAX_WARNINGS_SHOWN;

    return (
        <div className="flex flex-col gap-4 rounded-lg border border-border bg-card p-5">
            <div className="flex items-start gap-4">
                <span aria-hidden="true" className={cn("flex size-11 shrink-0 items-center justify-center rounded-md text-ink [&_svg]:size-5", tileClassName)}>
                    {icon}
                </span>
                <div className="flex min-w-0 flex-col gap-1">
                    <h3 className="text-base font-bold">{title}</h3>
                    <p className="text-sm text-muted-foreground">{text}</p>
                </div>
            </div>
            <div className="flex flex-wrap items-center gap-3">
                <Button variant="outline" disabled={isDisabled} onClick={onRun}>
                    {state.isRunning ? <LoaderCircleIcon aria-hidden="true" className="animate-spin" /> : <RefreshCwIcon />}
                    {state.isRunning ? runningText : t("admin.sources.run")}
                </Button>
            </div>
            {state.summary !== null && (
                <div role="status" className="flex flex-col gap-1 rounded-md bg-bb-gruen-25 px-3 py-2 text-sm">
                    <span>{state.summary}</span>
                    {state.warnings.slice(0, MAX_WARNINGS_SHOWN).map((warning) => (
                        <span key={warning} className="text-xs text-bb-grau-dunkel">
                            {warning}
                        </span>
                    ))}
                    {hiddenWarnings > 0 && <span className="text-xs text-bb-grau-dunkel">{t("admin.sources.moreWarnings", { count: hiddenWarnings })}</span>}
                </div>
            )}
            {state.error !== null && (
                <div role="alert" className="rounded-md bg-bb-rot-25 px-3 py-2 text-sm">
                    {state.error}
                </div>
            )}
        </div>
    );
};
