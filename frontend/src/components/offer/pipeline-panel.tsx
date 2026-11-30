import type { FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Check, LoaderCircle } from "lucide-react";
import { cn } from "cn";
import { Panel, PanelLabel } from "@/components/offer/fields";
import { FieldStatuses, FollowUpTypes } from "@/services/extraction";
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

export const PipelinePanel: FunctionComponent<{ workspace: QuoteWorkspace; openReviewCount: number }> = ({ workspace, openReviewCount }) => {
    const { t } = useTranslation();
    const { extraction, draft, task } = workspace;

    if (extraction === null && task === null) {
        return null;
    }
    const attachments = extraction?.mails?.flatMap((mail) => mail.attachments) ?? [];
    const requiredFields = extraction?.fields.filter((field) => field.is_required) ?? [];
    const missingFields = requiredFields.filter((field) => MISSING_STATUSES.includes(field.status));
    const needsCustomer = extraction?.follow_up.type === FollowUpTypes.MISSING_INFORMATION;
    const pricedPositions = draft?.positions.filter((position) => !position.closing) ?? [];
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
                        <Step state={missingFields.length === 0 ? "done" : "warning"} marker={missingFields.length > 0 ? missingFields.length : undefined}>
                            {missingFields.length === 0
                                ? t("offer.pipeline.fieldsComplete")
                                : t("offer.pipeline.fieldsMissing", { fields: missingFields.map((field) => field.label).join(", ") })}
                        </Step>
                        {needsCustomer ? (
                            <Step state="warning" marker="?">
                                {t("offer.pipeline.askCustomer")}
                            </Step>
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
