import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { MarginField, QUOTE_GRID_CLASS_NAME, formatChf, priceForMargin } from "@/components/offer/fields";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { useShownMargins } from "@/hooks/useDemoMode";

// Total, earnings and margin of the quote. Earnings and margin count only the positions whose cost price is known.
export const TotalBar: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { draft, calculation } = workspace;
    const shown = useShownMargins();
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
    const seed = `${draft.number}|total`;
    const margin = shown.percent(costedSales > 0 ? Math.round((earnings / costedSales) * 1000) / 10 : null, seed);
    const shownEarnings = shown.amount(earnings, costedSales, seed) ?? earnings;

    // A typed total margin prices every position with a known cost price at that margin (manual price); the others stay.
    const setMargin = async (percent: number) => {
        for (const [index, position] of draft.positions.entries()) {
            const cost = calculation?.lines[index]?.cost_price ?? null;
            const price = cost !== null && position.total > 0 ? priceForMargin(cost, percent) : null;
            if (price !== null && price !== position.unit_price) {
                await workspace.updatePosition(position.id, { manual_price: price });
            }
        }
    };

    return (
        // The same columns as the positions above (the border keeps the edges the same).
        <section className={cn(QUOTE_GRID_CLASS_NAME, "rounded-xl border border-ink bg-ink px-5 py-4 text-white")}>
            <div className="flex flex-col gap-1.5">
                <div className="text-xs leading-4 text-white/70">{t("offer.total.total")}</div>
                <div className="text-[1.75rem] leading-9 font-bold tabular-nums">{formatChf(draft.total)}</div>
            </div>
            <div className="flex flex-col gap-1.5">
                <div className="text-xs leading-4 text-white/70">{t("offer.total.earnings")}</div>
                <div className="text-xl leading-9 font-semibold text-bb-gruen tabular-nums">{margin === null ? "–" : formatChf(shownEarnings)}</div>
            </div>
            <div className="flex flex-col gap-1.5">
                <div className="text-xs leading-4 text-white/70">{t("offer.total.margin")}</div>
                <MarginField
                    percent={margin}
                    isLoss={earnings < 0}
                    isDisabled={margin === null || shown.isDemo}
                    onCommit={(percent) => void setMargin(percent)}
                    className="w-28"
                    boxClassName="border-transparent"
                    inputClassName="text-xl leading-7"
                />
            </div>
            <div className="flex flex-col gap-1.5 xl:items-end xl:text-right">
                <div className="text-xs leading-4 text-white/70">{t("offer.total.number")}</div>
                <div className="text-sm leading-9 font-semibold">{draft.number || "–"}</div>
            </div>
            {uncosted > 0 && <div className="col-span-full text-xs leading-4 text-white/70">{t("offer.total.uncosted", { count: uncosted })}</div>}
        </section>
    );
};
