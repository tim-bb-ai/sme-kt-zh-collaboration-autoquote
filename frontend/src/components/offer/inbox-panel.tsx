import { useRef, useState } from "react";
import type { DragEvent, FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { RefreshCw, Upload } from "lucide-react";
import { cn } from "cn";
import { ActionButton, Panel, PanelLabel } from "@/components/offer/fields";
import { AttachmentCategories, quoteDraftService } from "@/services/quote-draft";
import type { AttachmentCategory, ReceivedAttachment } from "@/services/quote-draft";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

const MAIL_EXTENSIONS = [".msg", ".eml"];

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

const isMailFile = (file: File): boolean => MAIL_EXTENSIONS.some((extension) => file.name.toLowerCase().endsWith(extension));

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
        <Panel className="flex flex-col gap-3">
            <PanelLabel>{t("offer.inbox.label")}</PanelLabel>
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
                    "flex cursor-pointer flex-col items-center gap-1.5 rounded-lg border-2 border-dashed border-bb-grau-hell px-3 py-5 text-center transition-colors",
                    isDragging && "border-ink bg-bb-blau-25",
                    isBusy && "cursor-wait opacity-60",
                )}
            >
                <Upload className="size-5" />
                <span className="text-sm font-semibold">{extraction === null ? t("offer.inbox.dropTitle") : t("offer.inbox.dropFurther")}</span>
                <span className="text-xs text-muted-foreground">{t("offer.inbox.dropHint")}</span>
                <input ref={fileInput} type="file" accept={MAIL_EXTENSIONS.join(",")} className="hidden" onChange={(event) => takeFiles(event.target.files)} />
            </div>
            {fileError !== null && <p className="text-xs text-destructive">{fileError}</p>}
            {mails.map((mail, mailIndex) => (
                <div key={mail.id} className="flex flex-col gap-1.5">
                    <div className="flex items-start gap-2 rounded-md bg-bb-blau-25 px-2 py-1.5">
                        <span className="mt-0.5 rounded bg-ink px-1.5 py-0.5 text-[0.65rem] font-bold text-white">{extensionOf(mail.file_name)}</span>
                        <div className="min-w-0 flex-1">
                            <div className="text-sm font-medium [overflow-wrap:anywhere]">{mail.subject || mail.file_name}</div>
                            <div className="text-xs [overflow-wrap:anywhere] text-muted-foreground">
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
                <div className="flex items-center justify-between gap-2 px-2 text-xs text-muted-foreground">
                    <span>{t(showSignatureImages ? "offer.inbox.shownImages" : "offer.inbox.hiddenImages", { count: hiddenImages })}</span>
                    <button type="button" onClick={() => setShowSignatureImages((shown) => !shown)} className="cursor-pointer underline underline-offset-2 hover:text-ink">
                        {showSignatureImages ? t("offer.inbox.hideImages") : t("offer.inbox.showImages")}
                    </button>
                </div>
            )}
            {attachmentsChanged && (
                <div className="flex flex-col gap-2 rounded-md bg-bb-gelb-25 p-2.5 text-xs">
                    <span>{t("offer.inbox.changedHint")}</span>
                    <ActionButton onClick={() => void workspace.reextract()} disabled={isBusy} className="self-start">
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
        <div className={cn("flex items-start gap-2 rounded-md px-2 py-1.5", CATEGORY_CLASS_NAMES[attachment.category])}>
            <span className="mt-0.5 rounded bg-ink px-1.5 py-0.5 text-[0.65rem] font-bold text-white">{extensionOf(attachment.file_name)}</span>
            <a
                href={href}
                target="_blank"
                rel="noreferrer"
                className="min-w-0 flex-1 text-sm [overflow-wrap:anywhere] hover:underline"
                title={`${attachment.file_name}${attachment.reason ? ` · ${attachment.reason}` : ""}`}
            >
                {attachment.file_name}
            </a>
            <select
                value={attachment.category}
                disabled={disabled}
                aria-label={t("offer.inbox.categoryLabel")}
                title={attachment.category_source === "salesperson" ? t("offer.inbox.bySalesperson") : attachment.reason}
                onChange={(event) => onChange(event.target.value as AttachmentCategory)}
                className="max-w-[7.5rem] shrink-0 cursor-pointer rounded border border-transparent bg-white/70 px-1 py-0.5 text-xs font-medium hover:border-input"
            >
                {options.map((option) => (
                    <option key={option.value} value={option.value}>
                        {option.label}
                    </option>
                ))}
            </select>
        </div>
    );
};
