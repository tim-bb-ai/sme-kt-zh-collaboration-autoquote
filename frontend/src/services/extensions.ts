import { ApiClient } from "@/services/api";

// A button of a local extension next to the P-Konfig; its page opens in a window of the tool. The extensions and their names live only
// in the local data folder (see backend auto_quote/extensions.py).
export interface ExtensionPanel {
    id: string;
    label: string;
    // "{extraction_id}" and "{position_id}" are filled in; relative to the API.
    url: string;
    hint: string;
}

// A document of the admin area that the tool reads and that is replaced now and then (lists, tables); the old file goes to the archive.
export interface ArchivedVersion {
    name: string;
    archived_at: string;
    size: number;
}

export interface DocumentSlotStatus {
    id: string;
    label: string;
    file_name: string;
    accept: string[];
    note: string;
    exists: boolean;
    size: number;
    modified_at: string;
    archive: ArchivedVersion[];
}

class ExtensionsService extends ApiClient {
    getPanels(): Promise<ExtensionPanel[]> {
        return this.get<ExtensionPanel[]>("/extensions/panels");
    }

    getDocuments(): Promise<DocumentSlotStatus[]> {
        return this.get<DocumentSlotStatus[]>("/admin/documents");
    }

    replaceDocument(documentId: string, file: File): Promise<DocumentSlotStatus> {
        const form = new FormData();
        form.append("file", file);
        return this.putForm<DocumentSlotStatus>(`/admin/documents/${encodeURIComponent(documentId)}`, form);
    }

    restoreDocument(documentId: string, version: string): Promise<DocumentSlotStatus> {
        return this.post<DocumentSlotStatus>(`/admin/documents/${encodeURIComponent(documentId)}/restore/${encodeURIComponent(version)}`);
    }

    documentUrl(documentId: string): string {
        return `${this.basePath()}/admin/documents/${encodeURIComponent(documentId)}/file`;
    }

    panelUrl(panel: ExtensionPanel, extractionId: string, positionId: string): string {
        const path = panel.url.replace("{extraction_id}", encodeURIComponent(extractionId)).replace("{position_id}", encodeURIComponent(positionId));
        return `${this.basePath()}${path}`;
    }
}

export const extensionsService = new ExtensionsService();
