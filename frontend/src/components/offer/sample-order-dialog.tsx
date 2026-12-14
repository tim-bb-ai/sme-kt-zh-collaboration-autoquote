import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle } from "lucide-react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { quoteDraftService, SampleShippings } from "@/services/quote-draft";
import type { SampleRequest, SampleShipping } from "@/services/quote-draft";

interface Props {
    workspace: QuoteWorkspace;
    onClose: () => void;
}

// «Muster bestellen» (Tim, 14.12.2026): the order to the sample store as an Outlook draft from the store's own template. When the
// customer asks for samples, the table is filled with the quote's articles (supplier number, link, colour, VK, customer number,
// way of sending); otherwise, or by choice, the empty template opens for the salesperson to fill in.
export const SampleOrderDialog: FunctionComponent<Props> = ({ workspace, onClose }) => {
    const { t } = useTranslation();
    const extractionId = workspace.extraction?.id ?? null;
    const [request, setRequest] = useState<SampleRequest | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [isFilled, setIsFilled] = useState(true);
    const [shipping, setShipping] = useState<SampleShipping>("immediate");
    const [quantities, setQuantities] = useState<string[]>([]);

    useEffect(() => {
        if (extractionId === null) {
            return;
        }
        quoteDraftService
            .getSampleRequest(extractionId)
            .then((found) => {
                setRequest(found);
                setIsFilled(found.requested && found.rows.length > 0);
                setShipping(found.shipping);
                setQuantities(found.rows.map((row) => row.quantity));
            })
            .catch((error: unknown) => setLoadError(error instanceof Error ? error.message : String(error)));
    }, [extractionId]);

    const create = async () => {
        await workspace.downloadSampleOrder(isFilled, shipping, quantities);
        onClose();
    };

    const choiceClassName = (isActive: boolean) =>
        cn(
            "cursor-pointer rounded-md border px-3 py-2 text-left text-sm disabled:cursor-default disabled:opacity-50",
            isActive ? "border-ink bg-ink font-semibold text-white" : "border-input hover:border-ink",
        );
    const hintClassName = (isActive: boolean) => cn("mt-0.5 text-xs font-normal", isActive ? "text-white/80" : "text-muted-foreground");
    const rows = request?.rows ?? [];

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
            <DialogContent className="sm:max-w-[760px]">
                <div className="flex flex-col gap-1.5">
                    <DialogTitle>{t("offer.samples.title")}</DialogTitle>
                    <DialogDescription>{t("offer.samples.description")}</DialogDescription>
                </div>
                {request === null && loadError === null && (
                    <div className="flex items-center gap-2 text-sm text-muted-foreground">
                        <LoaderCircle className="size-4 animate-spin" />
                        {t("offer.samples.loading")}
                    </div>
                )}
                {loadError !== null && <div className="rounded-md bg-bb-rot-25 px-3 py-2 text-sm">{t("offer.error", { message: loadError })}</div>}
                {request !== null && !request.template_found && <div className="rounded-md bg-bb-rot-25 px-3 py-2 text-sm">{t("offer.samples.noTemplate")}</div>}
                {request !== null && request.template_found && (
                    <div className="flex flex-col gap-4">
                        <div className={cn("rounded-md px-3 py-2 text-sm", request.requested ? "bg-bb-blau-25" : "bg-muted")}>
                            {request.requested ? t("offer.samples.requested", { reason: request.reason }) : t("offer.samples.notRequested")}
                        </div>
                        <div className="grid gap-2 sm:grid-cols-2" role="radiogroup">
                            <button
                                type="button"
                                role="radio"
                                aria-checked={isFilled}
                                disabled={rows.length === 0}
                                onClick={() => setIsFilled(true)}
                                className={choiceClassName(isFilled)}
                            >
                                {t("offer.samples.filled")}
                                <div className={hintClassName(isFilled)}>{t("offer.samples.filledHint", { count: rows.length })}</div>
                            </button>
                            <button type="button" role="radio" aria-checked={!isFilled} onClick={() => setIsFilled(false)} className={choiceClassName(!isFilled)}>
                                {t("offer.samples.empty")}
                                <div className={hintClassName(!isFilled)}>{t("offer.samples.emptyHint")}</div>
                            </button>
                        </div>
                        {isFilled && rows.length > 0 && (
                            <div className="flex flex-col gap-2">
                                <div className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{t("offer.samples.shipping")}</div>
                                <div className="grid gap-2 sm:grid-cols-3" role="radiogroup">
                                    {SampleShippings.map((option) => (
                                        <button
                                            key={option}
                                            type="button"
                                            role="radio"
                                            aria-checked={shipping === option}
                                            onClick={() => setShipping(option)}
                                            className={choiceClassName(shipping === option)}
                                        >
                                            {t(`offer.samples.shippings.${option}`)}
                                            <div className={hintClassName(shipping === option)}>{t(`offer.samples.shippingHints.${option}`)}</div>
                                        </button>
                                    ))}
                                </div>
                                {request.shipping_reason !== "" && (
                                    <div className="text-xs text-muted-foreground">{t("offer.samples.urgent", { reason: request.shipping_reason })}</div>
                                )}
                            </div>
                        )}
                        {isFilled && rows.length > 0 && (
                            <div className="overflow-x-auto rounded-md border border-border">
                                <table className="w-full text-xs">
                                    <thead className="bg-muted text-left">
                                        <tr>
                                            {(["supplier", "quantity", "link", "colour", "staff", "reference"] as const).map((key) => (
                                                <th key={key} className="px-2 py-1.5 font-semibold">
                                                    {t(`offer.samples.columns.${key}`)}
                                                </th>
                                            ))}
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {rows.map((row, index) => (
                                            <tr key={`${row.link}-${index}`} className="border-t border-border align-top">
                                                <td className="px-2 py-1.5">{row.supplier || "–"}</td>
                                                <td className="px-2 py-1">
                                                    <input
                                                        type="text"
                                                        inputMode="numeric"
                                                        aria-label={t("offer.samples.columns.quantity")}
                                                        value={quantities[index] ?? ""}
                                                        onChange={(event) => setQuantities((current) => current.map((value, at) => (at === index ? event.target.value : value)))}
                                                        className="w-14 rounded border border-input px-1.5 py-0.5 text-xs"
                                                    />
                                                </td>
                                                <td className="px-2 py-1.5 break-all">{row.link || t("offer.samples.noLink")}</td>
                                                <td className="px-2 py-1.5">{row.colour}</td>
                                                <td className="px-2 py-1.5">{row.staff || "–"}</td>
                                                <td className="px-2 py-1.5">{row.reference || "–"}</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </div>
                )}
                <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
                    <DialogClose asChild>
                        <Button variant="text">{t("common.cancel")}</Button>
                    </DialogClose>
                    <Button disabled={request === null || !request.template_found || workspace.task !== null} onClick={() => void create()}>
                        {t("offer.samples.create")}
                    </Button>
                </div>
            </DialogContent>
        </Dialog>
    );
};
