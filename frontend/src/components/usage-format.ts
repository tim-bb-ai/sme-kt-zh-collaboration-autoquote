import type { UsageTotals } from "@/services/usage";

const MONEY_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const SMALL_MONEY_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 4, maximumFractionDigits: 4 });
const TOKEN_FORMAT = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 0 });
const SMALLEST_SHOWN_AMOUNT = 0.01;

// Model costs are often fractions of a cent: below one cent the amount shows as «< 0.01» instead of 0.00.
export const formatCost = (amount: number): string =>
    amount > 0 && amount < SMALLEST_SHOWN_AMOUNT ? `< ${MONEY_FORMAT.format(SMALLEST_SHOWN_AMOUNT)}` : MONEY_FORMAT.format(amount);

export const formatUsd = (amount: number): string => `USD ${SMALL_MONEY_FORMAT.format(amount)}`;

export const formatTokens = (tokens: number): string => TOKEN_FORMAT.format(tokens);

// CHF when a USD rate is set, else the provider's USD.
export const formatTotalsCost = (totals: UsageTotals): string => (totals.cost_chf !== null ? `CHF ${formatCost(totals.cost_chf)}` : `USD ${formatCost(totals.cost_usd)}`);
