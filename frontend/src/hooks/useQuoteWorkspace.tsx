import { useCallback, useEffect, useRef, useState } from "react";
import { QuoteLanguages, ReplyLanguages } from "@/services/extraction";
import type { Extraction, QuoteCalculation, QuoteLanguage, SalesAnswer } from "@/services/extraction";
import { quoteDraftService } from "@/services/quote-draft";
import type {
    AttachmentCategory,
    DraftPositionInput,
    DraftPositionUpdate,
    HandoverConfirmation,
    InstructionResult,
    QuoteCurrency,
    QuoteDraft,
    QuoteDraftUpdate,
    SampleOrderInput,
} from "@/services/quote-draft";
import { downloadFile } from "@/lib/download";

// What runs in the background right now; the left column shows it in the AI steps.
export const WorkspaceTasks = {
    READING_MAIL: "readingMail",
    CREATING_EMPTY: "creatingEmpty",
    ADDING_MAIL: "addingMail",
    REEXTRACTING: "reextracting",
    ANSWERING: "answering",
    LOADING: "loading",
    TRANSLATING: "translating",
    PREPARING_PDF: "preparingPdf",
    PREPARING_MAIL: "preparingMail",
    PREPARING_LAYOUT: "preparingLayout",
} as const;

export type WorkspaceTask = (typeof WorkspaceTasks)[keyof typeof WorkspaceTasks];

// Language and currency chosen before the quote exists; undefined leaves them as the customer's mail has them (else German and CHF).
export interface QuoteStart {
    language?: QuoteLanguage;
    currency?: QuoteCurrency;
}

export interface QuoteWorkspace {
    extraction: Extraction | null;
    draft: QuoteDraft | null;
    calculation: QuoteCalculation | null;
    task: WorkspaceTask | null;
    isSaving: boolean;
    error: string | null;
    attachmentsChanged: boolean;
    dismissError: () => void;
    dropMail: (file: File, start?: QuoteStart) => Promise<void>;
    // Starts a quote without a customer mail (Tim, 24.12.2026); a mail can still be dropped later.
    createEmpty: (start?: QuoteStart) => Promise<void>;
    reextract: () => Promise<void>;
    // Missing details the salesperson answers himself (e.g. sizes after a call to the customer).
    answerMissing: (answers: SalesAnswer[]) => Promise<void>;
    setAttachmentCategory: (attachmentId: string, category: AttachmentCategory) => Promise<void>;
    updateDraft: (update: QuoteDraftUpdate) => Promise<void>;
    // Language of the customer documents (PDF, reply mail); the view stays German.
    setLanguage: (language: QuoteLanguage) => Promise<void>;
    resetDraft: () => Promise<void>;
    addPosition: (input: DraftPositionInput) => Promise<void>;
    updatePosition: (positionId: string, update: DraftPositionUpdate) => Promise<void>;
    deletePosition: (positionId: string) => Promise<void>;
    // «Nebenkosten ausweisen»: the one-off costs of the position as a position of their own right below it.
    showAncillary: (positionId: string) => Promise<void>;
    movePosition: (positionId: string, offset: number) => Promise<void>;
    // «Anweisung an das Tool»: does the instruction on the positions and shows the saved draft; null when it failed (the error shows).
    runInstruction: (text: string) => Promise<Omit<InstructionResult, "draft"> | null>;
    setReviewItemResolved: (itemId: string, resolved: boolean) => Promise<void>;
    openPdf: () => Promise<void>;
    downloadReplyMail: () => Promise<void>;
    // The project for layout proposals as a JSON file for the AI assistant that creates it in the CRM.
    downloadLayoutProject: () => Promise<void>;
    // The sample order to the sample store as an Outlook draft (.eml) with its table, filled with the quote's articles or empty.
    openSampleOrder: (order: SampleOrderInput) => Promise<void>;
    // Hands the quote over to enventa; true when the package was written.
    handOver: (confirm: HandoverConfirmation) => Promise<boolean>;
    // Loads the draft and its calculation again, e.g. after a page of a local extension changed a position.
    reload: () => Promise<void>;
}

const errorText = (error: unknown): string => (error instanceof Error ? error.message : String(error));

export const useQuoteWorkspace = (extractionId: string | undefined, onRunCreated: (id: string) => void): QuoteWorkspace => {
    const [extraction, setExtraction] = useState<Extraction | null>(null);
    const [draft, setDraft] = useState<QuoteDraft | null>(null);
    const [calculation, setCalculation] = useState<QuoteCalculation | null>(null);
    const [task, setTask] = useState<WorkspaceTask | null>(null);
    const [savingCount, setSavingCount] = useState(0);
    const [error, setError] = useState<string | null>(null);
    const [attachmentsChanged, setAttachmentsChanged] = useState(false);
    // Calculations can come back out of order; only the newest is kept.
    const calculationRequest = useRef(0);

    const refreshCalculation = useCallback((id: string) => {
        const request = ++calculationRequest.current;
        quoteDraftService
            .getCalculation(id)
            .then((result) => request === calculationRequest.current && setCalculation(result))
            .catch(() => request === calculationRequest.current && setCalculation(null));
    }, []);

    const showDraft = useCallback(
        (id: string, nextDraft: QuoteDraft) => {
            setDraft(nextDraft);
            refreshCalculation(id);
        },
        [refreshCalculation],
    );

    const loadRun = useCallback(
        async (id: string) => {
            const [run, runDraft] = await Promise.all([quoteDraftService.getExtraction(id), quoteDraftService.getDraft(id)]);
            setExtraction(run);
            showDraft(id, runDraft);
        },
        [showDraft],
    );

    useEffect(() => {
        if (extractionId === undefined) {
            setExtraction(null);
            setDraft(null);
            setCalculation(null);
            return;
        }
        if (extraction?.id === extractionId) {
            return;
        }
        setTask(WorkspaceTasks.LOADING);
        loadRun(extractionId)
            .catch((loadError: unknown) => setError(errorText(loadError)))
            .finally(() => setTask(null));
        // Only a new id loads the run again; the actions below keep it up to date.
    }, [extractionId]);

    const runTask = useCallback(async (nextTask: WorkspaceTask, action: () => Promise<void>) => {
        setTask(nextTask);
        setError(null);
        try {
            await action();
        } catch (taskError) {
            setError(errorText(taskError));
        } finally {
            setTask(null);
        }
    }, []);

    // Edits of the draft are short; they run one after another and keep the view usable.
    const save = useCallback(
        async (action: (id: string) => Promise<QuoteDraft>) => {
            if (extraction === null) {
                return;
            }
            setSavingCount((count) => count + 1);
            setError(null);
            try {
                showDraft(extraction.id, await action(extraction.id));
            } catch (saveError) {
                setError(errorText(saveError));
            } finally {
                setSavingCount((count) => count - 1);
            }
        },
        [extraction, showDraft],
    );

    // Shows a new run; what was chosen before it existed is set once it is open, so an error there does not hide the quote.
    const openNewRun = useCallback(
        async (run: Extraction, { language, currency }: QuoteStart) => {
            const runDraft = await quoteDraftService.getDraft(run.id);
            setExtraction(run);
            showDraft(run.id, runDraft);
            setAttachmentsChanged(false);
            onRunCreated(run.id);
            const update: QuoteDraftUpdate = {
                ...(language !== undefined && language !== runDraft.language ? { language } : {}),
                ...(currency !== undefined && currency !== runDraft.currency ? { currency } : {}),
            };
            if (Object.keys(update).length > 0) {
                showDraft(run.id, await quoteDraftService.updateDraft(run.id, update));
            }
        },
        [onRunCreated, showDraft],
    );

    const dropMail = useCallback(
        async (file: File, start: QuoteStart = {}) => {
            if (extraction === null) {
                await runTask(WorkspaceTasks.READING_MAIL, async () => {
                    await openNewRun(await quoteDraftService.createFromMail(file, ReplyLanguages.SAME_AS_MESSAGE), start);
                });
                return;
            }
            await runTask(WorkspaceTasks.ADDING_MAIL, async () => {
                const run = await quoteDraftService.addMail(extraction.id, file);
                setExtraction(run);
                showDraft(run.id, await quoteDraftService.getDraft(run.id));
            });
        },
        [extraction, openNewRun, runTask, showDraft],
    );

    const createEmpty = useCallback(
        (start: QuoteStart = {}) => runTask(WorkspaceTasks.CREATING_EMPTY, async () => openNewRun(await quoteDraftService.createEmpty(), start)),
        [openNewRun, runTask],
    );

    const reextract = useCallback(async () => {
        if (extraction === null) {
            return;
        }
        await runTask(WorkspaceTasks.REEXTRACTING, async () => {
            const run = await quoteDraftService.reextract(extraction.id);
            setExtraction(run);
            showDraft(run.id, await quoteDraftService.getDraft(run.id));
            setAttachmentsChanged(false);
        });
    }, [extraction, runTask, showDraft]);

    const answerMissing = useCallback(
        async (answers: SalesAnswer[]) => {
            if (extraction === null) {
                return;
            }
            await runTask(WorkspaceTasks.ANSWERING, async () => {
                const run = await quoteDraftService.answerMissing(extraction.id, answers);
                setExtraction(run);
                showDraft(run.id, await quoteDraftService.getDraft(run.id));
            });
        },
        [extraction, runTask, showDraft],
    );

    const setAttachmentCategory = useCallback(
        async (attachmentId: string, category: AttachmentCategory) => {
            if (extraction === null) {
                return;
            }
            try {
                setExtraction(await quoteDraftService.updateAttachment(extraction.id, attachmentId, category));
                setAttachmentsChanged(true);
            } catch (updateError) {
                setError(errorText(updateError));
            }
        },
        [extraction],
    );

    const movePosition = useCallback(
        async (positionId: string, offset: number) => {
            if (draft === null) {
                return;
            }
            const ids = draft.positions.map((position) => position.id);
            const index = ids.indexOf(positionId);
            const target = index + offset;
            if (index < 0 || target < 0 || target >= ids.length) {
                return;
            }
            [ids[index], ids[target]] = [ids[target], ids[index]];
            await save((id) => quoteDraftService.orderPositions(id, ids));
        },
        [draft, save],
    );

    // Another language than German translates the texts right away (a few seconds), so the PDF preview that follows is quick.
    const setLanguage = useCallback(
        async (language: QuoteLanguage) => {
            if (extraction === null) {
                return;
            }
            if (language === QuoteLanguages.GERMAN) {
                await save((id) => quoteDraftService.updateDraft(id, { language }));
                return;
            }
            await runTask(WorkspaceTasks.TRANSLATING, async () => {
                showDraft(extraction.id, await quoteDraftService.updateDraft(extraction.id, { language }));
            });
        },
        [extraction, runTask, save, showDraft],
    );

    // PDF and reply mail may first translate texts changed since (see setLanguage); the AI steps show that it is under way.
    const openPdf = useCallback(async () => {
        if (extraction === null) {
            return;
        }
        await runTask(WorkspaceTasks.PREPARING_PDF, async () => {
            const file = await quoteDraftService.getQuotePdf(extraction.id);
            const url = URL.createObjectURL(file.blob);
            window.open(url, "_blank", "noopener");
            setTimeout(() => URL.revokeObjectURL(url), 60_000);
        });
    }, [extraction, runTask]);

    const downloadReplyMail = useCallback(async () => {
        if (extraction === null) {
            return;
        }
        await runTask(WorkspaceTasks.PREPARING_MAIL, async () => {
            const file = await quoteDraftService.getFollowUpEml(extraction.id);
            downloadFile(file.blob, file.fileName);
        });
    }, [extraction, runTask]);

    const downloadLayoutProject = useCallback(async () => {
        if (extraction === null) {
            return;
        }
        await runTask(WorkspaceTasks.PREPARING_LAYOUT, async () => {
            const file = await quoteDraftService.getLayoutProject(extraction.id);
            downloadFile(file.blob, file.fileName);
        });
    }, [extraction, runTask]);

    const openSampleOrder = useCallback(
        async (order: SampleOrderInput) => {
            if (extraction === null) {
                return;
            }
            await runTask(WorkspaceTasks.PREPARING_MAIL, async () => {
                const file = await quoteDraftService.createSampleOrderEml(extraction.id, order);
                downloadFile(file.blob, file.fileName);
            });
        },
        [extraction, runTask],
    );

    const handOver = useCallback(
        async (confirm: HandoverConfirmation): Promise<boolean> => {
            if (extraction === null) {
                return false;
            }
            setSavingCount((count) => count + 1);
            setError(null);
            try {
                showDraft(extraction.id, await quoteDraftService.handOver(extraction.id, confirm));
                return true;
            } catch (handOverError) {
                setError(errorText(handOverError));
                return false;
            } finally {
                setSavingCount((count) => count - 1);
            }
        },
        [extraction, showDraft],
    );

    const runInstruction = useCallback(
        async (text: string): Promise<Omit<InstructionResult, "draft"> | null> => {
            if (extraction === null) {
                return null;
            }
            setSavingCount((count) => count + 1);
            setError(null);
            try {
                const { draft: nextDraft, ...result } = await quoteDraftService.runInstruction(extraction.id, text);
                showDraft(extraction.id, nextDraft);
                return result;
            } catch (runError) {
                setError(errorText(runError));
                return null;
            } finally {
                setSavingCount((count) => count - 1);
            }
        },
        [extraction, showDraft],
    );

    return {
        extraction,
        draft,
        calculation,
        task,
        isSaving: savingCount > 0,
        error,
        attachmentsChanged,
        dismissError: () => setError(null),
        dropMail,
        createEmpty,
        reextract,
        answerMissing,
        setAttachmentCategory,
        updateDraft: (update) => save((id) => quoteDraftService.updateDraft(id, update)),
        setLanguage,
        resetDraft: () => save((id) => quoteDraftService.resetDraft(id)),
        addPosition: (input) => save((id) => quoteDraftService.addPosition(id, input)),
        updatePosition: (positionId, update) => save((id) => quoteDraftService.updatePosition(id, positionId, update)),
        deletePosition: (positionId) => save((id) => quoteDraftService.deletePosition(id, positionId)),
        showAncillary: (positionId) => save((id) => quoteDraftService.showAncillary(id, positionId)),
        movePosition,
        runInstruction,
        setReviewItemResolved: (itemId, resolved) => save((id) => quoteDraftService.updateReviewItem(id, itemId, resolved)),
        openPdf,
        downloadReplyMail,
        downloadLayoutProject,
        openSampleOrder,
        handOver,
        reload: () => save((id) => quoteDraftService.getDraft(id)),
    };
};
