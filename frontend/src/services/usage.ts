import { ApiClient } from "@/services/api";

// Tokens and costs of the calls to the model provider, priced with the list prices set in the admin.
export interface UsageTotals {
    calls: number;
    runs: number;
    input_tokens: number;
    cached_input_tokens: number;
    output_tokens: number;
    cost_usd: number;
    // null when no USD rate is set.
    cost_chf: number | null;
    // Models used without a price: their calls count as 0.
    models_without_price: string[];
}

export const UsagePeriods = {
    DAY: "day",
    WEEK: "week",
    MONTH: "month",
} as const;

export type UsagePeriod = (typeof UsagePeriods)[keyof typeof UsagePeriods];

export interface UsageBucket extends UsageTotals {
    start: string;
}

export interface UsageModelTotals extends UsageTotals {
    model: string;
}

export interface UsageOverview {
    period: UsagePeriod;
    today: UsageTotals;
    this_week: UsageTotals;
    this_month: UsageTotals;
    buckets: UsageBucket[];
    by_model: UsageModelTotals[];
    usd_rate: number | null;
}

// USD per million tokens.
export interface ModelPrice {
    input: number;
    cached_input: number | null;
    output: number;
    long_context_from_tokens: number | null;
    long_context_input: number | null;
    long_context_cached_input: number | null;
    long_context_output: number | null;
}

export interface UsagePrices {
    models: Record<string, ModelPrice>;
}

class UsageService extends ApiClient {
    getOverview(period: UsagePeriod): Promise<UsageOverview> {
        return this.get<UsageOverview>(`/usage?period=${period}`);
    }

    getRunTotals(extractionId: string): Promise<UsageTotals> {
        return this.get<UsageTotals>(`/usage/extractions/${extractionId}`);
    }

    getPrices(): Promise<UsagePrices> {
        return this.get<UsagePrices>("/usage/prices");
    }

    setPrices(prices: UsagePrices): Promise<UsagePrices> {
        return this.put<UsagePrices>("/usage/prices", prices);
    }
}

export const usageService = new UsageService();
