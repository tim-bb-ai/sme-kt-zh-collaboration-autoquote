import { useEffect, useRef, useState } from "react";
import type { FunctionComponent } from "react";
import { DownloadIcon, FileIcon, LoaderCircleIcon, RotateCcwIcon, UploadIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { tileColour } from "@/components/admin/tile-colours";
import { Button } from "@/components/ui/button";
import { extensionsService } from "@/services/extensions";
import type { DocumentSlotStatus } from "@/services/extensions";

const getErrorDetail = (error: unknown): string => (error instanceof Error ? error.message : String(error));
const formatDate = (value: string): string => (value ? new Date(value).toLocaleString("de-CH", { dateStyle: "medium", timeStyle: "short" }) : "");
const formatSize = (bytes: number): string => (bytes >= 1_000_000 ? `${(bytes / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1000))} KB`);

// The documents the tool reads (lists, tables) and that are replaced now and then (Tim, 07.12.2026). Which ones there are comes from
// the local data folder; a replaced file goes to the archive and can be taken back.
export const DocumentSlotsPanel: FunctionComponent = () => {
    const { t } = useTranslation();
    const [documents, setDocuments] = useState<DocumentSlotStatus[] | null>(null);
    const [busy, setBusy] = useState<string | null>(null);
    const [message, setMessage] = useState<{ isError: boolean; text: string } | null>(null);

    useEffect(() => {
        extensionsService
            .getDocuments()
            .then(setDocuments)
            .catch((error: unknown) => {
                setDocuments([]);
                setMessage({ isError: true, text: t("admin.documentSlots.loadError", { detail: getErrorDetail(error) }) });
            });
    }, []);

    const run = async (documentId: string, action: () => Promise<DocumentSlotStatus>, done: string) => {
        setBusy(documentId);
        setMessage(null);
        try {
            const status = await action();
            setDocuments((current) => (current ?? []).map((document) => (document.id === status.id ? status : document)));
            setMessage({ isError: false, text: done });
        } catch (error: unknown) {
            setMessage({ isError: true, text: t("admin.documentSlots.error", { detail: getErrorDetail(error) }) });
        } finally {
            setBusy(null);
        }
    };

    return (
        <div className="flex min-w-0 flex-1 flex-col gap-6">
            <AdminPageHeader title={t("admin.documentSlots.title")} description={t("admin.documentSlots.description")} />
            {message !== null && <p className={message.isError ? "text-sm text-destructive" : "text-sm text-muted-foreground"}>{message.text}</p>}
            {documents === null ? (
                <LoaderCircleIcon className="size-5 animate-spin text-muted-foreground" />
            ) : documents.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("admin.documentSlots.none")}</p>
            ) : (
                <div className="flex flex-col gap-3">
                    {documents.map((document, index) => (
                        <DocumentRow
                            key={document.id}
                            document={document}
                            tileClassName={tileColour(index)}
                            isBusy={busy === document.id}
                            onReplace={(file) =>
                                void run(document.id, () => extensionsService.replaceDocument(document.id, file), t("admin.documentSlots.replaced", { name: document.label }))
                            }
                            onRestore={(version) =>
                                void run(document.id, () => extensionsService.restoreDocument(document.id, version), t("admin.documentSlots.restored", { name: document.label }))
                            }
                        />
                    ))}
                </div>
            )}
        </div>
    );
};

interface RowProps {
    document: DocumentSlotStatus;
    tileClassName: string;
    isBusy: boolean;
    onReplace: (file: File) => void;
    onRestore: (version: string) => void;
}

const DocumentRow: FunctionComponent<RowProps> = ({ document, tileClassName, isBusy, onReplace, onRestore }) => {
    const { t } = useTranslation();
    const input = useRef<HTMLInputElement>(null);
    const [showArchive, setShowArchive] = useState(false);

    return (
        <div className="flex flex-col gap-4 rounded-xl border border-border bg-card p-4 shadow-panel">
            <div className="flex flex-wrap items-start gap-3">
                <span aria-hidden="true" className={cn("flex size-9 shrink-0 items-center justify-center rounded-md text-ink", tileClassName)}>
                    <FileIcon className="size-[1.15rem]" />
                </span>
                <div className="flex min-w-0 flex-[1_1_320px] flex-col gap-0.5">
                    <span className="text-sm leading-5 font-semibold break-words">{document.label}</span>
                    <span className="text-xs leading-4 break-words text-muted-foreground">
                        {document.exists
                            ? t("admin.documentSlots.current", { file: document.file_name, date: formatDate(document.modified_at), size: formatSize(document.size) })
                            : t("admin.documentSlots.missing", { file: document.file_name })}
                    </span>
                    {document.note && <span className="text-xs leading-4 break-words text-muted-foreground">{document.note}</span>}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    {document.exists && (
                        <Button variant="outline" size="sm" asChild>
                            <a href={extensionsService.documentUrl(document.id)} download>
                                <DownloadIcon />
                                {t("admin.documentSlots.download")}
                            </a>
                        </Button>
                    )}
                    <Button size="sm" disabled={isBusy} onClick={() => input.current?.click()}>
                        {isBusy ? <LoaderCircleIcon className="animate-spin" /> : <UploadIcon />}
                        {t("admin.documentSlots.replace")}
                    </Button>
                    <input
                        ref={input}
                        type="file"
                        className="hidden"
                        accept={document.accept.join(",")}
                        onChange={(event) => {
                            const file = event.target.files?.[0];
                            event.target.value = "";
                            if (file !== undefined) {
                                onReplace(file);
                            }
                        }}
                    />
                    {document.archive.length > 0 && (
                        <Button variant="ghost" size="sm" onClick={() => setShowArchive((shown) => !shown)}>
                            <RotateCcwIcon />
                            {t("admin.documentSlots.archive", { count: document.archive.length })}
                        </Button>
                    )}
                </div>
            </div>
            {showArchive && (
                <ul className="ml-12 flex flex-col gap-2 border-t border-border pt-3">
                    {document.archive.map((version) => (
                        <li key={version.name} className="flex flex-wrap items-center gap-3 text-xs leading-4">
                            <span className="min-w-0 flex-1 break-words">
                                {version.name} · {formatDate(version.archived_at)} · {formatSize(version.size)}
                            </span>
                            <Button variant="outline" size="sm" disabled={isBusy} onClick={() => onRestore(version.name)}>
                                {t("admin.documentSlots.restore")}
                            </Button>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
};
