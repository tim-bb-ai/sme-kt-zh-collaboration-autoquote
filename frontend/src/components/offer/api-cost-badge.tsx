import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { CoinsIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { formatTokens, formatTotalsCost, formatUsd } from "@/components/usage-format";
import { onModelCalls } from "@/services/api";
import { usageService } from "@/services/usage";
import type { UsageTotals } from "@/services/usage";

interface Props {
    extractionId: string;
    // While the tool works on the run; the costs are read again once it is done.
    isBusy: boolean;
}

// What the model calls of this quote have cost so far (Tim, 14.12.2026).
export const ApiCostBadge: FunctionComponent<Props> = ({ extractionId, isBusy }) => {
    const { t } = useTranslation();
    const [totals, setTotals] = useState<UsageTotals | null>(null);
    // Counts up with every answer the AI was used for, also those outside the workspace's own actions (supplier articles, translations).
    const [modelCalls, setModelCalls] = useState(0);

    useEffect(() => onModelCalls(() => setModelCalls((count) => count + 1)), []);

    useEffect(() => {
        if (isBusy) {
            return;
        }
        let isCurrent = true;
        usageService
            .getRunTotals(extractionId)
            .then((result) => {
                if (isCurrent) {
                    setTotals(result);
                }
            })
            .catch(() => {
                if (isCurrent) {
                    setTotals(null);
                }
            });
        return () => {
            isCurrent = false;
        };
    }, [extractionId, isBusy, modelCalls]);

    if (totals === null) {
        return null;
    }
    const details = [
        t("offer.apiCost.calls", { count: totals.calls }),
        t("offer.apiCost.tokens", { input: formatTokens(totals.input_tokens), output: formatTokens(totals.output_tokens) }),
        formatUsd(totals.cost_usd),
        ...(totals.models_without_price.length > 0 ? [t("offer.apiCost.missingPrice", { models: totals.models_without_price.join(", ") })] : []),
    ].join(" · ");

    return (
        <span
            className="mr-2 inline-flex h-10 items-center gap-2 rounded-md border border-border px-3 text-sm whitespace-nowrap text-bb-grau-dunkel"
            title={details}
            aria-label={`${t("offer.apiCost.label")}: ${formatTotalsCost(totals)}. ${details}`}
        >
            <CoinsIcon aria-hidden="true" className="size-4" />
            {t("offer.apiCost.label")}
            <span className="font-semibold text-ink">{formatTotalsCost(totals)}</span>
            {totals.models_without_price.length > 0 && <span className="text-destructive">*</span>}
        </span>
    );
};
