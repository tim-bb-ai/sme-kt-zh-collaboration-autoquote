import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { MarginField, formatChf, priceForMargin } from "@/components/offer/fields";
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
        <section className="flex flex-wrap items-center gap-x-10 gap-y-3 rounded-lg bg-ink px-6 py-4 text-white">
            <div>
                <div className="text-xs text-white/70">{t("offer.total.total")}</div>
                <div className="text-3xl font-bold tabular-nums">{formatChf(draft.total)}</div>
            </div>
            <div>
                <div className="text-xs text-white/70">{t("offer.total.earnings")}</div>
                <div className="text-xl font-semibold text-bb-gruen tabular-nums">{margin === null ? "–" : formatChf(shownEarnings)}</div>
            </div>
            <div>
                <div className="text-xs text-white/70">{t("offer.total.margin")}</div>
                <MarginField
                    percent={margin}
                    isLoss={earnings < 0}
                    isDisabled={margin === null || shown.isDemo}
                    onCommit={(percent) => void setMargin(percent)}
                    className="mt-0.5 w-28"
                    inputClassName="py-0.5 text-xl"
                />
            </div>
            {uncosted > 0 && <div className="text-xs text-white/70">{t("offer.total.uncosted", { count: uncosted })}</div>}
            <div className="ml-auto max-w-[28rem] text-right text-sm text-white/85">{t("offer.total.number", { number: draft.number || "–" })}</div>
        </section>
    );
};
