import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { ExternalLink } from "lucide-react";
import { cn } from "cn";
import { formatChf, formatQuantity, Panel } from "@/components/offer/fields";
import { quoteDraftService } from "@/services/quote-draft";
import type { ShopArticleInfo, SourceCheck } from "@/services/quote-draft";
import type { LineCalculation } from "@/services/extraction";
import { useDemoMode } from "@/hooks/useDemoMode";

const IMAGE_FILE = /\.(png|jpe?g|webp|gif)$/i;
// Stored files carry the time they came in before their name (e.g. «20261221-101500_offer.pdf»).
const STORED_PREFIX = /^\d{8}-\d{6}_/;
// The key keeps the row's own reference; the reference shown is already the ERP article.
const HANDLING_KEY = /_handling$/i;

const linkClassName = "inline-flex items-center gap-1 underline underline-offset-2 [&_svg]:size-3";

const FileLink: FunctionComponent<{ href: string; label: string }> = ({ href, label }) => (
    <a href={href} target="_blank" rel="noreferrer" className={cn(linkClassName, "break-all")}>
        {label}
        <ExternalLink className="shrink-0" />
    </a>
);

// «Mit Beleg vergleichen» (Tim, 21.12.2026): the prices as the supplier's screenshot or offer shows them, with the handling marked,
// their sum next to the document's total, and the document itself right below.
export const SourceCheckPanel: FunctionComponent<{ check: SourceCheck; extractionId: string; orderQuantity: number }> = ({ check, extractionId, orderQuantity }) => {
    const { t } = useTranslation();
    if (useDemoMode()) {
        return null;
    }
    const hasHandling = check.rows.some((row) => row.handling);
    return (
        <Panel title={t("offer.sourceCheck.title")} className="text-sm leading-5">
            <p className="text-xs leading-4 text-muted-foreground">{t("offer.sourceCheck.amounts", { quantity: formatQuantity(check.quantity), currency: check.currency })}</p>
            <table className="w-full tabular-nums">
                <tbody>
                    {check.rows.map((row, index) => (
                        <tr
                            key={`${row.label}-${index}`}
                            className={cn(
                                "border-b border-border align-top",
                                row.handling && "bg-bb-gelb-25 font-semibold shadow-[-6px_0_0_var(--color-bb-gelb-25),6px_0_0_var(--color-bb-gelb-25)]",
                            )}
                        >
                            <td className="py-1.5 pr-3 break-words">
                                {row.label}
                                {row.price_per_piece !== null && (
                                    <div className="text-xs leading-4 font-normal text-muted-foreground">
                                        {t("offer.sourceCheck.perPiece", { price: String(row.price_per_piece), quantity: formatQuantity(check.quantity) })}
                                    </div>
                                )}
                            </td>
                            <td className="py-1.5 text-right whitespace-nowrap">{formatChf(row.amount)}</td>
                        </tr>
                    ))}
                    <tr className="font-semibold">
                        <td className="pt-2 pr-3">{t("offer.sourceCheck.sum")}</td>
                        <td className="pt-2 text-right whitespace-nowrap">{formatChf(check.total)}</td>
                    </tr>
                    {check.document_total !== null && (
                        <tr className="font-semibold">
                            <td className="pt-1 pr-3">{t("offer.sourceCheck.documentTotal")}</td>
                            <td className="pt-1 text-right whitespace-nowrap">{formatChf(check.document_total)}</td>
                        </tr>
                    )}
                </tbody>
            </table>
            {check.matches !== null && (
                <p className={cn("rounded-md px-3 py-2 text-xs leading-4 font-semibold", check.matches ? "bg-bb-gruen" : "bg-bb-rot")}>
                    {t(check.matches ? "offer.sourceCheck.matches" : "offer.sourceCheck.differs")}
                </p>
            )}
            {!hasHandling && <p className="rounded-md bg-bb-gelb-25 px-3 py-2 text-xs leading-4">{t("offer.sourceCheck.noHandling")}</p>}
            {check.other_quantity && (
                <p className="rounded-md bg-bb-lachs px-3 py-2 text-xs leading-4 font-semibold">
                    {t("offer.sourceCheck.otherQuantity", { quantity: formatQuantity(check.quantity), order: formatQuantity(orderQuantity) })}
                </p>
            )}
            {check.files.map((file) => {
                const url = quoteDraftService.supplierFileUrl(extractionId, file);
                const name = file.replace(STORED_PREFIX, "");
                return IMAGE_FILE.test(file) ? (
                    <a key={file} href={url} target="_blank" rel="noreferrer" title={t("offer.sourceCheck.open", { name })}>
                        <img src={url} alt={name} className="w-full rounded border border-border" />
                    </a>
                ) : (
                    <FileLink key={file} href={url} label={name} />
                );
            })}
            {check.url !== "" && <FileLink href={check.url} label={t("offer.sourceCheck.page")} />}
        </Panel>
    );
};

// The handling of a shop article as the shop charges it, with the way to the article's page there.
export const ShopHandlingPanel: FunctionComponent<{ article: ShopArticleInfo; calculation: LineCalculation; hasFinishing: boolean }> = ({ article, calculation, hasFinishing }) => {
    const { t } = useTranslation();
    const isDemo = useDemoMode();
    const rows = calculation.components.filter((component) => HANDLING_KEY.test(component.key));
    if (isDemo || (rows.length === 0 && !hasFinishing)) {
        return null;
    }
    return (
        <Panel title={t("offer.sourceCheck.shopTitle")} className="text-sm leading-5">
            {rows.map((row) => (
                <div key={row.key} className="flex flex-col gap-0.5">
                    <div className="flex justify-between gap-3 font-semibold">
                        <span className="break-words">{row.label}</span>
                        <span className="whitespace-nowrap tabular-nums">CHF {formatChf(row.sales_price_per_unit * calculation.quantity)}</span>
                    </div>
                    {row.note !== "" && <p className="text-xs leading-4 text-muted-foreground">{row.note}</p>}
                </div>
            ))}
            {rows.length === 0 && <p>{t("offer.sourceCheck.shopNone")}</p>}
            {article.shop_url !== "" && <FileLink href={article.shop_url} label={t("offer.sourceCheck.shopPage")} />}
        </Panel>
    );
};
