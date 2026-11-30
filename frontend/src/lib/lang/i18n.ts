import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import * as en from "./en";
import * as fr from "./fr";
import * as de from "./de";
import * as it from "./it";

export const Languages = {
    EN: "en",
    FR: "fr",
    DE: "de",
    IT: "it",
} as const;

export type Language = (typeof Languages)[keyof typeof Languages];

export const DisplayLanguages: Record<Language, string> = {
    [Languages.EN]: "English",
    [Languages.FR]: "Français",
    [Languages.DE]: "Deutsch",
    [Languages.IT]: "Italiano",
};

export const defaultNS = "app";

export const resources = {
    en,
    fr,
    de,
    it,
};

// The tool is used by bb's sales team, so the interface is always German. The other languages stay for the customer documents.
export const initTranslation = () => {
    i18n.on("languageChanged", (language) => {
        document.documentElement.lang = language;
    });
    i18n.use(initReactI18next).init({
        lng: Languages.DE,
        defaultNS,
        resources,
        ns: [defaultNS],
        fallbackLng: Languages.DE,
        returnEmptyString: false,
        returnNull: false,
        interpolation: {
            escapeValue: false,
        },
    });
};
