import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { formatChf, marginClassName } from "@/components/offer/fields";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// Total, earnings and margin of the quote. Earnings and margin count only the positions whose cost price is known.
export const TotalBar: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { draft, calculation } = workspace;
    if (draft === null) {
        return null;
    }
    let earnings = 0;
    let costedSales = 0;
    let uncosted = 0;
    draft.positions.forEach((position, index) => {
        const cost = calculation?.lines[index]?.cost_price ?? null;
        if (cost === null) {
            if (position.total > 0) {
                uncosted += 1;
            }
            return;
        }
        earnings += (position.unit_price - cost) * position.quantity;
        costedSales += position.total;
    });
    const margin = costedSales > 0 ? Math.round((earnings / costedSales) * 1000) / 10 : null;

    return (
        <section className="flex flex-wrap items-center gap-x-10 gap-y-3 rounded-lg bg-ink px-6 py-4 text-white">
            <div>
                <div className="text-xs text-white/70">{t("offer.total.total")}</div>
                <div className="text-3xl font-bold tabular-nums">{formatChf(draft.total)}</div>
            </div>
            <div>
                <div className="text-xs text-white/70">{t("offer.total.earnings")}</div>
                <div className="text-xl font-semibold text-bb-gruen tabular-nums">{margin === null ? "–" : formatChf(earnings)}</div>
            </div>
            <div>
                <div className="text-xs text-white/70">{t("offer.total.margin")}</div>
                <div className={cn("mt-0.5 inline-block rounded px-1.5 text-xl font-semibold text-ink tabular-nums", marginClassName(margin))}>
                    {margin === null ? "–" : `${margin.toFixed(1)} %`}
                </div>
            </div>
            {uncosted > 0 && <div className="text-xs text-white/70">{t("offer.total.uncosted", { count: uncosted })}</div>}
            <div className="ml-auto max-w-[28rem] text-right text-sm text-white/85">{t("offer.total.number", { number: draft.number || "–" })}</div>
        </section>
    );
};
