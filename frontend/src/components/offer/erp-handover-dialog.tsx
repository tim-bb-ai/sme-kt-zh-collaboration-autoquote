import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle, TriangleAlert } from "lucide-react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { formatChf, marginClassName } from "@/components/offer/fields";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { quoteDraftService } from "@/services/quote-draft";
import type { HandoverCheck, HandoverPositionCheck } from "@/services/quote-draft";
import { useShownMargins } from "@/hooks/useDemoMode";

interface Props {
    workspace: QuoteWorkspace;
    onClose: () => void;
}

// "Ins enventa übernehmen": checks the quote first (customer number, VK, prices, margin of the total), shows what is missing, a total
// below the minimum margin or lines without a price, and writes the handover package for the RPA robot only after the salesperson
// confirms (Bauplan Etappe 7; lines without a price need a confirmation, no block; the minimum margin is for the total only: Tim,
// 02.12.2026).
export const ErpHandoverDialog: FunctionComponent<Props> = ({ workspace, onClose }) => {
    const { t } = useTranslation();
    const { extraction, draft } = workspace;
    const [check, setCheck] = useState<HandoverCheck | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [isSending, setIsSending] = useState(false);

    useEffect(() => {
        if (extraction === null) {
            return;
        }
        quoteDraftService
            .checkHandover(extraction.id)
            .then(setCheck)
            .catch((error: unknown) => setLoadError(error instanceof Error ? error.message : String(error)));
    }, [extraction]);

    const shown = useShownMargins();
    const isBlocked = check !== null && check.blocking.length > 0;
    const hasLowMargin = check !== null && check.low_margin;
    // Vorzeigemodus: the made-up total margin of the total bar, also here.
    const totalMargin = shown.percent(check?.total_margin_percent ?? null, `${workspace.draft?.number ?? ""}|total`);
    const hasWithoutPrice = check !== null && check.without_price.length > 0;

    const confirm = async () => {
        setIsSending(true);
        const isDone = await workspace.handOver({ confirm_low_margin: hasLowMargin, confirm_without_price: hasWithoutPrice });
        setIsSending(false);
        if (isDone) {
            onClose();
        }
    };

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
            <DialogContent className="sm:max-w-[560px]">
                <div className="flex flex-col gap-1.5">
                    <DialogTitle>{t("offer.erp.title")}</DialogTitle>
                    <DialogDescription>
                        {draft !== null && t("offer.erp.summary", { number: draft.number || "–", count: draft.positions.length, total: formatChf(draft.total) })}
                    </DialogDescription>
                </div>

                {check === null && loadError === null && (
                    <div className="flex items-center gap-2 text-sm text-muted-foreground">
                        <LoaderCircle className="size-4 animate-spin" />
                        {t("offer.erp.checking")}
                    </div>
                )}
                {loadError !== null && <div className="rounded-md bg-bb-rot-25 px-3 py-2 text-sm">{t("offer.error", { message: loadError })}</div>}

                {check !== null && (
                    <div className="flex flex-col gap-3 text-sm leading-5">
                        {isBlocked && (
                            <div className="rounded-md bg-bb-rot-25 px-3 py-2">
                                <div className="font-semibold">{t("offer.erp.blocked")}</div>
                                <ul className="mt-1 list-disc pl-5">
                                    {check.blocking.map((reason) => (
                                        <li key={reason}>{reason}</li>
                                    ))}
                                </ul>
                            </div>
                        )}
                        {hasLowMargin && (
                            <div className="rounded-md bg-bb-lachs-25 px-3 py-2">
                                <div className="flex items-start gap-2 font-semibold">
                                    <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                                    {t("offer.erp.lowMargin", { margin: totalMargin?.toFixed(1), percent: check.min_margin_percent })}
                                </div>
                            </div>
                        )}
                        {hasWithoutPrice && (
                            <div className="rounded-md bg-bb-lachs-25 px-3 py-2">
                                <div className="flex items-start gap-2 font-semibold">
                                    <TriangleAlert className="mt-0.5 size-4 shrink-0" />
                                    {t("offer.erp.withoutPrice", { count: check.without_price.length })}
                                </div>
                                <PositionList items={check.without_price} showPrice={false} />
                            </div>
                        )}
                        {check.unknown_margin.length > 0 && (
                            <div className="rounded-md border border-border px-3 py-2 text-muted-foreground">
                                <div>{t("offer.erp.unknownMargin")}</div>
                                <PositionList items={check.unknown_margin} />
                            </div>
                        )}
                        {!isBlocked && !hasLowMargin && !hasWithoutPrice && (
                            <p>
                                {totalMargin === null
                                    ? t("offer.erp.readyNoMargin")
                                    : shown.isDemo || check.min_margin_percent === null
                                      ? t("offer.erp.readyDemo", { margin: totalMargin.toFixed(1) })
                                      : t("offer.erp.ready", { margin: totalMargin.toFixed(1), percent: check.min_margin_percent })}
                            </p>
                        )}
                        {!isBlocked && <p className="text-xs leading-4 text-muted-foreground">{t("offer.erp.packageHint")}</p>}
                    </div>
                )}

                <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
                    <DialogClose asChild>
                        <Button variant="text">{t("common.cancel")}</Button>
                    </DialogClose>
                    <Button disabled={check === null || isBlocked || isSending} onClick={() => void confirm()}>
                        {isSending && <LoaderCircle className="animate-spin" />}
                        {(hasLowMargin || hasWithoutPrice) && !isBlocked ? t("offer.erp.confirmAnyway") : t("offer.erp.confirm")}
                    </Button>
                </div>
            </DialogContent>
        </Dialog>
    );
};

// Titles wrap instead of being cut off. Positions without a price show neither price nor margin.
const PositionList: FunctionComponent<{ items: HandoverPositionCheck[]; showPrice?: boolean }> = ({ items, showPrice = true }) => {
    const shown = useShownMargins();
    return (
        <ul className="mt-1.5 flex flex-col gap-1">
            {items.map((item) => (
                <li key={item.position_id} className="flex items-baseline gap-2">
                    <span className="min-w-0 flex-1 break-words">
                        {item.line_number}. {item.title}
                    </span>
                    {showPrice && (
                        <>
                            <span className="tabular-nums">{formatChf(item.unit_price)}</span>
                            <span
                                className={cn(
                                    "w-16 rounded px-1.5 text-right font-semibold text-ink tabular-nums",
                                    marginClassName(shown.percent(item.margin_percent, `${item.position_id}|manual`)),
                                )}
                            >
                                {item.margin_percent === null ? "–" : `${(shown.percent(item.margin_percent, `${item.position_id}|manual`) ?? 0).toFixed(1)} %`}
                            </span>
                        </>
                    )}
                </li>
            ))}
        </ul>
    );
};
