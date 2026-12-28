import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle } from "lucide-react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { AutoTextarea, FieldLabel } from "@/components/offer/fields";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { quoteDraftService, SampleShippings } from "@/services/quote-draft";
import type { SampleRequest, SampleRow, SampleShipping } from "@/services/quote-draft";

// The columns of a sample the salesperson can change; the way of sending is chosen above for all of them.
const ROW_FIELDS = ["supplier", "quantity", "link", "colour", "staff", "reference"] as const;
type RowField = (typeof ROW_FIELDS)[number];
const FIELD_WIDTHS: Record<RowField, string> = {
    supplier: "min-w-14",
    quantity: "min-w-12",
    link: "min-w-60",
    colour: "min-w-20",
    staff: "min-w-14",
    reference: "min-w-24",
};

interface Props {
    workspace: QuoteWorkspace;
    onClose: () => void;
}

// «Muster bestellen» (Tim, 14.12.2026): the order to the sample store as an Outlook draft with the store's table (Tim, 23.12.2026), filled with the
// quote's articles (supplier number, link, colour, VK, customer number, way of sending), also when the customer did not ask for samples (Tim,
// 21.12.2026); by choice it opens empty for the salesperson to fill in. Every field can be changed before the mail opens.
export const SampleOrderDialog: FunctionComponent<Props> = ({ workspace, onClose }) => {
    const { t } = useTranslation();
    const extractionId = workspace.extraction?.id ?? null;
    const [request, setRequest] = useState<SampleRequest | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [isFilled, setIsFilled] = useState(true);
    const [shipping, setShipping] = useState<SampleShipping>("immediate");
    const [rows, setRows] = useState<SampleRow[]>([]);

    useEffect(() => {
        if (extractionId === null) {
            return;
        }
        quoteDraftService
            .getSampleRequest(extractionId)
            .then((found) => {
                setRequest(found);
                setIsFilled(found.rows.length > 0);
                setShipping(found.shipping);
                setRows(found.rows);
            })
            .catch((error: unknown) => setLoadError(error instanceof Error ? error.message : String(error)));
    }, [extractionId]);

    const changeRow = (index: number, field: RowField, value: string) => setRows((current) => current.map((row, at) => (at === index ? { ...row, [field]: value } : row)));

    const create = async () => {
        await workspace.openSampleOrder({ filled: isFilled, shipping, rows });
        onClose();
    };

    const choiceClassName = (isActive: boolean) =>
        cn(
            "flex cursor-pointer flex-col justify-start rounded-md border px-3 py-2 text-left text-sm leading-5 transition-colors disabled:cursor-default disabled:opacity-50",
            isActive ? "border-ink bg-ink font-semibold text-white" : "border-input hover:border-ink",
        );
    const hintClassName = (isActive: boolean) => cn("mt-0.5 text-xs leading-4 font-normal", isActive ? "text-white/80" : "text-muted-foreground");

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
                        <div className={cn("rounded-md px-3 py-2 text-sm leading-5", request.requested ? "bg-bb-blau-25" : "bg-muted")}>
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
                            <div className="flex flex-col gap-1.5">
                                <FieldLabel>{t("offer.samples.shipping")}</FieldLabel>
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
                                    <div className="text-xs leading-4 text-muted-foreground">{t("offer.samples.urgent", { reason: request.shipping_reason })}</div>
                                )}
                            </div>
                        )}
                        {isFilled && rows.length > 0 && (
                            <div className="overflow-x-auto rounded-md border border-border">
                                <table className="w-full text-xs leading-4">
                                    <thead className="bg-muted text-left">
                                        <tr>
                                            {ROW_FIELDS.map((key) => (
                                                <th key={key} className="px-[11px] py-2 font-semibold">
                                                    {t(`offer.samples.columns.${key}`)}
                                                </th>
                                            ))}
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {rows.map((row, index) => (
                                            <tr key={index} className="border-t border-border align-top">
                                                {ROW_FIELDS.map((field) => (
                                                    <td key={field} className="px-1 py-1">
                                                        <AutoTextarea
                                                            aria-label={`${t(`offer.samples.columns.${field}`)} ${index + 1}`}
                                                            inputMode={field === "quantity" ? "numeric" : undefined}
                                                            placeholder={field === "link" ? t("offer.samples.noLink") : undefined}
                                                            value={row[field]}
                                                            onChange={(event) => changeRow(index, field, event.target.value)}
                                                            className={cn("min-h-0 px-1.5 py-1 text-xs leading-4 break-all", FIELD_WIDTHS[field])}
                                                        />
                                                    </td>
                                                ))}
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
