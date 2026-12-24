import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle } from "lucide-react";
import { PanelLabel, TextField } from "@/components/offer/fields";
import { QuoteLanguages } from "@/services/extraction";
import { quoteDraftService } from "@/services/quote-draft";
import type { QuoteTranslation } from "@/services/quote-draft";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

const LANGUAGE_LABELS: Record<string, string> = { en: "EN", fr: "FR", it: "IT", de: "DE" };

// A quote in English, French or Italian: the tool translates the German texts, the salesperson checks them here and corrects any of
// them (Tim, 01.12.2026). A corrected text is kept until its German text changes; then the tool translates it again.
export const TranslationPanel: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { draft, extraction } = workspace;
    const [translation, setTranslation] = useState<QuoteTranslation | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const language = draft?.language ?? QuoteLanguages.GERMAN;
    const extractionId = extraction?.id ?? null;
    // Loaded again when a German text changes, so a new text gets its translation.
    const textsKey = draft === null ? "" : JSON.stringify([draft.title, draft.customer, draft.positions.map((position) => [position.description, position.details])]);

    useEffect(() => {
        if (extractionId === null || language === QuoteLanguages.GERMAN) {
            setTranslation(null);
            return;
        }
        let isCurrent = true;
        setIsLoading(true);
        setError(null);
        quoteDraftService
            .getTranslation(extractionId)
            .then((loaded) => isCurrent && setTranslation(loaded))
            .catch((loadError: unknown) => isCurrent && setError(loadError instanceof Error ? loadError.message : String(loadError)))
            .finally(() => isCurrent && setIsLoading(false));
        return () => {
            isCurrent = false;
        };
    }, [extractionId, language, textsKey]);

    if (draft === null || extractionId === null || language === QuoteLanguages.GERMAN) {
        return null;
    }

    const save = async (source: string, text: string) => {
        try {
            setTranslation(await quoteDraftService.setTranslation(extractionId, { source, text }));
        } catch (saveError) {
            setError(saveError instanceof Error ? saveError.message : String(saveError));
        }
    };

    return (
        <section className="flex flex-col rounded-xl border border-border bg-white shadow-panel">
            <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border px-5 py-2.5">
                <PanelLabel>{t("offer.translation.label", { language: LANGUAGE_LABELS[language] ?? language })}</PanelLabel>
                <span className="text-xs text-muted-foreground">{t("offer.translation.hint")}</span>
            </div>
            <div className="flex flex-col gap-3 px-5 py-3">
                {isLoading && translation === null && (
                    <span className="flex items-center gap-2 text-sm text-muted-foreground">
                        <LoaderCircle className="size-4 animate-spin" />
                        {t("offer.translation.loading")}
                    </span>
                )}
                {error !== null && <p className="text-sm text-destructive">{error}</p>}
                {translation?.texts.map((text) => (
                    <div key={text.source} className="grid gap-x-4 gap-y-1 sm:grid-cols-2">
                        <p className="pt-1.5 text-sm whitespace-pre-wrap text-muted-foreground">{text.source}</p>
                        <TextField value={text.text} multiline rows={1} onCommit={(value) => value !== text.text && void save(text.source, value)} />
                    </div>
                ))}
            </div>
        </section>
    );
};
