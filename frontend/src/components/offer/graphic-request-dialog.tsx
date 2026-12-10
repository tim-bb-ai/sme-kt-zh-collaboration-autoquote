import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle } from "lucide-react";
import { cn } from "cn";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { quoteDraftService } from "@/services/quote-draft";
import type { GraphicDesigner } from "@/services/quote-draft";

interface Props {
    workspace: QuoteWorkspace;
    onClose: () => void;
}

// «Grafikvorschlag»: bb makes layout proposals free of charge, so they are no position; instead the salesperson asks the graphics
// team by mail (Tim, 10.12.2026). The mail goes to the chosen designer, quotes the customer's wishes or asks for the standard
// proposals, and has the logos of the request attached.
export const GraphicRequestDialog: FunctionComponent<Props> = ({ workspace, onClose }) => {
    const { t } = useTranslation();
    const [designers, setDesigners] = useState<GraphicDesigner[] | null>(null);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [designer, setDesigner] = useState("");
    const [isStandard, setIsStandard] = useState(false);
    const logoCount = (workspace.extraction?.mails ?? []).flatMap((mail) => mail.attachments).filter((attachment) => attachment.category === "logo").length;

    useEffect(() => {
        quoteDraftService
            .getGraphicDesigners()
            .then((found) => {
                setDesigners(found);
                setDesigner(found[0]?.code ?? "");
            })
            .catch((error: unknown) => setLoadError(error instanceof Error ? error.message : String(error)));
    }, []);

    const create = async () => {
        await workspace.downloadGraphicRequest(designer, isStandard);
        onClose();
    };

    const choiceClassName = (isActive: boolean) =>
        cn("cursor-pointer rounded-md border px-3 py-2 text-left text-sm", isActive ? "border-ink bg-ink font-semibold text-white" : "border-input hover:border-ink");

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
            <DialogContent className="sm:max-w-[520px]">
                <div className="flex flex-col gap-1.5">
                    <DialogTitle>{t("offer.graphic.title")}</DialogTitle>
                    <DialogDescription>{t("offer.graphic.description")}</DialogDescription>
                </div>
                {designers === null && loadError === null && (
                    <div className="flex items-center gap-2 text-sm text-muted-foreground">
                        <LoaderCircle className="size-4 animate-spin" />
                        {t("offer.graphic.loading")}
                    </div>
                )}
                {loadError !== null && <div className="rounded-md bg-bb-rot-25 px-3 py-2 text-sm">{t("offer.error", { message: loadError })}</div>}
                {designers !== null && designers.length === 0 && <div className="text-sm">{t("offer.graphic.noDesigners")}</div>}
                {designers !== null && designers.length > 0 && (
                    <div className="flex flex-col gap-4">
                        <div className="flex flex-col gap-2">
                            <div className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{t("offer.graphic.to")}</div>
                            <div className="flex flex-wrap gap-2" role="radiogroup">
                                {designers.map((option) => (
                                    <button
                                        key={option.code}
                                        type="button"
                                        role="radio"
                                        aria-checked={designer === option.code}
                                        onClick={() => setDesigner(option.code)}
                                        className={choiceClassName(designer === option.code)}
                                    >
                                        {option.name}
                                    </button>
                                ))}
                            </div>
                        </div>
                        <div className="flex flex-col gap-2">
                            <div className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{t("offer.graphic.kind")}</div>
                            <div className="grid gap-2 sm:grid-cols-2" role="radiogroup">
                                <button type="button" role="radio" aria-checked={!isStandard} onClick={() => setIsStandard(false)} className={choiceClassName(!isStandard)}>
                                    {t("offer.graphic.customer")}
                                    <div className={cn("mt-0.5 text-xs font-normal", isStandard ? "text-muted-foreground" : "text-white/80")}>
                                        {t("offer.graphic.customerHint")}
                                    </div>
                                </button>
                                <button type="button" role="radio" aria-checked={isStandard} onClick={() => setIsStandard(true)} className={choiceClassName(isStandard)}>
                                    {t("offer.graphic.standard")}
                                    <div className={cn("mt-0.5 text-xs font-normal", isStandard ? "text-white/80" : "text-muted-foreground")}>
                                        {t("offer.graphic.standardHint")}
                                    </div>
                                </button>
                            </div>
                        </div>
                        <div className={cn("rounded-md px-3 py-2 text-sm", logoCount > 0 ? "bg-bb-blau-25" : "bg-bb-rot-25")}>
                            {logoCount > 0 ? t("offer.graphic.logos", { count: logoCount }) : t("offer.graphic.noLogos")}
                        </div>
                    </div>
                )}
                <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
                    <DialogClose asChild>
                        <Button variant="text">{t("common.cancel")}</Button>
                    </DialogClose>
                    <Button disabled={designer === "" || workspace.task !== null} onClick={() => void create()}>
                        {t("offer.graphic.create")}
                    </Button>
                </div>
            </DialogContent>
        </Dialog>
    );
};
