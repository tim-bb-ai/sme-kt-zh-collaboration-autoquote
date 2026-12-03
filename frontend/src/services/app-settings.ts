import { ApiClient } from "@/services/api";

// Settings of the whole tool from the admin.
export interface AppSettings {
    // Vorzeigemodus: every margin shows a made-up value between 20 and 25 % (workshops).
    demo_mode: boolean;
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
