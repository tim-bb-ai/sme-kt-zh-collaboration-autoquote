import { ApiClient } from "@/services/api";

// Settings of the whole tool from the admin.
export interface AppSettings {
    // Vorzeigemodus: every margin shows a made-up value between 20 and 25 % (workshops).
    demo_mode: boolean;
    // Margin bands in percent (internal, local settings only): from good_margin_percent green, from min_margin_percent amber, below
    // red; below min_margin_percent the quote total needs a confirmation before the ERP handover. null: no bands.
    good_margin_percent: number | null;
    min_margin_percent: number | null;
}

class AppSettingsService extends ApiClient {
    getSettings(): Promise<AppSettings> {
        return this.get<AppSettings>("/settings");
    }

    setSettings(settings: AppSettings): Promise<AppSettings> {
        return this.put<AppSettings>("/settings", settings);
    }
}

export const appSettingsService = new AppSettingsService();
