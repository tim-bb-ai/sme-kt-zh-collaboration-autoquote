import { useState } from "react";
import type { FunctionComponent, KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { LoaderCircle, Sparkles, X } from "lucide-react";
import { ActionButton, AutoTextarea, PanelLabel } from "@/components/offer/fields";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import type { InstructionResult } from "@/services/quote-draft";

// «Anweisung an das Tool» (Tim, 09.12.2026): an empty field for any instruction on the positions; Enter carries it out and saves it at
// once, then the tool says what it changed. What does not concern the positions it does not do; prices are calculated by code. It
// stands between the header data and the positions, in Blau 50 % (Tim, 09.12.2026).
export const InstructionPanel: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const [text, setText] = useState("");
    const [result, setResult] = useState<Omit<InstructionResult, "draft"> | null>(null);
    const [isRunning, setIsRunning] = useState(false);
    const canSend = text.trim() !== "" && !isRunning && workspace.draft !== null;

    const send = async () => {
        if (!canSend) {
            return;
        }
        setIsRunning(true);
        setResult(null);
        try {
            const done = await workspace.runInstruction(text.trim());
            setResult(done);
            if (done !== null && done.changes.length > 0) {
                setText("");
            }
        } finally {
            setIsRunning(false);
        }
    };

    const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
        if (event.key === "Enter" && !event.shiftKey) {
            event.preventDefault();
            void send();
        }
    };

    return (
        <section className="flex flex-col gap-3 rounded-xl border border-border bg-bb-blau-50 p-4 shadow-panel">
            <PanelLabel>{t("offer.instruction.label")}</PanelLabel>
            <AutoTextarea
                value={text}
                rows={2}
                aria-label={t("offer.instruction.label")}
                disabled={isRunning}
                onChange={(event) => setText(event.target.value)}
                onKeyDown={onKeyDown}
            />
            <div className="flex flex-wrap items-center gap-3">
                <ActionButton onClick={() => void send()} disabled={!canSend}>
                    {isRunning ? <LoaderCircle className="animate-spin" /> : <Sparkles />}
                    {t("offer.instruction.send")}
                </ActionButton>
                <span className="text-xs text-muted-foreground">{isRunning ? t("offer.instruction.running") : t("offer.instruction.hint")}</span>
            </div>
            {result !== null && (
                <div className="flex items-start gap-3 rounded-md bg-white px-3 py-3 text-sm">
                    <div className="flex flex-1 flex-col gap-3">
                        {result.changes.length > 0 ? <ResultList title={t("offer.instruction.changed")} items={result.changes} /> : <div>{t("offer.instruction.nothing")}</div>}
                        {result.rejected.length > 0 && <ResultList title={t("offer.instruction.rejected")} items={result.rejected} />}
                        {result.questions.length > 0 && <ResultList title={t("offer.instruction.questions")} items={result.questions} />}
                    </div>
                    <button type="button" onClick={() => setResult(null)} aria-label={t("common.dismiss")} className="cursor-pointer">
                        <X className="size-4" />
                    </button>
                </div>
            )}
        </section>
    );
};

const ResultList: FunctionComponent<{ title: string; items: string[] }> = ({ title, items }) => (
    <div className="flex flex-col gap-1">
        <div className="font-semibold">{title}</div>
        <ul className="flex list-disc flex-col gap-0.5 pl-5">
            {items.map((item, index) => (
                <li key={index}>{item}</li>
            ))}
        </ul>
    </div>
);
