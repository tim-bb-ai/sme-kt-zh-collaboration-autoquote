import { useState } from "react";
import type { FormEvent, FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Check, LoaderCircle } from "lucide-react";
import { cn } from "cn";
import { ActionButton, Panel, PanelLabel } from "@/components/offer/fields";
import { FieldStatuses, FollowUpTypes } from "@/services/extraction";
import type { ExtractedField, SalesAnswer } from "@/services/extraction";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

const MISSING_STATUSES: string[] = [FieldStatuses.MISSING, FieldStatuses.PARTIAL];

type StepState = "done" | "warning" | "open";

const Step: FunctionComponent<{ state: StepState; marker?: ReactNode; children: ReactNode }> = ({ state, marker, children }) => (
    <li className="flex items-start gap-2.5 text-sm">
        <span
            className={cn(
                "mt-px flex size-5 shrink-0 items-center justify-center rounded-full text-[0.7rem] font-bold",
                state === "done" && "bg-bb-gruen",
                state === "warning" && "bg-bb-lachs",
                state === "open" && "border border-bb-grau-hell",
            )}
        >
            {marker ?? (state === "done" ? <Check className="size-3" strokeWidth={3} /> : null)}
        </span>
        <span className="min-w-0">{children}</span>
    </li>
);

// The missing details answered by the salesperson, e.g. after a call to the customer.
const SalesAnswerForm: FunctionComponent<{ fields: ExtractedField[]; disabled: boolean; onSubmit: (answers: SalesAnswer[]) => void }> = ({ fields, disabled, onSubmit }) => {
    const { t } = useTranslation();
    const [values, setValues] = useState<Record<string, string>>({});
    const answers = fields.map((field) => ({ key: field.key, label: field.label, value: values[field.key] ?? "" })).filter((answer) => answer.value.trim() !== "");

    const submit = (event: FormEvent) => {
        event.preventDefault();
        if (answers.length > 0) {
            onSubmit(answers);
        }
    };

    return (
        <li className="ml-7">
            <form onSubmit={submit} className="flex flex-col gap-2 rounded-md bg-bb-lachs-25 px-3 py-2.5">
                <span className="text-xs font-semibold">{t("offer.pipeline.answerTitle")}</span>
                <span className="text-xs text-muted-foreground">{t("offer.pipeline.answerHint")}</span>
                {fields.map((field) => (
                    <label key={field.key} className="flex flex-col gap-1">
                        <span className="text-xs">{field.label}</span>
                        <textarea
                            rows={1}
                            value={values[field.key] ?? ""}
                            disabled={disabled}
                            onChange={(event) => setValues((current) => ({ ...current, [field.key]: event.target.value }))}
                            placeholder={t("offer.pipeline.answerPlaceholder")}
                            className="field-sizing-content resize-none rounded-md border border-input bg-white px-2 py-1 text-sm outline-none focus:border-ink"
                        />
                    </label>
                ))}
                <ActionButton type="submit" variant="primary" disabled={disabled || answers.length === 0} className="self-start">
                    {t("offer.pipeline.answerSubmit")}
                </ActionButton>
            </form>
        </li>
    );
};

export const PipelinePanel: FunctionComponent<{ workspace: QuoteWorkspace; openReviewCount: number }> = ({ workspace, openReviewCount }) => {
    const { t } = useTranslation();
    const { extraction, draft, task } = workspace;

    if (extraction === null && task === null) {
        return null;
    }
    const attachments = extraction?.mails?.flatMap((mail) => mail.attachments) ?? [];
    const requiredFields = extraction?.fields.filter((field) => field.is_required) ?? [];
    const missingFields = requiredFields.filter((field) => MISSING_STATUSES.includes(field.status));
    const pricedPositions = draft?.positions.filter((position) => !position.closing) ?? [];
    // No mail goes to the customer (a complaint, only a sample wanted, an earlier order the salesperson looks up; Tim, 28.12.2026); the
    // reason stands under «Zu prüfen». With a position the reply is written for the quote.
    const isWithoutReply = extraction !== null && extraction.follow_up.email.trim() === "";
    const needsCustomer = extraction?.follow_up.type === FollowUpTypes.MISSING_INFORMATION && !(isWithoutReply && pricedPositions.length > 0);
    // What the reply mail asks the customer for (required details, and the sizes of a textile); the salesperson may answer it here.
    const askedKeys: string[] = needsCustomer ? extraction.follow_up.missing_field_keys : [];
    const askedFields = extraction?.fields.filter((field) => askedKeys.includes(field.key)) ?? [];
    const missingShown = askedFields.length > 0 ? askedFields : missingFields;
    const withoutPrice = draft?.positions_without_price.length ?? 0;

    return (
        <Panel className="flex flex-col gap-3">
            <PanelLabel>{t("offer.pipeline.label")}</PanelLabel>
            <ul className="flex flex-col gap-2">
                {task !== null && (
                    <li className="flex items-start gap-2.5 text-sm font-medium">
                        <LoaderCircle className="mt-px size-5 shrink-0 animate-spin" />
                        <span>{t(`offer.pipeline.tasks.${task}`)}</span>
                    </li>
                )}
                {extraction !== null && (
                    <>
                        {(extraction.mails?.length ?? 0) > 0 && <Step state="done">{t("offer.pipeline.mailRead", { count: attachments.length })}</Step>}
                        {/* A quote started empty has no request the details could come from. */}
                        {extraction.fields.length === 0 ? (
                            <Step state="done">{t("offer.pipeline.startedEmpty")}</Step>
                        ) : (
                            <Step
                                state={missingShown.length === 0 ? "done" : isWithoutReply && !needsCustomer ? "open" : "warning"}
                                marker={missingShown.length > 0 ? missingShown.length : undefined}
                            >
                                {missingShown.length === 0
                                    ? t("offer.pipeline.fieldsComplete")
                                    : t("offer.pipeline.fieldsMissing", { fields: missingShown.map((field) => field.label).join(", ") })}
                            </Step>
                        )}
                        {needsCustomer ? (
                            <>
                                <Step state="warning" marker="?">
                                    {t(isWithoutReply ? "offer.pipeline.lookUp" : "offer.pipeline.askCustomer")}
                                </Step>
                                {askedFields.length > 0 && (
                                    <SalesAnswerForm
                                        key={extraction.update_timestamp}
                                        fields={askedFields}
                                        disabled={task !== null}
                                        onSubmit={(answers) => void workspace.answerMissing(answers)}
                                    />
                                )}
                            </>
                        ) : (
                            <Step state={pricedPositions.length > 0 ? "done" : "open"}>{t("offer.pipeline.positions", { count: pricedPositions.length })}</Step>
                        )}
                        {withoutPrice > 0 && (
                            <Step state="warning" marker={withoutPrice}>
                                {t("offer.pipeline.withoutPrice", { count: withoutPrice })}
                            </Step>
                        )}
                        <Step state={openReviewCount === 0 ? "done" : "warning"} marker={openReviewCount > 0 ? openReviewCount : undefined}>
                            {openReviewCount === 0 ? t("offer.pipeline.nothingToCheck") : t("offer.pipeline.toCheck", { count: openReviewCount })}
                        </Step>
                    </>
                )}
            </ul>
        </Panel>
    );
};
