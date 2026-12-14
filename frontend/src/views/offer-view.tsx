import { useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { FileText, LoaderCircle, Mail, PackageOpen, Palette, Plus, RotateCcw, Send, X } from "lucide-react";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ActionButton, PanelLabel, formatChf } from "@/components/offer/fields";
import { ClosingSection } from "@/components/offer/closing-section";
import { CustomerBlock } from "@/components/offer/customer-block";
import { InboxPanel } from "@/components/offer/inbox-panel";
import { InstructionPanel } from "@/components/offer/instruction-panel";
import { PipelinePanel } from "@/components/offer/pipeline-panel";
import { PositionCard } from "@/components/offer/position-card";
import { ReviewPanel, openReviewCount } from "@/components/offer/review-panel";
import { SourceDialog, SourceTabKeys } from "@/components/offer/source-dialog";
import { TotalBar } from "@/components/offer/total-bar";
import { TranslationPanel } from "@/components/offer/translation-panel";
import { ErpHandoverDialog } from "@/components/offer/erp-handover-dialog";
import { GraphicRequestDialog } from "@/components/offer/graphic-request-dialog";
import { SampleOrderDialog } from "@/components/offer/sample-order-dialog";
import { ShopAlertDialog } from "@/components/offer/shop-alert-dialog";
import { usePublishOpenRun } from "@/hooks/useOpenRun";
import { useQuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { PositionSources, QuoteCurrencies } from "@/services/quote-draft";
import { QuoteLanguages } from "@/services/extraction";
import type { QuoteLanguage } from "@/services/extraction";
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
    const [isRequestingGraphic, setIsRequestingGraphic] = useState(false);
    const [isOrderingSamples, setIsOrderingSamples] = useState(false);
    const [isHandingOver, setIsHandingOver] = useState(false);

    // Every info under «Zu prüfen» counts until it is resolved or marked done (Tim, 10.12.2026).
    const reviewCount = draft !== null ? openReviewCount(draft, calculation) : 0;
    const positions = draft?.positions.filter((position) => !position.closing) ?? [];
    const firstMail = extraction?.mails?.[0];
    const customerLine = [draft?.customer.company, draft?.customer.contact].filter((part) => part !== undefined && part.trim() !== "").join(" · ");
    const hasQuote = draft !== null && draft.positions.length > 0;
    // A new position starts with the quantity of the first product position, else the quantity the request asks for (test 08.12.2026:
    // a supplier article got 100 although the customer asked for 250).
    const requestedQuantity = Number(extraction?.fields.find((field) => field.key === "menge")?.value);
    const quantityHint = positions[0]?.quantity ?? (requestedQuantity > 0 ? requestedQuantity : 100);
    const lastHandover = draft?.erp_handovers.at(-1);

    return (
        <div className="flex flex-col gap-5">
            {/* The view keeps the bb CI's white ground instead of the app's background. */}
            <div aria-hidden="true" className="fixed inset-0 -z-10 bg-white" />
            <header className="sticky top-0 z-20 -mx-4 flex flex-wrap items-center gap-x-5 gap-y-3 border-b border-border bg-white/95 px-4 py-3 backdrop-blur sm:-mx-10 sm:px-10">
                {/* The title keeps a readable width; the buttons move to the next line instead of squeezing it. */}
                <div className="min-w-0 flex-[1_1_22rem]">
                    <div className="flex flex-wrap items-baseline gap-x-3">
                        <h1 className="text-2xl font-bold">{draft?.title || firstMail?.subject || t("offer.title")}</h1>
                        {draft !== null && draft.number !== "" && <span className="text-sm text-muted-foreground">{t("offer.toolbar.number", { number: draft.number })}</span>}
                    </div>
                    {customerLine !== "" && <div className="text-sm text-muted-foreground">{customerLine}</div>}
                    {lastHandover !== undefined && (
                        <div className="truncate text-xs text-muted-foreground" title={lastHandover.folder}>
                            {t("offer.erp.handedOver", { date: formatHandoverTime(lastHandover.created_at), total: formatChf(lastHandover.total) })}
                        </div>
                    )}
                </div>
                {(isSaving || task !== null) && (
                    <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                        <LoaderCircle className="size-3.5 animate-spin" />
                        {t("offer.toolbar.saving")}
                    </span>
                )}
                <div className="flex flex-wrap items-center gap-2">
                    <div
                        className="flex rounded-md border border-input p-0.5 text-xs"
                        role="group"
                        aria-label={t("offer.toolbar.language")}
                        title={t("offer.toolbar.languageHint")}
                    >
                        {LANGUAGE_OPTIONS.map((option) => {
                            const isActive = (draft?.language ?? QuoteLanguages.GERMAN) === option.language;
                            return (
                                <button
                                    key={option.language}
                                    type="button"
                                    aria-pressed={isActive}
                                    disabled={draft === null || task !== null}
                                    onClick={() => !isActive && void workspace.setLanguage(option.language)}
                                    className={cn(
                                        "cursor-pointer rounded px-2 py-1 disabled:cursor-default",
                                        isActive ? "bg-ink font-semibold text-white" : "text-muted-foreground hover:text-ink",
                                    )}
                                >
                                    {option.label}
                                </button>
                            );
                        })}
                    </div>
                    {/* CHF, EUR, GBP or USD for the PDF (Tim, 01.12. and 02.12.2026): everything is calculated in CHF, the PDF converts with bb's quote rates. */}
                    <div
                        className="flex rounded-md border border-input p-0.5 text-xs"
                        role="group"
                        aria-label={t("offer.toolbar.currency")}
                        title={t("offer.toolbar.currencyHint")}
                    >
                        {QuoteCurrencies.map((currency) => {
                            const isActive = (draft?.currency ?? "CHF") === currency;
                            return (
                                <button
                                    key={currency}
                                    type="button"
                                    aria-pressed={isActive}
                                    disabled={draft === null || task !== null}
                                    onClick={() => !isActive && void workspace.updateDraft({ currency })}
                                    className={cn(
                                        "cursor-pointer rounded px-2 py-1 disabled:cursor-default",
                                        isActive ? "bg-ink font-semibold text-white" : "text-muted-foreground hover:text-ink",
                                    )}
                                >
                                    {currency}
                                </button>
                            );
                        })}
                    </div>
                    <ActionButton onClick={() => void workspace.openPdf()} disabled={!hasQuote}>
                        <FileText />
                        {t("offer.toolbar.pdf")}
                    </ActionButton>
                    <ActionButton onClick={() => setIsRequestingGraphic(true)} disabled={extraction === null} title={t("offer.graphic.hint")}>
                        <Palette />
                        {t("offer.graphic.button")}
                    </ActionButton>
                    <ActionButton onClick={() => setIsOrderingSamples(true)} disabled={extraction === null} title={t("offer.samples.hint")}>
                        <PackageOpen />
                        {t("offer.samples.button")}
                    </ActionButton>
                    <ActionButton onClick={() => void workspace.downloadReplyMail()} disabled={extraction === null}>
                        <Mail />
                        {t("offer.toolbar.replyMail")}
                    </ActionButton>
                    <ActionButton variant="primary" disabled={!hasQuote || task !== null} onClick={() => setIsHandingOver(true)}>
                        <Send />
                        {t("offer.toolbar.erp")}
                    </ActionButton>
                </div>
            </header>

            {error !== null && (
                <div role="alert" className="flex items-start gap-3 rounded-lg bg-bb-rot-25 px-4 py-3 text-sm">
                    <span className="flex-1">{t("offer.error", { message: error })}</span>
                    <button type="button" onClick={workspace.dismissError} aria-label={t("common.dismiss")} className="cursor-pointer">
                        <X className="size-4" />
                    </button>
                </div>
            )}

            <div className="grid items-start gap-6 lg:grid-cols-[300px_minmax(0,1fr)]">
                <aside className="flex flex-col gap-4">
                    <InboxPanel workspace={workspace} />
                    <PipelinePanel workspace={workspace} openReviewCount={reviewCount} />
                    <ReviewPanel workspace={workspace} />
                    {extraction !== null && (
                        <button
                            type="button"
                            onClick={onNewRun}
                            className="cursor-pointer self-start text-xs text-muted-foreground underline-offset-2 hover:text-ink hover:underline"
                        >
                            {t("offer.newRun")}
                        </button>
                    )}
                </aside>

                <div className="flex min-w-0 flex-col gap-4">
                    {extraction === null ? (
                        <EmptyState isReading={task !== null} />
                    ) : (
                        <>
                            <CustomerBlock workspace={workspace} />
                            {hasQuote && <InstructionPanel workspace={workspace} />}
                            <div className="flex items-center justify-between gap-3 pt-3">
                                <PanelLabel>{t("offer.positions.label")}</PanelLabel>
                                <div className="flex gap-2">
                                    {hasQuote && (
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
                                <div className="rounded-lg border border-dashed border-bb-grau-hell px-5 py-8 text-center text-sm text-muted-foreground">
                                    {t("offer.positions.empty")}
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
                        </>
                    )}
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
                        void workspace.addPosition({ source, supplier_article: article, quantity: article.min_quantity ?? quantityHint });
                    }}
                    onPickFree={() => {
                        setIsAdding(false);
                        void workspace.addPosition({ source: PositionSources.MANUAL, description: t("offer.positions.freeDescription"), quantity: 1 });
                    }}
                />
            )}
            {isHandingOver && <ErpHandoverDialog workspace={workspace} onClose={() => setIsHandingOver(false)} />}
            {isRequestingGraphic && <GraphicRequestDialog workspace={workspace} onClose={() => setIsRequestingGraphic(false)} />}
            {isOrderingSamples && <SampleOrderDialog workspace={workspace} onClose={() => setIsOrderingSamples(false)} />}
            {extraction !== null && draft !== null && (draft.shop_alerts ?? []).length > 0 && <ShopAlertDialog extractionId={extraction.id} alerts={draft.shop_alerts ?? []} />}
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

const EmptyState: FunctionComponent<{ isReading: boolean }> = ({ isReading }) => {
    const { t } = useTranslation();
    return (
        <div className="flex min-h-[22rem] flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-bb-grau-hell bg-bb-blau-25/40 px-6 text-center">
            {isReading && <LoaderCircle className="size-6 animate-spin" />}
            <h2 className="text-xl font-bold">{isReading ? t("offer.empty.readingTitle") : t("offer.empty.title")}</h2>
            <p className="max-w-md text-sm text-muted-foreground">{isReading ? t("offer.empty.readingText") : t("offer.empty.text")}</p>
        </div>
    );
};

const formatHandoverTime = (isoTime: string): string =>
    new Date(isoTime).toLocaleString("de-CH", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
