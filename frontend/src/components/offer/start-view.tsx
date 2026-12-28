import { useEffect, useRef, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle, Mail, Plus, Upload, X } from "lucide-react";
import { cn } from "cn";
import { ActionButton, PANEL_CLASS_NAME, SelectField } from "@/components/offer/fields";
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
        <div className="mx-auto w-full max-w-[880px] pt-[clamp(0.5rem,6vh,4.5rem)]">
            <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
                <h1 className="text-[1.75rem] leading-10 font-bold">{t("offer.title")}</h1>
                <ActionButton onClick={() => void workspace.createEmpty(start)} disabled={isBusy} title={t("offer.empty.createHint")} className="h-10 px-4">
                    <Plus />
                    {t("offer.empty.createButton")}
                </ActionButton>
            </div>

            {message !== null && (
                <div role="alert" className="mb-4 flex items-start gap-3 rounded-lg bg-bb-rot-25 px-4 py-3 text-sm leading-5">
                    <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{message}</span>
                    <button
                        type="button"
                        onClick={() => {
                            setFileError(null);
                            workspace.dismissError();
                        }}
                        aria-label={t("common.dismiss")}
                        className="mt-0.5 cursor-pointer"
                    >
                        <X className="size-4" />
                    </button>
                </div>
            )}

            <section className={cn(PANEL_CLASS_NAME, "rounded-2xl p-4 sm:p-6")}>
                {/* The whole area opens the file dialog on a click; by keyboard the button inside does. */}
                <div
                    onClick={() => !isBusy && fileInput.current?.click()}
                    className={cn(
                        "flex min-h-[20rem] flex-col items-center justify-center rounded-lg border-[1.5px] border-dashed border-bb-grau-hell bg-canvas px-6 py-10 text-center transition-colors",
                        isBusy ? "cursor-wait" : "cursor-pointer hover:border-bb-grau-dunkel hover:bg-bb-blau-25/50",
                        isDragging && !isBusy && "border-solid border-ink bg-bb-blau-25",
                    )}
                >
                    <span aria-hidden="true" className="mb-5 grid size-14 place-items-center rounded-xl bg-bb-blau-50">
                        {isBusy ? <LoaderCircle className="size-6 animate-spin" strokeWidth={1.75} /> : <Mail className="size-6" strokeWidth={1.75} />}
                    </span>
                    <div role="status">
                        <h2 className="text-xl leading-7 font-bold">
                            {isBusy ? (isReading ? t("offer.empty.readingTitle") : t(`offer.pipeline.tasks.${task}`)) : t("offer.empty.title")}
                        </h2>
                        {(!isBusy || isReading) && (
                            <p className="mx-auto mt-1.5 max-w-md text-sm leading-5 text-balance text-muted-foreground">
                                {isReading ? t("offer.empty.readingText") : t("offer.empty.text")}
                            </p>
                        )}
                    </div>
                    {!isBusy && (
                        <ActionButton variant="primary" className="mt-6 h-10 px-5">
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
                {/* The two fields end where the area above ends, the note stands below them at the same edge (Tim, 28.12.2026). */}
                <div className="mt-5 grid gap-x-4 gap-y-3 sm:grid-cols-2">
                    <SelectField
                        label={t("offer.toolbar.language")}
                        value={language}
                        disabled={isBusy}
                        onChange={setLanguage}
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
                        options={[{ value: AUTOMATIC, label: t("offer.empty.automatic") }, ...QuoteCurrencies.map((option) => ({ value: option, label: option }))]}
                    />
                    <p className="text-xs leading-4 text-muted-foreground sm:col-span-2">{t("offer.empty.automaticHint")}</p>
                </div>
            </section>
        </div>
    );
};
