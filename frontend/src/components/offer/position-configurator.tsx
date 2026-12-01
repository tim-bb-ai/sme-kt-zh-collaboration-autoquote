import { useEffect, useRef, useState } from "react";
import type { FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ChevronLeft, LoaderCircle, Plus, RefreshCw, Sparkles } from "lucide-react";
import { cn } from "cn";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { ActionButton, AutoTextarea, NumberField, Panel, PanelLabel, formatChf, formatQuantity, marginClassName } from "@/components/offer/fields";
import { ComponentGroups } from "@/services/extraction";
import type { CalculationComponent, ComponentGroup, LineCalculation } from "@/services/extraction";
import { quoteDraftService } from "@/services/quote-draft";
import type { DraftPosition, DraftPositionUpdate, PositionConfiguration, ShopArticleInfo } from "@/services/quote-draft";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The P-Konfig of one position: the price built bottom-up from purchase prices (components per group, cost price, formula and manual
// price, margin), the quote text and the variant. Purchase prices are shown here only, never in the PDF or the reply mail.
// Everything changed here is applied to the position with «Übernehmen»; the colour is tried out at once without saving.

const RATE_FACTOR = "Kurs";
const SUPPLIER_FACTOR = "LF";
const ARTICLE_FACTOR = "AF";
const IMPORT_QUOTA = "IQ";
const NAMED_FACTORS = [RATE_FACTOR, SUPPLIER_FACTOR, ARTICLE_FACTOR, IMPORT_QUOTA];
// In the P-Konfig every component is an enventa article with «_P» (e.g. 123_45678_P); only there.
const pkonfigArticle = (reference: string): string => (reference.endsWith("_P") ? reference : `${reference}_P`);
const GROUP_ORDER: ComponentGroup[] = [ComponentGroups.ARTICLE, ComponentGroups.FINISHING, ComponentGroups.ANCILLARY, ComponentGroups.CUSTOMS, ComponentGroups.TRANSPORT];
// Groups without values in Schritt 1: the table shows them with what will follow.
const PENDING_GROUPS: ComponentGroup[] = [ComponentGroups.CUSTOMS, ComponentGroups.TRANSPORT];
const BAR_HEADROOM = 1.12;
const MIN_BAR_PERCENT = 0.8;
const RATE_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
const FACTOR_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
type PriceMode = "formula" | "manual";

const marginPercent = (price: number | null, cost: number | null): number | null =>
    price === null || cost === null || price === 0 ? null : Math.round(((price - cost) / price) * 10000) / 100;

const purchaseOf = (component: CalculationComponent): number =>
    component.purchase_price_in_currency ?? (component.list_price !== null ? component.list_price * (1 - component.supplier_discount_percent / 100) : component.purchase_price);

const rateOf = (component: CalculationComponent): number => component.exchange_rate ?? (RATE_FACTOR in component.factors ? component.factors[RATE_FACTOR] : 1);

const costByGroup = (calculation: LineCalculation): Record<ComponentGroup, number> => {
    const sums = Object.fromEntries(GROUP_ORDER.map((group) => [group, 0])) as Record<ComponentGroup, number>;
    calculation.components.forEach((component) => {
        sums[component.group] += component.cost_price_per_unit;
    });
    return sums;
};

interface Props {
    position: DraftPosition;
    number: number;
    workspace: QuoteWorkspace;
    onClose: () => void;
}

export const PositionConfigurator: FunctionComponent<Props> = ({ position, number, workspace, onClose }) => {
    const { t } = useTranslation();
    const extractionId = workspace.extraction?.id;
    const [configuration, setConfiguration] = useState<PositionConfiguration | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [colour, setColour] = useState(position.color);
    const [description, setDescription] = useState(position.description);
    const [details, setDetails] = useState(position.details);
    const [mode, setMode] = useState<PriceMode>(position.manual_price !== null ? "manual" : "formula");
    const [manualPrice, setManualPrice] = useState<number | null>(position.manual_price);
    const [isConfirmingDiscard, setIsConfirmingDiscard] = useState(false);
    const [isApplying, setIsApplying] = useState(false);
    const latestRequest = useRef(0);

    const calculate = async (triedColour: string) => {
        if (extractionId === undefined) {
            return;
        }
        const request = ++latestRequest.current;
        setIsLoading(true);
        setError(null);
        try {
            const result = await quoteDraftService.configurePosition(extractionId, position.id, { color: triedColour });
            if (request === latestRequest.current) {
                setConfiguration(result);
            }
        } catch (calculationError) {
            if (request === latestRequest.current) {
                setError(calculationError instanceof Error ? calculationError.message : String(calculationError));
            }
        } finally {
            if (request === latestRequest.current) {
                setIsLoading(false);
            }
        }
    };

    useEffect(() => {
        void calculate(colour);
        // Calculates again whenever another colour (variant) is tried; «Neukalkulation» calls it directly.
    }, [colour]);

    const calculation = configuration?.calculation ?? null;
    const hasCalculation = calculation?.has_data === true;
    const cost = hasCalculation ? calculation.cost_price : null;
    const formulaPrice = configuration?.position.formula_price ?? position.formula_price;
    const quantity = configuration?.position.quantity ?? position.quantity;
    const appliedManual = mode === "manual" ? manualPrice : null;
    const price = appliedManual ?? formulaPrice;
    const formulaMargin = marginPercent(formulaPrice, cost);
    const manualMargin = marginPercent(appliedManual, cost);
    const margin = marginPercent(price, cost);
    const isDirty = colour !== position.color || description !== position.description || details !== position.details || appliedManual !== position.manual_price;

    const requestClose = () => (isDirty ? setIsConfirmingDiscard(true) : onClose());

    const apply = async () => {
        const update: DraftPositionUpdate = {};
        if (colour !== position.color) {
            update.color = colour;
        }
        if (description !== position.description) {
            update.description = description;
        }
        if (details !== position.details) {
            update.details = details;
        }
        if (appliedManual !== position.manual_price) {
            if (appliedManual === null) {
                update.clear_manual_price = true;
            } else {
                update.manual_price = appliedManual;
            }
        }
        setIsApplying(true);
        if (Object.keys(update).length > 0) {
            await workspace.updatePosition(position.id, update);
        }
        setIsApplying(false);
        onClose();
    };

    const regenerate = () => {
        if (configuration !== null) {
            setDescription(configuration.suggested_description);
            setDetails(configuration.suggested_details);
        }
    };

    const title = position.description.split("\n").find((line) => line.trim() !== "") ?? "";

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && requestClose()}>
            <DialogContent className="flex h-[calc(100vh-2rem)] max-h-none w-[calc(100vw-2rem)] max-w-none flex-col gap-0 overflow-hidden bg-surface p-0 sm:max-w-none sm:p-0">
                <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border bg-white px-5 py-3">
                    <ActionButton onClick={requestClose}>
                        <ChevronLeft />
                        {t("offer.configurator.back")}
                    </ActionButton>
                    <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3">
                        <DialogTitle className="truncate text-base font-semibold">{t("offer.configurator.title", { number, name: title })}</DialogTitle>
                        <DialogDescription className="text-sm text-muted-foreground">
                            {t("offer.configurator.subtitle", {
                                reference: position.product_reference ?? "–",
                                quote: workspace.draft?.number || "–",
                                quantity: formatQuantity(quantity),
                            })}
                        </DialogDescription>
                    </div>
                    <ActionButton onClick={() => void calculate(colour)} disabled={isLoading}>
                        <RefreshCw className={cn(isLoading && "animate-spin")} />
                        {t("offer.configurator.recalculate")}
                    </ActionButton>
                    <ActionButton variant="primary" onClick={() => void apply()} disabled={isApplying}>
                        {t("offer.configurator.apply")}
                    </ActionButton>
                </header>
                <div className="min-h-0 flex-1 overflow-y-auto p-5">
                    {error !== null && <p className="mb-4 rounded-md bg-bb-rot-25 px-3 py-2 text-sm">{error}</p>}
                    {configuration === null ? (
                        <div className="flex items-center gap-2 text-sm text-muted-foreground">
                            <LoaderCircle className="size-4 animate-spin" />
                            {t("offer.configurator.loading")}
                        </div>
                    ) : (
                        <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
                            <div className="flex min-w-0 flex-col gap-4">
                                {calculation === null ? (
                                    <Panel>
                                        <p className="text-sm text-muted-foreground">{t("offer.configurator.noArticle")}</p>
                                    </Panel>
                                ) : (
                                    <>
                                        <Panel className={cn("transition-opacity", isLoading && "opacity-60")}>
                                            <PanelLabel>{t("offer.configurator.bars")}</PanelLabel>
                                            {hasCalculation && cost !== null ? (
                                                <CostBars calculation={calculation} cost={cost} formulaPrice={formulaPrice} manualPrice={appliedManual} margin={margin} />
                                            ) : (
                                                <p className="mt-3 text-sm text-muted-foreground">{t("offer.configurator.noCost")}</p>
                                            )}
                                        </Panel>
                                        <Panel className={cn("transition-opacity", isLoading && "opacity-60")}>
                                            <div className="mb-2 flex items-center justify-between gap-3">
                                                <PanelLabel>{t("offer.configurator.components")}</PanelLabel>
                                                <ActionButton disabled title={t("offer.configurator.addComponentLater")}>
                                                    <Plus />
                                                    {t("offer.configurator.addComponent")}
                                                </ActionButton>
                                            </div>
                                            <ComponentTable calculation={calculation} article={configuration.article} />
                                        </Panel>
                                    </>
                                )}
                                <div className="flex flex-col gap-4">
                                    <Panel className="flex flex-col gap-2.5">
                                        <div className="flex items-center justify-between gap-3">
                                            <PanelLabel>{t("offer.configurator.offerText")}</PanelLabel>
                                            <ActionButton onClick={regenerate} title={t("offer.configurator.regenerateHint")}>
                                                <Sparkles />
                                                {t("offer.configurator.regenerate")}
                                            </ActionButton>
                                        </div>
                                        <label className="flex flex-col gap-1">
                                            <span className="text-xs text-muted-foreground">{t("offer.configurator.description")}</span>
                                            <AutoTextarea value={description} rows={3} onChange={(event) => setDescription(event.target.value)} />
                                        </label>
                                        <label className="flex flex-col gap-1">
                                            <span className="text-xs text-muted-foreground">{t("offer.configurator.details")}</span>
                                            <AutoTextarea value={details} rows={1} onChange={(event) => setDetails(event.target.value)} />
                                        </label>
                                    </Panel>
                                    <Panel className="flex flex-col gap-2.5">
                                        <PanelLabel>{t("offer.configurator.variants")}</PanelLabel>
                                        {configuration.article !== null ? (
                                            <VariantChips article={configuration.article} onPick={setColour} />
                                        ) : (
                                            <p className="text-sm text-muted-foreground">{t("offer.configurator.noVariants")}</p>
                                        )}
                                    </Panel>
                                </div>
                            </div>
                            <div className="flex flex-col gap-4">
                                <Panel className="flex flex-col gap-3">
                                    <PanelLabel>{t("offer.configurator.price")}</PanelLabel>
                                    <div className="flex gap-1.5 text-[0.7rem] font-semibold">
                                        <span className="rounded bg-bb-gruen px-1.5 py-0.5">{t("offer.configurator.legendGood")}</span>
                                        <span className="rounded bg-bb-lachs px-1.5 py-0.5">{t("offer.configurator.legendWatch")}</span>
                                        <span className="rounded bg-bb-rot px-1.5 py-0.5">{t("offer.configurator.legendLow")}</span>
                                    </div>
                                    <div className="flex items-baseline justify-between text-sm">
                                        <span className="text-muted-foreground">{t("offer.configurator.costPrice")}</span>
                                        <span className="font-semibold tabular-nums">{cost !== null ? formatChf(cost) : "–"}</span>
                                    </div>
                                    <PriceOption isSelected={mode === "formula"} onSelect={() => setMode("formula")} label={t("offer.configurator.formula")}>
                                        <div className="text-right">
                                            <div className="font-semibold tabular-nums">{formulaPrice !== null ? formatChf(formulaPrice) : "–"}</div>
                                            {cost !== null && formulaPrice !== null && (
                                                <div className="text-xs text-muted-foreground tabular-nums">
                                                    {t("offer.configurator.margin", { amount: formatChf(formulaPrice - cost) })} · <MarginTag percent={formulaMargin} />
                                                </div>
                                            )}
                                        </div>
                                    </PriceOption>
                                    <PriceOption isSelected={mode === "manual"} onSelect={() => setMode("manual")} label={t("offer.configurator.manual")}>
                                        <NumberField
                                            value={manualPrice}
                                            allowEmpty
                                            decimals={2}
                                            placeholder={formulaPrice !== null ? formatChf(formulaPrice) : "–"}
                                            onCommit={(value) => {
                                                setManualPrice(value);
                                                setMode(value === null ? "formula" : "manual");
                                            }}
                                            className="w-28"
                                            inputClassName="text-base font-semibold"
                                        />
                                    </PriceOption>
                                    <PriceDifference manualPrice={appliedManual} formulaPrice={formulaPrice} manualMargin={manualMargin} formulaMargin={formulaMargin} />
                                    <div className="grid grid-cols-2 gap-x-3 gap-y-2 border-t border-border pt-3">
                                        <Metric label={t("offer.configurator.marginPercent")}>
                                            <span className={cn("rounded px-1.5", marginClassName(margin))}>{margin !== null ? `${margin.toFixed(2)} %` : "–"}</span>
                                        </Metric>
                                        <Metric label={t("offer.configurator.marginPerUnit")}>{cost !== null && price !== null ? formatChf(price - cost) : "–"}</Metric>
                                        <Metric label={t("offer.configurator.positionValue")}>{price !== null ? formatChf(price * quantity) : "–"}</Metric>
                                        <Metric label={t("offer.configurator.earnings")}>{cost !== null && price !== null ? formatChf((price - cost) * quantity) : "–"}</Metric>
                                    </div>
                                </Panel>
                                <MasterData article={configuration.article} calculation={calculation} />
                                {configuration.article !== null && configuration.article.supplier_note !== "" && (
                                    <section className="rounded-lg bg-bb-lachs-25 p-4 text-sm">
                                        <PanelLabel className="mb-2 text-ink">{t("offer.configurator.supplierInfo")}</PanelLabel>
                                        <p className="whitespace-pre-line">{configuration.article.supplier_note}</p>
                                    </section>
                                )}
                                {calculation !== null && calculation.note !== "" && (
                                    <Panel className="text-sm">
                                        <PanelLabel className="mb-2">{t("offer.configurator.notes")}</PanelLabel>
                                        <ul className="flex flex-col gap-1.5">
                                            {calculation.note
                                                .split("; ")
                                                .filter((note) => note.trim() !== "")
                                                .map((note) => (
                                                    <li key={note}>{note}</li>
                                                ))}
                                        </ul>
                                    </Panel>
                                )}
                            </div>
                        </div>
                    )}
                </div>
                {isConfirmingDiscard && (
                    <ConfirmDialog
                        title={t("offer.configurator.discardTitle")}
                        description={t("offer.configurator.discardText")}
                        confirmLabel={t("offer.configurator.discard")}
                        cancelLabel={t("offer.configurator.keep")}
                        isDisabled={false}
                        onConfirm={onClose}
                        onClose={() => setIsConfirmingDiscard(false)}
                    />
                )}
            </DialogContent>
        </Dialog>
    );
};

interface CostBarsProps {
    calculation: LineCalculation;
    cost: number;
    formulaPrice: number | null;
    manualPrice: number | null;
    margin: number | null;
}

interface Bar {
    key: string;
    label: string;
    start: number;
    value: number;
    text: string;
    className: string;
    isTotal?: boolean;
}

// Waterfall per piece: the groups stacked up to the cost price, then the manual and the formula price. The price that counts is filled
// in the colour of its margin; the formula price is only outlined while a manual price is set.
const CostBars: FunctionComponent<CostBarsProps> = ({ calculation, cost, formulaPrice, manualPrice, margin }) => {
    const { t } = useTranslation();
    const sums = costByGroup(calculation);
    const bars: Bar[] = [];
    let start = 0;
    GROUP_ORDER.forEach((group, index) => {
        const value = sums[group];
        bars.push({
            key: group,
            label: t(`offer.configurator.groups.${group}`),
            start,
            value,
            text: index === 0 ? formatChf(value) : `${value > 0 ? "+" : ""}${formatChf(value)}`,
            className: index === 0 ? "bg-bb-grau-dunkel" : PENDING_GROUPS.includes(group) && value === 0 ? "bg-bb-grau-hell" : "bg-bb-grau-dunkel/70",
        });
        start += value;
    });
    bars.push({ key: "cost", label: t("offer.configurator.costPrice"), start: 0, value: cost, text: formatChf(cost), className: "bg-ink", isTotal: true });
    if (manualPrice !== null) {
        bars.push({
            key: "manual",
            label: t("offer.configurator.manualPrice"),
            start: 0,
            value: manualPrice,
            text: formatChf(manualPrice),
            className: marginClassName(margin),
            isTotal: true,
        });
    }
    if (formulaPrice !== null) {
        bars.push({
            key: "formula",
            label: t("offer.configurator.formulaPrice"),
            start: 0,
            value: formulaPrice,
            text: formatChf(formulaPrice),
            className: manualPrice !== null ? "border-2 border-dashed border-bb-rot bg-transparent" : marginClassName(margin),
            isTotal: true,
        });
    }
    const top = Math.max(...bars.map((bar) => bar.start + bar.value), 0.01) * BAR_HEADROOM;
    const percent = (amount: number) => (amount / top) * 100;

    return (
        <div className="mt-4 flex gap-2">
            {bars.map((bar) => (
                <div key={bar.key} className="flex min-w-0 flex-1 flex-col gap-2">
                    <div className="relative h-44 border-b border-border">
                        <div
                            className={cn("absolute inset-x-1 rounded-sm", bar.className)}
                            style={{ bottom: `${percent(bar.start)}%`, height: `${Math.max(percent(bar.value), MIN_BAR_PERCENT)}%` }}
                        />
                        <div
                            className={cn("absolute inset-x-0 text-center text-xs tabular-nums", bar.isTotal ? "font-bold" : "font-medium text-muted-foreground")}
                            style={{ bottom: `calc(${percent(bar.start + bar.value)}% + 4px)` }}
                        >
                            {bar.text}
                        </div>
                    </div>
                    <div className={cn("text-center text-xs leading-tight", bar.isTotal ? "font-semibold" : "text-muted-foreground")}>{bar.label}</div>
                </div>
            ))}
        </div>
    );
};

const ComponentTable: FunctionComponent<{ calculation: LineCalculation; article: ShopArticleInfo | null }> = ({ calculation, article }) => {
    const { t } = useTranslation();
    const components = [...calculation.components].sort(
        (first, second) => GROUP_ORDER.indexOf(first.group) - GROUP_ORDER.indexOf(second.group) || first.position - second.position,
    );
    const pending = PENDING_GROUPS.filter((group) => !components.some((component) => component.group === group));
    // The columns of the P-Konfig in enventa (Tim, 01.12.2026): Pos in steps of 10; Artikel is the enventa number with «_P» (only in the
    // P-Konfig); a flat row (Pauschal X) has the EK for all pieces, so EK and VP brutto are totals and VP netto is per piece; VP brutto =
    // EK × Kurs × LF (× AF × IQ); Menge is always 1; AF (Artikelfaktor) is 1 except e.g. brands or transport (0.67); IQ (Importquote)
    // comes from the transport and sustainability calculation, 1 until then.
    const columns = [
        "position",
        "reference",
        "label",
        "supplier",
        "currency",
        "purchase",
        "rate",
        "purchaseChf",
        "flat",
        "gross",
        "discount",
        "sales",
        "quantity",
        "factor",
        "articleFactor",
        "importQuota",
        "source",
    ] as const;
    const rightAligned = new Set<string>(["purchase", "rate", "purchaseChf", "gross", "discount", "sales", "quantity", "factor", "articleFactor", "importQuota"]);
    const grossOf = (component: CalculationComponent): number => {
        if (!component.flat) {
            return component.gross_price_per_unit;
        }
        if (component.sales_price !== null) {
            return component.sales_price;
        }
        const factor = Object.entries(component.factors)
            .filter(([name]) => name !== RATE_FACTOR)
            .reduce((total, [, value]) => total * value, 1);
        return purchaseOf(component) * rateOf(component) * factor;
    };

    const factorCell = (component: CalculationComponent): { text: string; title: string } => {
        if (component.sales_price !== null) {
            const factor = component.cost_price_per_unit > 0 ? component.gross_price_per_unit / component.cost_price_per_unit : null;
            return { text: factor !== null ? FACTOR_FORMAT.format(factor) : "–", title: t("offer.configurator.fromShop") };
        }
        if (SUPPLIER_FACTOR in component.factors) {
            return { text: FACTOR_FORMAT.format(component.factors[SUPPLIER_FACTOR]), title: "" };
        }
        const factors = Object.entries(component.factors).filter(([name]) => !NAMED_FACTORS.includes(name));
        const product = factors.reduce((total, [, factor]) => total * factor, 1);
        return { text: FACTOR_FORMAT.format(product), title: factors.map(([name, factor]) => `${name} ${factor}`).join(" · ") };
    };
    const namedFactor = (component: CalculationComponent, name: string): string => FACTOR_FORMAT.format(component.factors[name] ?? 1);

    return (
        <div className="overflow-x-auto">
            <table className="w-full min-w-[1100px] text-sm">
                <thead>
                    <tr className="border-b border-border text-left text-[0.7rem] tracking-[0.06em] text-muted-foreground uppercase">
                        {columns.map((column) => (
                            <th key={column} className={cn("px-2 py-2 font-medium whitespace-nowrap", rightAligned.has(column) && "text-right")}>
                                {t(`offer.configurator.columns.${column}`)}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody className="tabular-nums">
                    {components.map((component) => {
                        const purchase = purchaseOf(component);
                        const rate = rateOf(component);
                        const factor = factorCell(component);
                        return (
                            <tr key={`${component.position}-${component.reference}-${component.label}`} className="border-b border-border" title={component.note}>
                                <td className="px-2 py-2 whitespace-nowrap">
                                    <div className="font-semibold tabular-nums">{component.position}</div>
                                    <div className="text-[0.7rem] text-muted-foreground">{t(`offer.configurator.groups.${component.group}`)}</div>
                                </td>
                                <td className="px-2 py-2 text-xs whitespace-nowrap">{component.reference !== "" ? pkonfigArticle(component.reference) : "–"}</td>
                                <td className="min-w-[11rem] px-2 py-2">{component.label}</td>
                                <td className="px-2 py-2 whitespace-nowrap" title={component.supplier_name}>
                                    {component.supplier || "–"}
                                </td>
                                <td className="px-2 py-2 whitespace-nowrap">{component.purchase_currency}</td>
                                <td
                                    className="px-2 py-2 text-right whitespace-nowrap"
                                    title={
                                        component.list_price !== null && component.supplier_discount_percent > 0
                                            ? t("offer.configurator.listPrice", { price: RATE_FORMAT.format(component.list_price), percent: component.supplier_discount_percent })
                                            : undefined
                                    }
                                >
                                    {RATE_FORMAT.format(purchase)}
                                    {component.list_price !== null && component.supplier_discount_percent > 0 && (
                                        <div className="text-[0.7rem] text-muted-foreground">−{component.supplier_discount_percent} %</div>
                                    )}
                                </td>
                                <td className="px-2 py-2 text-right">{RATE_FORMAT.format(rate)}</td>
                                <td className="px-2 py-2 text-right">{formatChf(purchase * rate)}</td>
                                <td className="px-2 py-2 text-center font-semibold">{component.flat ? "X" : ""}</td>
                                <td className="px-2 py-2 text-right">{formatChf(grossOf(component))}</td>
                                <td className="px-2 py-2 text-right whitespace-nowrap">{component.discount_percent > 0 ? `${component.discount_percent} %` : "–"}</td>
                                <td className="px-2 py-2 text-right font-semibold">{formatChf(component.sales_price_per_unit)}</td>
                                <td className="px-2 py-2 text-right">1</td>
                                <td className="px-2 py-2 text-right whitespace-nowrap" title={factor.title}>
                                    {factor.text}
                                </td>
                                <td className="px-2 py-2 text-right">{namedFactor(component, ARTICLE_FACTOR)}</td>
                                <td className="px-2 py-2 text-right">{namedFactor(component, IMPORT_QUOTA)}</td>
                                <td className="px-2 py-2 whitespace-nowrap text-muted-foreground">{component.source || "–"}</td>
                            </tr>
                        );
                    })}
                    {pending.map((group) => (
                        <tr key={group} className="border-b border-border text-muted-foreground">
                            <td className="px-2 py-2 font-semibold whitespace-nowrap text-ink">{t(`offer.configurator.groups.${group}`)}</td>
                            <td className="px-2 py-2" colSpan={10}>
                                {group === ComponentGroups.CUSTOMS
                                    ? [
                                          article !== null && article.customs_tariff !== "" ? t("offer.configurator.customsLine", { tariff: article.customs_tariff }) : "",
                                          article !== null && article.origin !== "" ? t("offer.configurator.originLine", { origin: article.origin }) : "",
                                          t("offer.configurator.pendingCustoms"),
                                      ]
                                          .filter((part) => part !== "")
                                          .join(" · ")
                                    : t("offer.configurator.pendingTransport")}
                            </td>
                            <td className="px-2 py-2 text-right">{formatChf(0)}</td>
                            <td className="px-2 py-2 text-right" colSpan={4}>
                                –
                            </td>
                            <td className="px-2 py-2">{t("offer.configurator.pending")}</td>
                        </tr>
                    ))}
                    <tr className="bg-[#fafafa] font-semibold">
                        <td className="px-2 py-2" colSpan={11}>
                            {t("offer.configurator.total")}
                            {calculation.cost_price !== null && (
                                <span className="ml-3 font-normal text-muted-foreground">{t("offer.configurator.costTotal", { price: formatChf(calculation.cost_price) })}</span>
                            )}
                        </td>
                        <td className="px-2 py-2 text-right">{calculation.calculated_price !== null ? formatChf(calculation.calculated_price) : "–"}</td>
                        <td className="px-2 py-2" colSpan={5} />
                    </tr>
                </tbody>
            </table>
        </div>
    );
};

const VariantChips: FunctionComponent<{ article: ShopArticleInfo; onPick: (colour: string) => void }> = ({ article, onPick }) => {
    const { t } = useTranslation();
    const selected = article.variants.find((variant) => variant.sku === article.selected_variant);
    return (
        <>
            <div className="flex flex-wrap gap-1.5">
                {article.variants.map((variant) => (
                    <button
                        key={variant.sku}
                        type="button"
                        title={t("offer.configurator.variantTitle", { reference: variant.sku, article: variant.supplier_article || "–" })}
                        onClick={() => onPick(variant.colour)}
                        className={cn(
                            "cursor-pointer rounded-md border px-2 py-1 text-xs hover:border-ink",
                            variant.sku === article.selected_variant ? "border-2 border-ink font-semibold" : "border-input",
                        )}
                    >
                        {variant.order_number || variant.sku}
                        {variant.colour !== "" && !variant.order_number.toLowerCase().includes(variant.colour.toLowerCase()) && ` ${variant.colour}`}
                    </button>
                ))}
            </div>
            {selected !== undefined && (
                <p className="text-xs text-muted-foreground">{t("offer.configurator.supplierArticle", { article: selected.supplier_article || "–", reference: selected.sku })}</p>
            )}
        </>
    );
};

const MasterData: FunctionComponent<{ article: ShopArticleInfo | null; calculation: LineCalculation | null }> = ({ article, calculation }) => {
    const { t } = useTranslation();
    const articleComponent = calculation?.components.find((component) => component.group === ComponentGroups.ARTICLE);
    const supplier = article?.supplier || articleComponent?.supplier || "";
    const supplierName = article?.supplier_name || (articleComponent !== undefined && articleComponent.supplier_name !== "Onlineshop" ? articleComponent.supplier_name : "");
    const rows: { label: string; value: string; title?: string }[] = [
        { label: t("offer.configurator.articleGroup"), value: article?.categories.join(", ") || "–" },
        { label: t("offer.configurator.mainSupplier"), value: [supplier, supplierName].filter((part) => part !== "").join(" ") || "–" },
        { label: t("offer.configurator.origin"), value: article?.origin || "–" },
        { label: t("offer.configurator.customsTariff"), value: article?.customs_tariff || "–" },
        { label: t("offer.configurator.minimum"), value: article?.min_quantity != null ? `${formatQuantity(article.min_quantity)} Stk` : "–" },
        ...(article !== null && article.article_note !== "" ? [{ label: t("offer.configurator.articleNote"), value: article.article_note }] : []),
    ];
    return (
        <Panel className="flex flex-col gap-2">
            <PanelLabel>{t("offer.configurator.masterData")}</PanelLabel>
            <dl className="flex flex-col gap-1.5 text-sm">
                {rows.map((row) => (
                    <div key={row.label} className="flex justify-between gap-3" title={row.title}>
                        <dt className="text-muted-foreground">{row.label}</dt>
                        <dd className="text-right">{row.value}</dd>
                    </div>
                ))}
            </dl>
        </Panel>
    );
};

const PriceOption: FunctionComponent<{ isSelected: boolean; onSelect: () => void; label: string; children: ReactNode }> = ({ isSelected, onSelect, label, children }) => (
    <div
        role="radio"
        aria-checked={isSelected}
        tabIndex={0}
        onClick={onSelect}
        onKeyDown={(event) => (event.key === "Enter" || event.key === " ") && event.target === event.currentTarget && onSelect()}
        className={cn("flex cursor-pointer items-center gap-3 rounded-lg border px-3 py-2.5", isSelected ? "border-2 border-ink" : "border-border")}
    >
        <span className={cn("flex size-4 shrink-0 items-center justify-center rounded-full border", isSelected ? "border-ink" : "border-bb-grau-hell")}>
            {isSelected && <span className="size-2 rounded-full bg-ink" />}
        </span>
        <span className="flex-1 text-sm font-medium">{label}</span>
        {children}
    </div>
);

const PriceDifference: FunctionComponent<{ manualPrice: number | null; formulaPrice: number | null; manualMargin: number | null; formulaMargin: number | null }> = ({
    manualPrice,
    formulaPrice,
    manualMargin,
    formulaMargin,
}) => {
    const { t } = useTranslation();
    if (manualPrice === null || formulaPrice === null || manualPrice === formulaPrice) {
        return null;
    }
    const difference = manualPrice - formulaPrice;
    const points = manualMargin !== null && formulaMargin !== null ? (manualMargin - formulaMargin).toFixed(1) : "–";
    return (
        <p className="flex items-center gap-1.5 text-xs">
            <span className={cn("size-2 shrink-0 rounded-full", difference < 0 ? "bg-bb-rot" : "bg-bb-gruen")} />
            {difference < 0
                ? t("offer.configurator.belowFormula", { amount: formatChf(-difference), points: points.replace("-", "−") })
                : t("offer.configurator.aboveFormula", { amount: formatChf(difference), points })}
        </p>
    );
};

const Metric: FunctionComponent<{ label: string; children: ReactNode }> = ({ label, children }) => (
    <div>
        <div className="text-xs text-muted-foreground">{label}</div>
        <div className="text-lg font-bold tabular-nums">{children}</div>
    </div>
);

const MarginTag: FunctionComponent<{ percent: number | null }> = ({ percent }) =>
    percent === null ? null : <span className={cn("rounded px-1 font-semibold text-ink", marginClassName(percent))}>{percent.toFixed(2)} %</span>;
