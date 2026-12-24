import { useEffect, useRef, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle, Mail, Plus, Upload, X } from "lucide-react";
import { cn } from "cn";
import { ActionButton, SelectField } from "@/components/offer/fields";
import { MAIL_FILE_TYPES, isMailFile } from "@/lib/mail-file";
import { QuoteLanguages } from "@/services/extraction";
import { QuoteCurrencies } from "@/services/quote-draft";
import { WorkspaceTasks } from "@/hooks/useQuoteWorkspace";
import type { QuoteStart, QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The value of a choice the tool makes itself: language and currency as the customer's mail has them.
const AUTOMATIC = "";

const hasFiles = (event: DragEvent): boolean => event.dataTransfer?.types.includes("Files") ?? false;

// The start of a quote (Tim, 24.12.2026, after his own draft): one area for the customer's mail, an empty quote next to the title, and
// language and currency below. A mail may be dropped anywhere on the page.
export const StartView: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { task, error } = workspace;
    const [isDragging, setIsDragging] = useState(false);
    const [fileError, setFileError] = useState<string | null>(null);
    const [language, setLanguage] = useState<string>(AUTOMATIC);
    const [currency, setCurrency] = useState<string>(AUTOMATIC);
    const fileInput = useRef<HTMLInputElement>(null);
    const isBusy = task !== null;

    const start: QuoteStart = {
        language: Object.values(QuoteLanguages).find((option) => option === language),
        currency: QuoteCurrencies.find((option) => option === currency),
    };

    const takeFiles = (files: FileList | null | undefined) => {
        const file = files?.[0];
        if (file === undefined || isBusy) {
            return;
        }
        if (!isMailFile(file)) {
            setFileError(t("offer.inbox.onlyMail"));
            return;
        }
        setFileError(null);
        void workspace.dropMail(file, start);
    };

    // The listeners on the window call the newest version, with the language and currency chosen by then.
    const takeFilesRef = useRef(takeFiles);
    useEffect(() => {
        takeFilesRef.current = takeFiles;
    });

    useEffect(() => {
        const onDragOver = (event: DragEvent) => {
            if (hasFiles(event)) {
                event.preventDefault();
                setIsDragging(true);
            }
        };
        const onDragLeave = (event: DragEvent) => event.relatedTarget === null && setIsDragging(false);
        const onDrop = (event: DragEvent) => {
            if (hasFiles(event)) {
                event.preventDefault();
                setIsDragging(false);
                takeFilesRef.current(event.dataTransfer?.files);
            }
        };
        window.addEventListener("dragover", onDragOver);
        window.addEventListener("dragleave", onDragLeave);
        window.addEventListener("drop", onDrop);
        return () => {
            window.removeEventListener("dragover", onDragOver);
            window.removeEventListener("dragleave", onDragLeave);
            window.removeEventListener("drop", onDrop);
        };
    }, []);

    const message = fileError ?? (error !== null ? t("offer.error", { message: error }) : null);
    const isReading = task === WorkspaceTasks.READING_MAIL;

    return (
        <div className="mx-auto w-full max-w-[920px] pt-[clamp(0.5rem,7vh,5rem)]">
            <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
                <h1 className="text-[2rem] leading-tight font-bold">{t("offer.title")}</h1>
                <ActionButton onClick={() => void workspace.createEmpty(start)} disabled={isBusy} title={t("offer.empty.createHint")} className="h-11 px-4 shadow-xs">
                    <Plus />
                    {t("offer.empty.createButton")}
                </ActionButton>
            </div>

            {message !== null && (
                <div role="alert" className="mb-4 flex items-start gap-3 rounded-lg bg-bb-rot-25 px-4 py-3 text-sm">
                    <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{message}</span>
                    <button
                        type="button"
                        onClick={() => {
                            setFileError(null);
                            workspace.dismissError();
                        }}
                        aria-label={t("common.dismiss")}
                        className="cursor-pointer"
                    >
                        <X className="size-4" />
                    </button>
                </div>
            )}

            <section className="rounded-2xl border border-border bg-white p-3 shadow-panel sm:p-4">
                {/* The whole area opens the file dialog on a click; by keyboard the button inside does. */}
                <div
                    onClick={() => !isBusy && fileInput.current?.click()}
                    className={cn(
                        "flex min-h-[21rem] flex-col items-center justify-center rounded-xl border-[1.5px] border-dashed border-bb-grau-hell bg-canvas px-4 py-12 text-center transition-colors",
                        isBusy ? "cursor-wait" : "cursor-pointer hover:border-bb-grau-dunkel hover:bg-bb-blau-25/50",
                        isDragging && !isBusy && "border-solid border-ink bg-bb-blau-25",
                    )}
                >
                    <span aria-hidden="true" className="mb-5 grid size-15 place-items-center rounded-2xl border border-border bg-white shadow-panel">
                        {isBusy ? <LoaderCircle className="size-7 animate-spin" strokeWidth={1.5} /> : <Mail className="size-7" strokeWidth={1.5} />}
                    </span>
                    <div role="status">
                        <h2 className="text-xl font-bold">{isBusy ? (isReading ? t("offer.empty.readingTitle") : t(`offer.pipeline.tasks.${task}`)) : t("offer.empty.title")}</h2>
                        {(!isBusy || isReading) && (
                            <p className="mx-auto mt-2 max-w-lg text-sm text-muted-foreground">{isReading ? t("offer.empty.readingText") : t("offer.empty.text")}</p>
                        )}
                    </div>
                    {!isBusy && (
                        <ActionButton variant="primary" className="mt-6 h-11 px-5">
                            <Upload />
                            {t("offer.empty.chooseButton")}
                        </ActionButton>
                    )}
                </div>
                <input
                    ref={fileInput}
                    type="file"
                    accept={MAIL_FILE_TYPES}
                    className="hidden"
                    onChange={(event) => {
                        takeFiles(event.target.files);
                        // The same file can be chosen again after an error.
                        event.target.value = "";
                    }}
                />
                <div className="flex flex-wrap items-end gap-x-5 gap-y-3 px-1 pt-4 pb-1">
                    <SelectField
                        label={t("offer.toolbar.language")}
                        value={language}
                        disabled={isBusy}
                        onChange={setLanguage}
                        className="w-40"
                        options={[
                            { value: AUTOMATIC, label: t("offer.empty.automatic") },
                            ...Object.values(QuoteLanguages).map((option) => ({ value: option, label: t(`offer.empty.languages.${option}`) })),
                        ]}
                    />
                    <SelectField
                        label={t("offer.toolbar.currency")}
                        value={currency}
                        disabled={isBusy}
                        onChange={setCurrency}
                        className="w-40"
                        options={[{ value: AUTOMATIC, label: t("offer.empty.automatic") }, ...QuoteCurrencies.map((option) => ({ value: option, label: option }))]}
                    />
                    <p className="min-w-52 flex-1 text-xs text-muted-foreground sm:pb-2">{t("offer.empty.automaticHint")}</p>
                </div>
            </section>
        </div>
    );
};
