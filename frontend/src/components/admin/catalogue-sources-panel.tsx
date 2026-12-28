import { useState } from "react";
import type { FunctionComponent } from "react";
import { LoaderCircleIcon, RefreshCwIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { AdminSection } from "@/components/admin/admin-section";
import { Button } from "@/components/ui/button";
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

// The source of the product catalogue, the online shop export, can be read again here. Supplier price lists are no source for now
// (Tim, 21.12.2026).
export const CatalogueSourcesPanel: FunctionComponent<Props> = (props: Props) => {
    const { onImported } = props;
    const { t } = useTranslation();
    const [shop, setShop] = useState<SourceState>(IDLE);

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

    const hiddenWarnings = shop.warnings.length - MAX_WARNINGS_SHOWN;

    return (
        <AdminSection
            id="sources-title"
            title={t("admin.sources.shop.title")}
            text={t("admin.sources.shop.text")}
            actions={
                <Button variant="outline" disabled={shop.isRunning} onClick={() => void importShop()}>
                    {shop.isRunning ? <LoaderCircleIcon aria-hidden="true" className="animate-spin" /> : <RefreshCwIcon />}
                    {shop.isRunning ? t("admin.sources.shop.running") : t("admin.sources.run")}
                </Button>
            }
        >
            {shop.summary !== null && (
                <div role="status" className="flex flex-col gap-1 rounded-md bg-bb-gruen-25 px-3 py-2 text-sm leading-5">
                    <span>{shop.summary}</span>
                    {shop.warnings.slice(0, MAX_WARNINGS_SHOWN).map((warning) => (
                        <span key={warning} className="text-xs leading-4 text-bb-grau-dunkel">
                            {warning}
                        </span>
                    ))}
                    {hiddenWarnings > 0 && <span className="text-xs leading-4 text-bb-grau-dunkel">{t("admin.sources.moreWarnings", { count: hiddenWarnings })}</span>}
                </div>
            )}
            {shop.error !== null && (
                <div role="alert" className="rounded-md bg-bb-rot-25 px-3 py-2 text-sm leading-5">
                    {shop.error}
                </div>
            )}
        </AdminSection>
    );
};
