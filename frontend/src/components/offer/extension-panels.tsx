import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { PanelsTopLeft, X } from "lucide-react";
import { ActionButton } from "@/components/offer/fields";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { extensionsService } from "@/services/extensions";
import type { ExtensionPanel } from "@/services/extensions";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The page of an extension asks the tool to close its window with this message (window.parent.postMessage).
const CLOSE_MESSAGE = "extension-panel-close";

// The panels are the same for every position: read once. A failed read (e.g. while the backend restarts) is not kept, so a later
// retry asks again.
const RETRY_MS = 5000;
let panelsRequest: Promise<ExtensionPanel[]> | null = null;
const loadPanels = (): Promise<ExtensionPanel[]> => {
    panelsRequest ??= extensionsService.getPanels().catch((error: unknown) => {
        panelsRequest = null;
        throw error;
    });
    return panelsRequest;
};

interface Props {
    positionId: string;
    workspace: QuoteWorkspace;
}

// Buttons of the local extensions next to the P-Konfig (none without extensions). A page opens in a window over the view; when it
// closes, the draft is loaded again, as the page may have changed the position.
export const ExtensionPanels: FunctionComponent<Props> = ({ positionId, workspace }) => {
    const { t } = useTranslation();
    const [panels, setPanels] = useState<ExtensionPanel[]>([]);
    const [open, setOpen] = useState<ExtensionPanel | null>(null);

    useEffect(() => {
        let active = true;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const read = () => {
            loadPanels()
                .then((result) => {
                    if (active) {
                        setPanels(result);
                    }
                })
                .catch(() => {
                    if (active) {
                        timer = setTimeout(read, RETRY_MS);
                    }
                });
        };
        read();
        return () => {
            active = false;
            clearTimeout(timer);
        };
    }, []);

    useEffect(() => {
        if (open === null) {
            return;
        }
        const onMessage = (event: MessageEvent) => {
            if (event.origin === window.location.origin && event.data === CLOSE_MESSAGE) {
                close();
            }
        };
        window.addEventListener("message", onMessage);
        return () => window.removeEventListener("message", onMessage);
    }, [open]);

    const close = () => {
        setOpen(null);
        void workspace.reload();
    };

    if (panels.length === 0 || workspace.extraction === null) {
        return null;
    }
    const extractionId = workspace.extraction.id;
    return (
        <>
            {panels.map((panel) => (
                <ActionButton key={panel.id} onClick={() => setOpen(panel)} title={panel.hint || panel.label}>
                    <PanelsTopLeft />
                    {panel.label}
                </ActionButton>
            ))}
            {open !== null && (
                <Dialog open onOpenChange={(isOpen) => !isOpen && close()}>
                    <DialogContent className="flex h-[calc(100vh-2rem)] max-h-none w-[calc(100vw-2rem)] max-w-none flex-col gap-0 overflow-hidden bg-surface p-0 sm:max-w-none sm:p-0">
                        <div className="flex items-center justify-between gap-4 border-b border-border bg-white px-5 py-3">
                            <div className="min-w-0">
                                <DialogTitle className="text-base leading-6 font-bold">{open.label}</DialogTitle>
                                <DialogDescription className="text-xs leading-4 text-muted-foreground">{t("offer.extensions.hint")}</DialogDescription>
                            </div>
                            <DialogClose asChild>
                                <button type="button" aria-label={t("common.close")} className="cursor-pointer rounded-md p-2 hover:bg-surface">
                                    <X className="size-4" />
                                </button>
                            </DialogClose>
                        </div>
                        <iframe title={open.label} src={extensionsService.panelUrl(open, extractionId, positionId)} className="min-h-0 w-full flex-1 border-0 bg-white" />
                    </DialogContent>
                </Dialog>
            )}
        </>
    );
};
