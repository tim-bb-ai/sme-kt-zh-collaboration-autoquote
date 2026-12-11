import { ApiClient } from "@/services/api";

// A step of the Margen-Obergrenze: up to which position value in CHF its percentage applies.
export interface MarginStep {
    up_to: number;
    percentage: number;
}

export interface QuoteConfigurationInput {
    extra_margin_percentage: number;
    // Margen-Obergrenze in percent for articles entered new (URL, supplier offer); null: no limit.
    max_margin_percentage: number | null;
    // Margen-Obergrenze by position value; when set it replaces the single value.
    max_margin_steps: MarginStep[];
    business_rules: string;
}

export interface QuoteConfiguration extends QuoteConfigurationInput {
    id: string;
    create_timestamp: number;
    update_timestamp: number;
}

export interface QuoteConfigurationPreview {
    system_prompt: string;
    prompt: string;
    tools: Record<string, unknown>[];
}

const QUOTE_CONFIGURATION_PATH = "/quote-configuration";
const RESET_PATH = `${QUOTE_CONFIGURATION_PATH}/reset`;
const PREVIEW_PATH = `${QUOTE_CONFIGURATION_PATH}/preview`;

class QuoteConfigurationService extends ApiClient {
    getQuoteConfiguration(): Promise<QuoteConfiguration> {
        return this.get<QuoteConfiguration>(QUOTE_CONFIGURATION_PATH);
    }

    updateQuoteConfiguration(configurationInput: QuoteConfigurationInput): Promise<QuoteConfiguration> {
        return this.put<QuoteConfiguration>(QUOTE_CONFIGURATION_PATH, configurationInput);
    }

    resetQuoteConfiguration(): Promise<QuoteConfiguration> {
        return this.post<QuoteConfiguration>(RESET_PATH);
    }

    previewQuoteConfiguration(): Promise<QuoteConfigurationPreview> {
        return this.get<QuoteConfigurationPreview>(PREVIEW_PATH);
    }
}

export const quoteConfigurationService = new QuoteConfigurationService();
