import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { ExternalLink } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { FieldLabel, formatChf, formatQuantity } from "@/components/offer/fields";
import type { ShopAlert } from "@/services/quote-draft";

interface Props {
    extractionId: string;
    alerts: ShopAlert[];
}

// The alerts this browser has already shown for a run; the pop-up comes once per alert, not on every visit.
const SEEN_KEY = "auto-quote.shop-alerts-seen";
const alertKey = (extractionId: string, alert: ShopAlert) => `${extractionId}|${alert.product_reference}|${alert.reason}`;

const readSeen = (): string[] => {
    try {
        const stored: unknown = JSON.parse(window.localStorage.getItem(SEEN_KEY) ?? "[]");
        return Array.isArray(stored) ? stored.filter((entry): entry is string => typeof entry === "string") : [];
    } catch {
        return [];
    }
};

const writeSeen = (keys: string[]) => {
    try {
        window.localStorage.setItem(SEEN_KEY, JSON.stringify([...new Set([...readSeen(), ...keys])].slice(-500)));
    } catch {
        // Without storage the pop-up simply comes again next time.
    }
};

// Pop-up when a shop article cannot be had as the customer asks: a quantity below the shop's minimum or more than the supplier has
// in stock. It gives the reason and the two most similar shop articles the customer can get (Tim, 14.12.2026).
export const ShopAlertDialog: FunctionComponent<Props> = ({ extractionId, alerts }) => {
    const { t } = useTranslation();
    const [shown, setShown] = useState<ShopAlert[]>([]);

    useEffect(() => {
        const seen = new Set(readSeen());
        setShown(alerts.filter((alert) => !seen.has(alertKey(extractionId, alert))));
    }, [extractionId, alerts]);

    if (shown.length === 0) {
        return null;
    }
    const close = () => {
        writeSeen(shown.map((alert) => alertKey(extractionId, alert)));
        setShown([]);
    };

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && close()}>
            <DialogContent className="sm:max-w-[720px]">
                <div className="flex flex-col gap-1.5">
                    <DialogTitle>{t("offer.shopAlert.title", { count: shown.length })}</DialogTitle>
                    <DialogDescription>{t("offer.shopAlert.description")}</DialogDescription>
                </div>
                <div className="flex max-h-[60vh] flex-col gap-5 overflow-y-auto">
                    {shown.map((alert) => (
                        <div key={alertKey(extractionId, alert)} className="flex flex-col gap-2">
                            <div className="text-sm leading-5 font-semibold">
                                {alert.title} <span className="font-normal text-muted-foreground">({alert.product_reference})</span>
                            </div>
                            <div className="rounded-md bg-bb-rot-25 px-3 py-2 text-sm leading-5">{alert.reason}</div>
                            <FieldLabel className="pt-1">{t("offer.shopAlert.alternatives")}</FieldLabel>
                            {alert.alternatives.length === 0 && <div className="text-sm text-muted-foreground">{t("offer.shopAlert.none")}</div>}
                            {alert.alternatives.map((alternative) => (
                                <div key={alternative.product_reference} className="flex flex-col gap-0.5 rounded-md border border-input px-3 py-2 text-sm leading-5">
                                    <div className="flex items-start justify-between gap-3">
                                        <span className="font-semibold">
                                            {alternative.name} <span className="font-normal text-muted-foreground">({alternative.product_reference})</span>
                                        </span>
                                        {alternative.link !== "" && (
                                            <a
                                                href={alternative.link}
                                                target="_blank"
                                                rel="noreferrer"
                                                className="flex shrink-0 items-center gap-1 text-xs leading-5 underline underline-offset-2 hover:text-ink"
                                            >
                                                {t("offer.shopAlert.shop")}
                                                <ExternalLink className="size-3.5" />
                                            </a>
                                        )}
                                    </div>
                                    <div className="text-xs leading-4 text-muted-foreground">
                                        {[
                                            alternative.price !== null
                                                ? t("offer.shopAlert.price", { price: formatChf(alternative.price), quantity: formatQuantity(alert.quantity) })
                                                : "",
                                            alternative.min_quantity !== null ? t("offer.shopAlert.minimum", { quantity: formatQuantity(alternative.min_quantity) }) : "",
                                            alternative.stock,
                                            alternative.reason,
                                        ]
                                            .filter((part) => part !== "")
                                            .join(" · ")}
                                    </div>
                                </div>
                            ))}
                        </div>
                    ))}
                </div>
                <div className="flex justify-end border-t border-border pt-4">
                    <DialogClose asChild>
                        <Button>{t("offer.shopAlert.close")}</Button>
                    </DialogClose>
                </div>
            </DialogContent>
        </Dialog>
    );
};
