import { useEffect, useSyncExternalStore } from "react";

// The quote run open in the offer view, for the top bar (KI-Kosten): its id and whether the tool is working on it.
export interface OpenRun {
    extractionId: string;
    isBusy: boolean;
}

let openRun: OpenRun | null = null;
const listeners = new Set<() => void>();

const setOpenRun = (run: OpenRun | null) => {
    if (openRun?.extractionId === run?.extractionId && openRun?.isBusy === run?.isBusy) {
        return;
    }
    openRun = run;
    listeners.forEach((listener) => listener());
};

const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
};

export const useOpenRun = (): OpenRun | null => useSyncExternalStore(subscribe, () => openRun);

// Called by the offer view; leaving the view clears the run.
export const usePublishOpenRun = (extractionId: string | null, isBusy: boolean) => {
    useEffect(() => {
        setOpenRun(extractionId === null ? null : { extractionId, isBusy });
    }, [extractionId, isBusy]);
    useEffect(() => () => setOpenRun(null), []);
};
