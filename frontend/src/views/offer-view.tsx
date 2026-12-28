import { useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { Check, FileText, LoaderCircle, Mail, PackageOpen, Palette, Plus, RotateCcw, Send, X } from "lucide-react";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ActionButton, PanelLabel, SEGMENTS_CLASS_NAME, formatChf, segmentClassName } from "@/components/offer/fields";
import { ClosingSection } from "@/components/offer/closing-section";
import { CustomerBlock } from "@/components/offer/customer-block";
import { InboxPanel } from "@/components/offer/inbox-panel";
import { InstructionPanel } from "@/components/offer/instruction-panel";
import { PipelinePanel } from "@/components/offer/pipeline-panel";
import { PositionCard } from "@/components/offer/position-card";
import { ReviewPanel, openReviewCount } from "@/components/offer/review-panel";
import { SourceDialog, SourceTabKeys } from "@/components/offer/source-dialog";
import { StartView } from "@/components/offer/start-view";
import { TotalBar } from "@/components/offer/total-bar";
import { TranslationPanel } from "@/components/offer/translation-panel";
import { ErpHandoverDialog } from "@/components/offer/erp-handover-dialog";
import { SampleOrderDialog } from "@/components/offer/sample-order-dialog";
import { ShopAlertDialog } from "@/components/offer/shop-alert-dialog";
import { usePublishOpenRun } from "@/hooks/useOpenRun";
import { useQuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { PositionSources, QuoteCurrencies } from "@/services/quote-draft";
import { QuoteLanguages } from "@/services/extraction";
import type { QuoteLanguage } from "@/services/extraction";
import { getLatestFollowUp } from "@/lib/extraction";
import { cn } from "cn";

// The customer documents (PDF, reply mail) are German, English, French or Italian; the view itself stays German.
const LANGUAGE_OPTIONS: { language: QuoteLanguage; label: string }[] = [
    { language: QuoteLanguages.GERMAN, label: "DE" },
    { language: QuoteLanguages.ENGLISH, label: "EN" },
    { language: QuoteLanguages.FRENCH, label: "FR" },
    { language: QuoteLanguages.ITALIAN, label: "IT" },
];

interface Props {
    extractionId: string | undefined;
    onRunCreated: (id: string) => void;
    onNewRun: () => void;
}

// The one-screen quote view: mail in on the left, customer, positions and total in the middle (Bauplan Etappe 4).
export const OfferView: FunctionComponent<Props> = ({ extractionId, onRunCreated, onNewRun }) => {
    const { t } = useTranslation();
    const workspace = useQuoteWorkspace(extractionId, onRunCreated);
    const { extraction, draft, calculation, task, isSaving, error } = workspace;
    // The top bar shows the AI costs of this run (Tim, 14.12.2026).
    usePublishOpenRun(extraction?.id ?? null, isSaving || task !== null);
    const [isAdding, setIsAdding] = useState(false);
    const [isConfirmingReset, setIsConfirmingReset] = useState(false);
    const [isOrderingSamples, setIsOrderingSamples] = useState(false);
    const [isHandingOver, setIsHandingOver] = useState(false);

    // Every info under «Zu prüfen» counts until it is resolved or marked done (Tim, 10.12.2026).
    const reviewCount = draft !== null ? openReviewCount(draft, calculation) : 0;
    const positions = draft?.positions.filter((position) => !position.closing) ?? [];
    const firstMail = extraction?.mails?.[0];
    const quoteLine = [draft?.number ? t("offer.toolbar.number", { number: draft.number }) : "", draft?.customer.company, draft?.customer.contact]
        .filter((part) => part !== undefined && part.trim() !== "")
        .join(" · ");
    const hasQuote = draft !== null && draft.positions.length > 0;
    // A quote started empty has nothing the model wrote: no positions to rebuild from, and no mail to answer before it has a position.
    const hasModelQuote = extraction !== null && (extraction.quote !== null || extraction.adjustments.length > 0);
    const isWithoutRequest = extraction?.started_empty === true && (extraction.mails?.length ?? 0) === 0;
    // A new position starts with the quantity of the first product position, else the quantity the request asks for (test 08.12.2026:
    // a supplier article got 100 although the customer asked for 250).
    const requestedQuantity = Number(extraction?.fields.find((field) => field.key === "menge")?.value);
    const quantityHint = positions[0]?.quantity ?? (requestedQuantity > 0 ? requestedQuantity : 100);
    const lastHandover = draft?.erp_handovers.at(-1);
    // Without a quote there is a reply only when the tool wrote one; why not stands under «Zu prüfen».
    const hasReply = hasQuote || (extraction !== null && getLatestFollowUp(extraction).email.trim() !== "");

    if (extraction === null) {
        return <StartView workspace={workspace} />;
    }

    return (
        <div className="-mt-8 flex flex-col gap-6">
            {/* The bar runs over the whole width of the page, its content keeps the edges of the panels below. */}
            <header className="sticky top-0 isolate z-20 flex flex-col gap-4 py-5 before:absolute before:inset-y-0 before:left-1/2 before:-z-10 before:w-screen before:-translate-x-1/2 before:border-b before:border-border before:bg-canvas/95 before:backdrop-blur">
                <div className="flex items-start justify-between gap-6">
                    <div className="min-w-0">
                        <h1 className="text-2xl leading-8 font-bold">{draft?.title || firstMail?.subject || t("offer.title")}</h1>
                        <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm leading-5 text-muted-foreground">
                            {quoteLine !== "" && <span>{quoteLine}</span>}
                            {lastHandover !== undefined && (
                                <span className="inline-flex items-center gap-1.5 rounded bg-bb-gruen-50 px-2 py-0.5 text-xs leading-4 text-ink" title={lastHandover.folder}>
                                    <Check aria-hidden="true" className="size-3.5 shrink-0" />
                                    {t("offer.erp.handedOver", { date: formatHandoverTime(lastHandover.created_at), total: formatChf(lastHandover.total) })}
                                </span>
                            )}
                        </div>
                    </div>
                    {(isSaving || task !== null) && (
                        <span className="flex h-8 shrink-0 items-center gap-1.5 text-xs text-muted-foreground">
                            <LoaderCircle className="size-3.5 animate-spin" />
                            {t("offer.toolbar.saving")}
                        </span>
                    )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <div className={cn(SEGMENTS_CLASS_NAME, "text-xs")} role="group" aria-label={t("offer.toolbar.language")} title={t("offer.toolbar.languageHint")}>
                        {LANGUAGE_OPTIONS.map((option) => {
                            const isActive = (draft?.language ?? QuoteLanguages.GERMAN) === option.language;
                            return (
                                <button
                                    key={option.language}
                                    type="button"
                                    aria-pressed={isActive}
                                    disabled={draft === null || task !== null}
                                    onClick={() => !isActive && void workspace.setLanguage(option.language)}
                                    className={cn(segmentClassName(isActive), "px-2")}
                                >
                                    {option.label}
                                </button>
                            );
                        })}
                    </div>
                    {/* CHF, EUR, GBP or USD for the PDF (Tim, 01.12. and 02.12.2026): everything is calculated in CHF, the PDF converts with bb's quote rates. */}
                    <div className={cn(SEGMENTS_CLASS_NAME, "text-xs")} role="group" aria-label={t("offer.toolbar.currency")} title={t("offer.toolbar.currencyHint")}>
                        {QuoteCurrencies.map((currency) => {
                            const isActive = (draft?.currency ?? "CHF") === currency;
                            return (
                                <button
                                    key={currency}
                                    type="button"
                                    aria-pressed={isActive}
                                    disabled={draft === null || task !== null}
                                    onClick={() => !isActive && void workspace.updateDraft({ currency })}
                                    className={cn(segmentClassName(isActive), "px-2")}
                                >
                                    {currency}
                                </button>
                            );
                        })}
                    </div>
                    {/* On a wide window right in the same row, else a row of their own below. */}
                    <div className="flex flex-wrap items-center gap-2 min-[1340px]:ml-auto">
                        <ActionButton onClick={() => void workspace.openPdf()} disabled={!hasQuote}>
                            <FileText />
                            {t("offer.toolbar.pdf")}
                        </ActionButton>
                        <ActionButton onClick={() => void workspace.downloadLayoutProject()} title={t("offer.layout.hint")}>
                            <Palette />
                            {t("offer.layout.button")}
                        </ActionButton>
                        <ActionButton onClick={() => setIsOrderingSamples(true)} title={t("offer.samples.hint")}>
                            <PackageOpen />
                            {t("offer.samples.button")}
                        </ActionButton>
                        <ActionButton onClick={() => void workspace.downloadReplyMail()} disabled={!hasReply} title={hasReply ? undefined : t("offer.toolbar.noReply")}>
                            <Mail />
                            {t("offer.toolbar.replyMail")}
                        </ActionButton>
                        <ActionButton variant="primary" disabled={!hasQuote || task !== null} onClick={() => setIsHandingOver(true)}>
                            <Send />
                            {t("offer.toolbar.erp")}
                        </ActionButton>
                    </div>
                </div>
            </header>

            {error !== null && (
                <div role="alert" className="flex items-start gap-3 rounded-lg bg-bb-rot-25 px-5 py-3 text-sm leading-5">
                    <span className="flex-1">{t("offer.error", { message: error })}</span>
                    <button type="button" onClick={workspace.dismissError} aria-label={t("common.dismiss")} className="mt-0.5 cursor-pointer">
                        <X className="size-4" />
                    </button>
                </div>
            )}

            <div className="grid items-start gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
                <aside className="flex flex-col gap-4">
                    <InboxPanel workspace={workspace} />
                    <PipelinePanel workspace={workspace} openReviewCount={reviewCount} />
                    <ReviewPanel workspace={workspace} />
                    <ActionButton onClick={onNewRun}>
                        <Plus />
                        {t("offer.newRun")}
                    </ActionButton>
                </aside>

                <div className="flex min-w-0 flex-col gap-4">
                    <CustomerBlock workspace={workspace} />
                    {hasQuote && <InstructionPanel workspace={workspace} />}
                    <div className="flex flex-wrap items-center justify-between gap-3 pt-3">
                        <PanelLabel className="text-lg">{t("offer.positions.label")}</PanelLabel>
                        <div className="flex gap-2">
                            {hasQuote && hasModelQuote && (
                                <ActionButton variant="ghost" onClick={() => setIsConfirmingReset(true)} title={t("offer.positions.resetHint")}>
                                    <RotateCcw />
                                    {t("offer.positions.reset")}
                                </ActionButton>
                            )}
                            <ActionButton onClick={() => setIsAdding(true)} disabled={draft === null}>
                                <Plus />
                                {t("offer.positions.add")}
                            </ActionButton>
                        </div>
                    </div>
                    {positions.length === 0 && (
                        <div className="rounded-xl border-[1.5px] border-dashed border-bb-grau-hell px-5 py-8 text-center text-sm text-balance text-muted-foreground">
                            {t(isWithoutRequest ? "offer.positions.emptyByHand" : "offer.positions.empty")}
                        </div>
                    )}
                    {draft !== null &&
                        positions.map((position, index) => (
                            <PositionCard
                                key={position.id}
                                position={position}
                                number={index + 1}
                                calculation={calculation?.lines[draft.positions.indexOf(position)]}
                                isFirst={index === 0}
                                isLast={index === positions.length - 1}
                                workspace={workspace}
                            />
                        ))}
                    {hasQuote && <ClosingSection workspace={workspace} />}
                    {hasQuote && <TranslationPanel workspace={workspace} />}
                    {hasQuote && <TotalBar workspace={workspace} />}
                </div>
            </div>

            {isAdding && draft !== null && workspace.extraction !== null && (
                <SourceDialog
                    title={t("offer.positions.add")}
                    extractionId={workspace.extraction.id}
                    mails={workspace.extraction.mails ?? []}
                    initialTab={SourceTabKeys.SHOP}
                    initialQuantity={quantityHint}
                    onClose={() => setIsAdding(false)}
                    onPickArticle={(source, result, quantity) => {
                        setIsAdding(false);
                        void workspace.addPosition({ source, product_reference: result.product_reference, quantity });
                    }}
                    onPickSupplierArticle={(source, article) => {
                        setIsAdding(false);
                        // Without a quantity, the tool takes the one the customer asked for.
                        void workspace.addPosition({ source, supplier_article: article });
                    }}
                    onPickFree={() => {
                        setIsAdding(false);
                        void workspace.addPosition({ source: PositionSources.MANUAL, description: t("offer.positions.freeDescription"), quantity: 1 });
                    }}
                />
            )}
            {isHandingOver && <ErpHandoverDialog workspace={workspace} onClose={() => setIsHandingOver(false)} />}
            {isOrderingSamples && <SampleOrderDialog workspace={workspace} onClose={() => setIsOrderingSamples(false)} />}
            {draft !== null && (draft.shop_alerts ?? []).length > 0 && <ShopAlertDialog extractionId={extraction.id} alerts={draft.shop_alerts ?? []} />}
            {isConfirmingReset && (
                <ConfirmDialog
                    title={t("offer.positions.resetTitle")}
                    description={t("offer.positions.resetDescription")}
                    confirmLabel={t("offer.positions.reset")}
                    cancelLabel={t("common.cancel")}
                    isDisabled={isSaving}
                    onClose={() => setIsConfirmingReset(false)}
                    onConfirm={() => {
                        setIsConfirmingReset(false);
                        void workspace.resetDraft();
                    }}
                />
            )}
        </div>
    );
};

const formatHandoverTime = (isoTime: string): string =>
    new Date(isoTime).toLocaleString("de-CH", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
