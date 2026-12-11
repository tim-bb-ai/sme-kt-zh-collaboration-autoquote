import { useSyncExternalStore } from "react";
import { appSettingsService } from "@/services/app-settings";
import type { AppSettings } from "@/services/app-settings";

// Vorzeigemodus (Tim, 03.12.2026): when the tool is shown in workshops, every margin shows a made-up value between 20 and 25 % instead
// of bb's real margins. Only the display changes: prices, checks and the ERP handover keep the real values, and a margin cannot be typed
// in while the mode is on (it would set a price from a made-up margin).
const DEMO_MIN_PERCENT = 20;
const DEMO_SPAN_TENTHS = 50;

let demoMode = false;
let settings: AppSettings = { demo_mode: false, good_margin_percent: null, min_margin_percent: null };
let loaded = false;
const listeners = new Set<() => void>();

const notify = () => listeners.forEach((listener) => listener());

const load = () => {
    if (loaded) {
        return;
    }
    loaded = true;
    appSettingsService
        .getSettings()
        .then((loadedSettings) => {
            settings = loadedSettings;
            demoMode = loadedSettings.demo_mode;
            notify();
        })
        .catch(() => {
            loaded = false;
        });
};

const subscribe = (listener: () => void) => {
    listeners.add(listener);
    load();
    return () => listeners.delete(listener);
};

export const useDemoMode = (): boolean => useSyncExternalStore(subscribe, () => demoMode);

export const setDemoMode = async (isOn: boolean): Promise<void> => {
    settings = await appSettingsService.setSettings({ ...settings, demo_mode: isOn });
    demoMode = settings.demo_mode;
    notify();
};

export interface MarginBands {
    good: number | null;
    min: number | null;
}

let bands: MarginBands = { good: null, min: null };

// The margin bands of the local settings (the company's values stay out of the code); null until they are loaded or when not set.
export const marginBands = (): MarginBands => {
    if (bands.good !== settings.good_margin_percent || bands.min !== settings.min_margin_percent) {
        bands = { good: settings.good_margin_percent, min: settings.min_margin_percent };
    }
    return bands;
};

export const useMarginBands = (): MarginBands => useSyncExternalStore(subscribe, marginBands);

// The same made-up margin for the same thing every time it is shown (a position, the total), so the display does not flicker.
export const demoMarginPercent = (seed: string): number => {
    let hash = 0;
    for (const character of seed) {
        hash = (hash * 31 + character.charCodeAt(0)) | 0;
    }
    return DEMO_MIN_PERCENT + (Math.abs(hash) % (DEMO_SPAN_TENTHS + 1)) / 10;
};

export interface ShownMargins {
    isDemo: boolean;
    // The margin in percent as shown: the real one, or in the Vorzeigemodus the made-up one (null stays null).
    percent: (real: number | null, seed: string) => number | null;
    // A contribution margin in CHF as shown: the real one, or the sales amount times the made-up margin.
    amount: (real: number | null, sales: number | null, seed: string) => number | null;
}

export const useShownMargins = (): ShownMargins => {
    const isDemo = useDemoMode();
    // Subscribes the margin displays to the bands, so their colours follow once the settings are loaded.
    useMarginBands();
    return {
        isDemo,
        percent: (real, seed) => (isDemo && real !== null ? demoMarginPercent(seed) : real),
        amount: (real, sales, seed) => (isDemo && real !== null && sales !== null ? (sales * demoMarginPercent(seed)) / 100 : real),
    };
};
