import { useRef, useState } from "react";
import type { DragEvent, FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { ChevronDown, RefreshCw, Upload } from "lucide-react";
import { cn } from "cn";
import { ActionButton, Panel } from "@/components/offer/fields";
import { MAIL_FILE_TYPES, isMailFile } from "@/lib/mail-file";
import { AttachmentCategories, quoteDraftService } from "@/services/quote-draft";
import type { AttachmentCategory, ReceivedAttachment } from "@/services/quote-draft";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

const CATEGORY_CLASS_NAMES: Record<AttachmentCategory, string> = {
    [AttachmentCategories.REQUEST]: "bg-bb-blau-25",
    [AttachmentCategories.PRODUCT]: "bg-bb-gruen-25",
    [AttachmentCategories.LOGO]: "bg-bb-gelb-25",
    [AttachmentCategories.IRRELEVANT]: "bg-surface text-muted-foreground",
};

const extensionOf = (fileName: string): string => {
    const dot = fileName.lastIndexOf(".");
    return dot >= 0
        ? fileName
              .slice(dot + 1)
              .toUpperCase()
              .slice(0, 4)
        : "–";
};

// Images in the body of a mail that the tool set aside, mostly logos and icons of signatures: hidden unless asked for (Tim, 22.12.2026).
// One the salesperson placed stays in sight.
const isSignatureImage = (attachment: ReceivedAttachment): boolean =>
    attachment.inline && attachment.content_type.startsWith("image/") && attachment.category === AttachmentCategories.IRRELEVANT && attachment.category_source !== "salesperson";

interface Props {
    workspace: QuoteWorkspace;
}

export const InboxPanel: FunctionComponent<Props> = ({ workspace }) => {
    const { t } = useTranslation();
    const { extraction, task, attachmentsChanged } = workspace;
    const [isDragging, setIsDragging] = useState(false);
    const [fileError, setFileError] = useState<string | null>(null);
    const [showSignatureImages, setShowSignatureImages] = useState(false);
    const fileInput = useRef<HTMLInputElement>(null);
    const isBusy = task !== null;

    const takeFiles = (files: FileList | null) => {
        const file = files?.[0];
        if (file === undefined) {
            return;
        }
        if (!isMailFile(file)) {
            setFileError(t("offer.inbox.onlyMail"));
            return;
        }
        setFileError(null);
        void workspace.dropMail(file);
    };

    const onDrop = (event: DragEvent<HTMLDivElement>) => {
        event.preventDefault();
        setIsDragging(false);
        if (!isBusy) {
            takeFiles(event.dataTransfer.files);
        }
    };

    const mails = extraction?.mails ?? [];
    const hiddenImages = mails.flatMap((mail) => mail.attachments).filter(isSignatureImage).length;
    const categoryOptions = Object.values(AttachmentCategories).map((category) => ({ value: category, label: t(`offer.inbox.categories.${category}`) }));

    return (
        <Panel title={t("offer.inbox.label")}>
            <div
                role="button"
                tabIndex={0}
                onClick={() => !isBusy && fileInput.current?.click()}
                onKeyDown={(event) => (event.key === "Enter" || event.key === " ") && !isBusy && fileInput.current?.click()}
                onDragOver={(event) => {
                    event.preventDefault();
                    setIsDragging(true);
                }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={onDrop}
                className={cn(
                    "flex cursor-pointer items-start gap-2.5 rounded-lg border border-dashed border-bb-grau-hell bg-canvas p-2.5 transition-colors hover:border-bb-grau-dunkel",
                    isDragging && "border-ink bg-bb-blau-25",
                    isBusy && "cursor-wait opacity-60",
                )}
            >
                <span aria-hidden="true" className="grid size-10 shrink-0 place-items-center rounded-md border border-border bg-white">
                    <Upload className="size-4" />
                </span>
                <span className="flex min-w-0 flex-col gap-1">
                    <span className="text-sm leading-5 font-semibold">{mails.length === 0 ? t("offer.inbox.dropTitle") : t("offer.inbox.dropFurther")}</span>
                    <span className="text-xs leading-4 text-muted-foreground">{t("offer.inbox.dropHint")}</span>
                </span>
                <input ref={fileInput} type="file" accept={MAIL_FILE_TYPES} className="hidden" onChange={(event) => takeFiles(event.target.files)} />
            </div>
            {fileError !== null && <p className="text-xs text-destructive">{fileError}</p>}
            {mails.map((mail, mailIndex) => (
                <div key={mail.id} className="flex flex-col gap-1.5">
                    <div className="flex items-start gap-2.5 rounded-md bg-bb-blau-25 p-2.5">
                        <FileTag name={mail.file_name} />
                        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                            <div className="text-sm leading-5 font-medium [overflow-wrap:anywhere]">{mail.subject || mail.file_name}</div>
                            <div className="text-xs leading-4 [overflow-wrap:anywhere] text-muted-foreground">
                                {mailIndex === 0 ? t("offer.inbox.firstMail") : t("offer.inbox.furtherMail", { number: mailIndex + 1 })} · {mail.sender_name || mail.sender_email}
                            </div>
                        </div>
                    </div>
                    {mail.attachments
                        .filter((attachment) => showSignatureImages || !isSignatureImage(attachment))
                        .map((attachment) => (
                            <AttachmentRow
                                key={attachment.id}
                                attachment={attachment}
                                href={quoteDraftService.attachmentUrl(extraction?.id ?? "", attachment.id)}
                                options={categoryOptions}
                                disabled={isBusy}
                                onChange={(category) => void workspace.setAttachmentCategory(attachment.id, category)}
                            />
                        ))}
                </div>
            ))}
            {hiddenImages > 0 && (
                <div className="flex items-end justify-between gap-3 text-xs leading-4 text-muted-foreground">
                    <span>{t(showSignatureImages ? "offer.inbox.shownImages" : "offer.inbox.hiddenImages", { count: hiddenImages })}</span>
                    <button type="button" onClick={() => setShowSignatureImages((shown) => !shown)} className="cursor-pointer underline underline-offset-2 hover:text-ink">
                        {showSignatureImages ? t("offer.inbox.hideImages") : t("offer.inbox.showImages")}
                    </button>
                </div>
            )}
            {attachmentsChanged && (
                <div className="flex flex-col gap-2.5 rounded-md bg-bb-gelb-25 p-2.5 text-xs leading-4">
                    <span>{t("offer.inbox.changedHint")}</span>
                    <ActionButton onClick={() => void workspace.reextract()} disabled={isBusy}>
                        <RefreshCw />
                        {t("offer.inbox.reextract")}
                    </ActionButton>
                </div>
            )}
        </Panel>
    );
};

interface AttachmentRowProps {
    attachment: ReceivedAttachment;
    href: string;
    options: { value: string; label: string }[];
    disabled: boolean;
    onChange: (category: AttachmentCategory) => void;
}

const AttachmentRow: FunctionComponent<AttachmentRowProps> = ({ attachment, href, options, disabled, onChange }) => {
    const { t } = useTranslation();
    return (
        <div className={cn("flex items-start gap-2.5 rounded-md p-2.5", CATEGORY_CLASS_NAMES[attachment.category])}>
            <FileTag name={attachment.file_name} />
            {/* The type stands below the name, at the same edge: the name has the whole width and does not break after a few letters. */}
            <div className="flex min-w-0 flex-1 flex-col items-start gap-0.5">
                <a
                    href={href}
                    target="_blank"
                    rel="noreferrer"
                    className="max-w-full text-sm leading-5 [overflow-wrap:anywhere] hover:underline"
                    title={`${attachment.file_name}${attachment.reason ? ` · ${attachment.reason}` : ""}`}
                >
                    {attachment.file_name}
                </a>
                <span className="relative inline-flex">
                    <select
                        value={attachment.category}
                        disabled={disabled}
                        aria-label={t("offer.inbox.categoryLabel")}
                        title={attachment.category_source === "salesperson" ? t("offer.inbox.bySalesperson") : attachment.reason}
                        onChange={(event) => onChange(event.target.value as AttachmentCategory)}
                        className="field-sizing-content cursor-pointer appearance-none rounded-sm bg-transparent pr-4.5 text-xs leading-4 font-medium text-bb-grau-dunkel hover:text-ink hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-default"
                    >
                        {options.map((option) => (
                            <option key={option.value} value={option.value}>
                                {option.label}
                            </option>
                        ))}
                    </select>
                    <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-1/2 right-0 size-3.5 -translate-y-1/2" />
                </span>
            </div>
        </div>
    );
};

// The kind of file; all of them equally wide, so the names below each other start at one edge.
const FileTag: FunctionComponent<{ name: string }> = ({ name }) => (
    <span className="grid h-5 w-10 shrink-0 place-items-center rounded bg-ink text-[0.65rem] leading-none font-bold text-white">{extensionOf(name)}</span>
);
