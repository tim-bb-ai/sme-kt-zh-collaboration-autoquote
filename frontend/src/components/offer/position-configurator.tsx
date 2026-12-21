import { useEffect, useId, useRef, useState } from "react";
import type { FunctionComponent, InputHTMLAttributes, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ChevronLeft, ListPlus, LoaderCircle, RefreshCw, RotateCcw, Sparkles, Trash2 } from "lucide-react";
import { cn } from "cn";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import {
    ActionButton,
    AutoTextarea,
    formatChf,
    formatQuantity,
    JOINED_BOX_CLASS_NAME,
    JOINED_FIELD_CLASS_NAME,
    marginClassName,
    MarginField,
    NumberField,
    Panel,
    PanelLabel,
    priceForMargin,
    SelectField,
    ShopWarning,
} from "@/components/offer/fields";
import { ShopHandlingPanel, SourceCheckPanel } from "@/components/offer/source-check";
import { FinishingFields, finishingCodesOf, finishingValues, useArticleOptions } from "@/components/offer/finishing-fields";
import { ComponentGroups } from "@/services/extraction";
import type { CalculationComponent, ComponentGroup, LineCalculation } from "@/services/extraction";
import { exchangeRatesService } from "@/services/exchange-rates";
import { PositionSources, quoteDraftService } from "@/services/quote-draft";
import type { DraftPosition, DraftPositionUpdate, PkonfigArticle, PositionConfiguration, PositionConfigurationRequest, ShopArticleInfo } from "@/services/quote-draft";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { useDemoMode, useMarginBands, useShownMargins } from "@/hooks/useDemoMode";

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
const BAR_HEADROOM = 1.12;
const MIN_BAR_PERCENT = 0.8;
const RATE_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
type PriceMode = "formula" | "manual";
// Typed values are calculated by the backend after this pause, so every change shows at once in the table, bars and price.
const CALCULATE_DELAY_MS = 200;
// In a cost article of the list, "{article}" stands for the article number of the position (e.g. "{article}_Handling").
const ARTICLE_PLACEHOLDER = "{article}";
const NEW_ROW_STEP = 10;
// The row of a position without a calculation of its own; in the position of shown one-off costs it holds their EK and VP.
const OWN_ROW_KEY = "article|own";
const CHF = "CHF";

const marginPercent = (price: number | null, cost: number | null): number | null =>
    price === null || cost === null || price === 0 ? null : Math.round(((price - cost) / price) * 10000) / 100;

const purchaseOf = (component: CalculationComponent): number =>
    component.purchase_price_in_currency ?? (component.list_price !== null ? component.list_price * (1 - component.supplier_discount_percent / 100) : component.purchase_price);

const rateOf = (component: CalculationComponent): number => component.exchange_rate ?? (RATE_FACTOR in component.factors ? component.factors[RATE_FACTOR] : 1);

// The rate of the sales price: the quote rate where the row has its own (shop articles), else the purchase rate.
const salesRateOf = (component: CalculationComponent): number => component.sales_exchange_rate ?? rateOf(component);

const piecesOf = (component: CalculationComponent): number => (component.quantity > 0 ? component.quantity : 1);

// LF: the factor of the row, or for a given sales price (shop) the factor that price stands for: VP brutto / (EK CHF × AF × IQ).
const supplierFactorOf = (component: CalculationComponent): number => {
    const articleFactor = component.factors[ARTICLE_FACTOR] ?? 1;
    const importQuota = component.factors[IMPORT_QUOTA] ?? 1;
    if (SUPPLIER_FACTOR in component.factors && (component.sales_price === null || component.fixed_price)) {
        return component.factors[SUPPLIER_FACTOR];
    }
    if (component.sales_price !== null) {
        const rate = rateOf(component);
        const base = component.cost_price_per_unit * (rate > 0 ? salesRateOf(component) / rate : 1) * articleFactor * importQuota;
        return base > 0 ? component.gross_price_per_unit / base : 1;
    }
    return Object.entries(component.factors)
        .filter(([name]) => !NAMED_FACTORS.includes(name))
        .reduce((total, [, factor]) => total * factor, 1);
};

// VP brutto as the calculation gives it (EK × Kurs × LF × AF × IQ), for a «VK fix» row next to the fixed price; total for a flat row.
const calculatedGrossOf = (component: CalculationComponent): number => {
    const perPiece =
        purchaseOf(component) *
        piecesOf(component) *
        salesRateOf(component) *
        supplierFactorOf(component) *
        (component.factors[ARTICLE_FACTOR] ?? 1) *
        (component.factors[IMPORT_QUOTA] ?? 1);
    return Math.round(perPiece * 100) / 100;
};

// VP brutto as enventa shows it: the total of a flat row (Pauschal), per piece otherwise.
const grossOf = (component: CalculationComponent): number => {
    if (!component.flat) {
        return component.gross_price_per_unit;
    }
    if (component.sales_price !== null) {
        return component.sales_price * piecesOf(component);
    }
    const factor = Object.entries(component.factors)
        .filter(([name]) => name !== RATE_FACTOR)
        .reduce((total, [, value]) => total * value, 1);
    return purchaseOf(component) * piecesOf(component) * (component.fixed_factor ? salesRateOf(component) : rateOf(component)) * factor;
};

type RowField =
    | "position"
    | "group"
    | "reference"
    | "label"
    | "supplier"
    | "currency"
    | "purchase"
    | "rate"
    | "flat"
    | "gross"
    | "discount"
    | "sales"
    | "quantity"
    | "factor"
    | "articleFactor"
    | "importQuota"
    | "fixed";
type RowValue = string | number | boolean;

interface RowContext {
    orderQuantity: number;
    rates: Record<string, number>;
    quoteRates: Record<string, number>;
    articles: PkonfigArticle[];
    articleReference: string;
    // LF of the position's article row (shop: VP ÷ EK of the export), for cost articles that take it; null without such a row.
    articleLf: number | null;
}

const lfFor = (article: PkonfigArticle, context: RowContext, current: number): number =>
    article.article_lf && context.articleLf !== null ? context.articleLf : (article.factors[SUPPLIER_FACTOR] ?? current);

const articleReferenceOf = (article: PkonfigArticle, articleReference: string): string => article.reference.replace(ARTICLE_PLACEHOLDER, articleReference);
const rateFor = (currency: string, rates: Record<string, number>, current: number): number => (currency === CHF ? 1 : (rates[currency] ?? current));

// The sales rate of a row with a factor of its own (handling): the quote rate of its currency, else the purchase rate.
const salesRateFor = (currency: string, context: RowContext, current: number): number => rateFor(currency, context.quoteRates, rateFor(currency, context.rates, current));

// Shown one-off costs (Tim, 03.12.2026): the steps of an article row are the VP the quote shows. A new EK takes the next higher step; 0
// the step «included» (the one of 0); above the highest step «included» carries the EK as VP, to be checked. The steps are the cost
// articles of the list whose number is the row's start and a number, e.g. «<row>_120».
interface AncillaryStep {
    reference: string;
    label: string;
    sales: number;
    above: boolean;
}

const ancillaryStep = (reference: string, purchase: number, articles: PkonfigArticle[]): AncillaryStep | null => {
    const prefix = reference.replace(/_P$/, "").replace(/[^_]*$/, "");
    if (prefix === "") {
        return null;
    }
    const steps = articles
        .filter((article) => article.reference.startsWith(prefix) && /^\d+$/.test(article.reference.slice(prefix.length)))
        .map((article) => ({ value: Number(article.reference.slice(prefix.length)), article }))
        .sort((first, second) => first.value - second.value);
    const included = steps.find((step) => step.value === 0);
    const higher = steps.find((step) => step.value > 0 && step.value >= purchase);
    if (purchase <= 0 && included !== undefined) {
        return { reference: included.article.reference, label: included.article.label, sales: 0, above: false };
    }
    if (higher !== undefined) {
        return { reference: higher.article.reference, label: higher.article.label, sales: higher.value, above: false };
    }
    return included !== undefined ? { reference: included.article.reference, label: included.article.label, sales: purchase, above: true } : null;
};

// A row as the salesperson changed it (Tim, 01.12.2026: every field of the P-Konfig editable, all that depends on it follows). The row
// is written as enventa calculates: EK in its currency × Kurs × LF × AF × IQ = VP brutto, less bb Rabatt = VP netto. A changed EK, Kurs
// or factor recalculates VP brutto, unless the row is «VK fix»: then the price stays and only cost and margin follow. A typed VP brutto
// or VP netto sets the price of the row.
const editedRow = (component: CalculationComponent, field: RowField, value: RowValue, context: RowContext): CalculationComponent => {
    const values = {
        position: component.position,
        group: component.group,
        reference: component.reference,
        label: component.label,
        supplier: component.supplier,
        currency: component.purchase_currency,
        purchase: purchaseOf(component),
        rate: rateOf(component),
        flat: component.flat,
        discount: component.discount_percent,
        quantity: piecesOf(component),
        factor: supplierFactorOf(component),
        articleFactor: component.factors[ARTICLE_FACTOR] ?? 1,
        importQuota: component.factors[IMPORT_QUOTA] ?? 1,
        fixed: component.fixed_price,
        fixedFactor: component.fixed_factor,
    };
    let given = component.sales_price;
    const frozen = () => given ?? grossOf(component) / piecesOf(component);
    switch (field) {
        case "purchase":
        case "rate":
        case "factor":
        case "articleFactor":
        case "importQuota":
            values[field] = Number(value);
            given = values.fixed ? frozen() : null;
            break;
        case "currency":
            values.currency = String(value).trim().toUpperCase();
            values.rate = rateFor(values.currency, context.rates, values.rate);
            given = values.fixed ? frozen() : null;
            break;
        case "gross":
            given = Number(value) / values.quantity;
            break;
        case "sales": {
            const grossPerUnit = values.discount >= 100 ? Number(value) : Number(value) / (1 - values.discount / 100);
            given = (values.flat ? grossPerUnit * context.orderQuantity : grossPerUnit) / values.quantity;
            break;
        }
        case "fixed":
            values.fixed = Boolean(value);
            if (values.fixed) {
                given = frozen();
            }
            break;
        case "flat":
            values.flat = Boolean(value);
            break;
        case "group":
            values.group = value as ComponentGroup;
            break;
        case "reference": {
            values.reference = String(value).trim();
            const article = context.articles.find((candidate) => articleReferenceOf(candidate, context.articleReference) === values.reference);
            if (article !== undefined && component.manual) {
                // A cost article picked from the list brings its text, group and defaults.
                values.label = article.label;
                values.group = article.group;
                values.flat = article.flat;
                values.currency = article.currency;
                values.rate = rateFor(article.currency, context.rates, values.rate);
                values.factor = lfFor(article, context, values.factor);
                values.fixedFactor = article.fixed_factor;
                values.articleFactor = article.factors[ARTICLE_FACTOR] ?? values.articleFactor;
                values.importQuota = article.factors[IMPORT_QUOTA] ?? values.importQuota;
                given = null;
            }
            break;
        }
        case "position":
        case "discount":
        case "quantity":
            values[field] = Number(value);
            break;
        case "label":
        case "supplier":
            values[field] = String(value);
            break;
    }
    return {
        ...component,
        position: values.position,
        group: values.group,
        reference: values.reference,
        label: values.label,
        supplier: values.supplier,
        purchase_currency: values.currency,
        list_price: null,
        supplier_discount_percent: 0,
        purchase_price: values.purchase,
        purchase_price_in_currency: null,
        exchange_rate: values.rate,
        sales_exchange_rate: values.fixedFactor ? salesRateFor(values.currency, context, values.rate) : component.sales_exchange_rate,
        fixed_factor: values.fixedFactor,
        factors: { [RATE_FACTOR]: values.rate, [SUPPLIER_FACTOR]: values.factor, [ARTICLE_FACTOR]: values.articleFactor, [IMPORT_QUOTA]: values.importQuota },
        flat: values.flat,
        discount_percent: values.discount,
        quantity: values.quantity,
        fixed_price: values.fixed,
        sales_price: given,
        edited: !component.manual,
    };
};

// A row added in the P-Konfig, from a cost article of the list or empty.
const newRow = (article: PkonfigArticle | null, position: number, label: string, source: string, context: RowContext): CalculationComponent => {
    const currency = article?.currency ?? CHF;
    const rate = rateFor(currency, context.rates, 1);
    return {
        position,
        reference: article !== null ? articleReferenceOf(article, context.articleReference) : "",
        label: article?.label ?? label,
        group: article?.group ?? ComponentGroups.ANCILLARY,
        supplier: "",
        supplier_name: "",
        list_price: null,
        supplier_discount_percent: 0,
        flat: article?.flat ?? true,
        factors: {
            [RATE_FACTOR]: rate,
            [SUPPLIER_FACTOR]: article !== null ? lfFor(article, context, 1) : 1,
            [ARTICLE_FACTOR]: article?.factors[ARTICLE_FACTOR] ?? 1,
            [IMPORT_QUOTA]: article?.factors[IMPORT_QUOTA] ?? 1,
        },
        discount_percent: 0,
        purchase_price: article?.purchase_price ?? 0,
        sales_price: null,
        purchase_currency: currency,
        purchase_price_in_currency: null,
        exchange_rate: rate,
        sales_exchange_rate: article?.fixed_factor ? salesRateFor(currency, context, rate) : null,
        source,
        note: article?.note ?? "",
        quantity: 1,
        fixed_price: false,
        fixed_factor: article?.fixed_factor ?? false,
        key: `manual-${Date.now()}-${Math.round(Math.random() * 1e6)}`,
        edited: false,
        manual: true,
        purchase_price_per_unit: 0,
        cost_price_per_unit: 0,
        gross_price_per_unit: 0,
        sales_price_per_unit: 0,
    };
};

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
    const [quantity, setQuantity] = useState(position.quantity);
    const [finishingCodes, setFinishingCodes] = useState(() => finishingCodesOf(position.finishing, position.finishing_sides));
    // Rows changed or added here; they go with every calculation and are saved with «Übernehmen».
    const [edits, setEdits] = useState<CalculationComponent[]>(position.component_edits);
    const [description, setDescription] = useState(position.description);
    const [details, setDetails] = useState(position.details);
    const [mode, setMode] = useState<PriceMode>(position.manual_price !== null ? "manual" : "formula");
    const [manualPrice, setManualPrice] = useState<number | null>(position.manual_price);
    const [isConfirmingDiscard, setIsConfirmingDiscard] = useState(false);
    const [isApplying, setIsApplying] = useState(false);
    const [costArticles, setCostArticles] = useState<PkonfigArticle[]>([]);
    const [rates, setRates] = useState<Record<string, number>>({});
    const [quoteRates, setQuoteRates] = useState<Record<string, number>>({});
    const latestRequest = useRef(0);
    // Set by a change of the finishing until its new finishing line stands in the text (Tim, 15.12.2026: the text follows at once).
    const isFinishingTextDue = useRef(false);
    const latestDetails = useRef(details);
    latestDetails.current = details;
    const shown = useShownMargins();
    const bands = useMarginBands();
    const articleOptions = useArticleOptions(position.source === PositionSources.SHOP ? position.product_reference : null);

    useEffect(() => {
        quoteDraftService
            .getPkonfigArticles()
            .then(setCostArticles)
            .catch(() => setCostArticles([]));
        exchangeRatesService
            .getRates()
            .then((result) => {
                setRates(result.rates);
                setQuoteRates(result.quote_rates);
            })
            .catch(() => setRates({}));
    }, []);

    const finishing = finishingValues(finishingCodes);
    const tried: PositionConfigurationRequest = { color: colour, quantity, ...finishing, component_edits: edits };
    const triedKey = JSON.stringify(tried);

    const calculate = async (request: PositionConfigurationRequest) => {
        if (extractionId === undefined) {
            return;
        }
        const requestNumber = ++latestRequest.current;
        setIsLoading(true);
        setError(null);
        try {
            const sentDetails = latestDetails.current;
            const result = await quoteDraftService.configurePosition(extractionId, position.id, { ...request, details: sentDetails });
            if (requestNumber !== latestRequest.current) {
                return;
            }
            setConfiguration(result);
            if (isFinishingTextDue.current && latestDetails.current === sentDetails) {
                isFinishingTextDue.current = false;
                setDetails(result.finishing_details);
            } else if (isFinishingTextDue.current) {
                // Typed in the meantime: the finishing line goes into the newest text.
                void calculate(request);
            }
        } catch (calculationError) {
            if (requestNumber === latestRequest.current) {
                setError(calculationError instanceof Error ? calculationError.message : String(calculationError));
            }
        } finally {
            if (requestNumber === latestRequest.current) {
                setIsLoading(false);
            }
        }
    };

    useEffect(() => {
        // Calculates again whenever a value is tried (colour, quantity, finishing, a row); «Neukalkulation» calls it directly.
        const timer = window.setTimeout(() => void calculate(tried), CALCULATE_DELAY_MS);
        return () => window.clearTimeout(timer);
    }, [triedKey]);

    const calculation = configuration?.calculation ?? null;
    const hasCalculation = calculation?.has_data === true;
    const cost = hasCalculation ? calculation.cost_price : null;
    const formulaPrice = configuration?.position.formula_price ?? position.formula_price;
    const appliedManual = mode === "manual" ? manualPrice : null;
    const price = appliedManual ?? formulaPrice;
    // Vorzeigemodus: made-up margins (and margins in CHF from them) instead of the real ones; the same values as on the position card.
    const formulaMargin = shown.percent(marginPercent(formulaPrice, cost), `${position.id}|formula`);
    const manualMargin = shown.percent(marginPercent(appliedManual, cost), `${position.id}|manual`);
    const marginSeed = `${position.id}|${appliedManual !== null ? "manual" : "formula"}`;
    const margin = shown.percent(marginPercent(price, cost), marginSeed);
    const formulaMarginAmount = shown.amount(cost !== null && formulaPrice !== null ? formulaPrice - cost : null, formulaPrice, `${position.id}|formula`);
    const marginPerUnit = shown.amount(cost !== null && price !== null ? price - cost : null, price, marginSeed);
    // The cost price as shown: in the Vorzeigemodus price minus the made-up margin, so price and cost do not give the real margin away.
    const shownCost = shown.isDemo && cost !== null && price !== null && marginPerUnit !== null ? price - marginPerUnit : cost;
    const editsChanged = JSON.stringify(edits) !== JSON.stringify(position.component_edits);
    const finishingChanged = finishing.finishing !== position.finishing || finishing.finishing_sides !== position.finishing_sides;
    const isDirty =
        colour !== position.color ||
        quantity !== position.quantity ||
        finishingChanged ||
        editsChanged ||
        description !== position.description ||
        details !== position.details ||
        appliedManual !== position.manual_price;

    const articleRow = calculation?.components.find((component) => component.group === ComponentGroups.ARTICLE && !component.manual);
    const rowContext: RowContext = {
        orderQuantity: quantity,
        rates,
        quoteRates,
        articles: costArticles,
        articleReference: position.product_reference ?? "",
        articleLf: articleRow !== undefined ? Math.round(supplierFactorOf(articleRow) * 10000) / 10000 : null,
    };
    const changeFinishing = (codes: string[]) => {
        isFinishingTextDue.current = true;
        setFinishingCodes(codes);
    };
    const saveRow = (row: CalculationComponent) =>
        setEdits((current) => (current.some((edit) => edit.key === row.key) ? current.map((edit) => (edit.key === row.key ? row : edit)) : [...current, row]));
    const changeRow = (component: CalculationComponent, field: RowField, value: RowValue) => {
        const row = editedRow(component, field, value, rowContext);
        const step =
            position.ancillary_for !== "" && field === "purchase" && component.key === OWN_ROW_KEY ? ancillaryStep(component.reference, Number(value), costArticles) : null;
        saveRow(
            step === null
                ? row
                : {
                      ...row,
                      reference: step.reference,
                      label: step.label,
                      sales_price: step.sales,
                      fixed_price: true,
                      note: step.above ? t("offer.configurator.ancillaryAbove") : row.note,
                  },
        );
    };
    // The article's one-off costs, which «Nebenkosten ausweisen» moves to a position of their own (rows added here stay).
    const hasAncillary =
        position.ancillary_for === "" &&
        !position.ancillary_shown &&
        (calculation?.components.some(
            (component) => component.group === ComponentGroups.ANCILLARY && !component.manual && (component.cost_price_per_unit > 0 || component.sales_price_per_unit > 0),
        ) ??
            false);
    const showAncillary = async () => {
        setIsApplying(true);
        await workspace.showAncillary(position.id);
        setIsApplying(false);
        onClose();
    };
    const dropRow = (key: string) => setEdits((current) => current.filter((edit) => edit.key !== key));
    const addRow = (article: PkonfigArticle | null) => {
        const last = Math.max(0, ...(calculation?.components.map((component) => component.position) ?? []), ...edits.map((edit) => edit.position));
        saveRow(newRow(article, last + NEW_ROW_STEP, t("offer.configurator.freeRow"), t("offer.configurator.manualSource"), rowContext));
    };

    const requestClose = () => (isDirty ? setIsConfirmingDiscard(true) : onClose());

    const apply = async () => {
        const update: DraftPositionUpdate = {};
        if (colour !== position.color) {
            update.color = colour;
        }
        if (quantity !== position.quantity) {
            update.quantity = quantity;
        }
        if (finishingChanged) {
            update.finishing = finishing.finishing;
            update.finishing_sides = finishing.finishing_sides;
        }
        if (editsChanged) {
            update.component_edits = edits;
        }
        if (description !== position.description) {
            update.description = description;
        }
        if (details !== position.details || finishingChanged) {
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
        if (finishingChanged && isFinishingTextDue.current && extractionId !== undefined) {
            // Applied before the new finishing line stood in the text.
            try {
                update.details = (await quoteDraftService.configurePosition(extractionId, position.id, { ...tried, details })).finishing_details;
            } catch (textError) {
                setError(textError instanceof Error ? textError.message : String(textError));
                setIsApplying(false);
                return;
            }
        }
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
                    {hasAncillary && (
                        <ActionButton
                            onClick={() => void showAncillary()}
                            disabled={isDirty || isApplying}
                            title={isDirty ? t("offer.configurator.showAncillaryDirty") : t("offer.configurator.showAncillaryHint")}
                        >
                            <ListPlus />
                            {t("offer.configurator.showAncillary")}
                        </ActionButton>
                    )}
                    <ActionButton onClick={() => void calculate(tried)} disabled={isLoading}>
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
                                {/* Quantity and finishing are tried out here, the setup, print and handling rows follow at once (Tim, 01.12.2026). */}
                                <Panel className="flex flex-col gap-2.5">
                                    <PanelLabel>{t("offer.configurator.setup")}</PanelLabel>
                                    <div className="grid items-end gap-3 sm:grid-cols-[9rem_minmax(0,2fr)_auto]">
                                        <NumberField
                                            label={t("offer.configurator.quantity")}
                                            value={quantity}
                                            onCommit={(value) => value !== null && value > 0 && setQuantity(value)}
                                            inputClassName="font-semibold"
                                        />
                                        {(articleOptions !== null || finishingCodes.length > 0) && (
                                            <FinishingFields codes={finishingCodes} options={articleOptions} onChange={changeFinishing} extraClassName="sm:col-start-2" />
                                        )}
                                    </div>
                                </Panel>
                                {calculation === null ? (
                                    <Panel>
                                        <p className="text-sm text-muted-foreground">{t("offer.configurator.noArticle")}</p>
                                    </Panel>
                                ) : (
                                    <>
                                        <Panel className={cn("transition-opacity", isLoading && "opacity-60")}>
                                            <PanelLabel>{t("offer.configurator.bars")}</PanelLabel>
                                            {hasCalculation && cost !== null && shownCost !== null ? (
                                                <CostBars
                                                    calculation={calculation}
                                                    cost={shownCost}
                                                    scale={cost > 0 ? shownCost / cost : 1}
                                                    formulaPrice={formulaPrice}
                                                    manualPrice={appliedManual}
                                                    margin={margin}
                                                />
                                            ) : (
                                                <p className="mt-3 text-sm text-muted-foreground">{t("offer.configurator.noCost")}</p>
                                            )}
                                        </Panel>
                                        <Panel className={cn("transition-opacity", isLoading && "opacity-60")}>
                                            <div className="mb-2 flex items-center justify-between gap-3">
                                                <PanelLabel>{t("offer.configurator.components")}</PanelLabel>
                                                {/* Ancillary costs are added from bb's list of P-Konfig articles (Tim, 01.12.2026). */}
                                                <SelectField
                                                    value=""
                                                    options={[
                                                        { value: "", label: t("offer.configurator.addCost") },
                                                        ...costArticles.map((article, index) => ({
                                                            value: String(index),
                                                            label: `${articleReferenceOf(article, rowContext.articleReference)} · ${article.label}`,
                                                        })),
                                                        { value: "free", label: t("offer.configurator.freeRow") },
                                                    ]}
                                                    onChange={(choice) => choice !== "" && addRow(choice === "free" ? null : costArticles[Number(choice)])}
                                                    className="w-80"
                                                />
                                            </div>
                                            <ComponentTable
                                                calculation={calculation}
                                                context={rowContext}
                                                costScale={cost !== null && shownCost !== null && cost > 0 ? shownCost / cost : 1}
                                                onChange={changeRow}
                                                onDrop={dropRow}
                                            />
                                            {edits.length > 0 && <p className="mt-2 text-xs text-muted-foreground">{t("offer.configurator.editedRows")}</p>}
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
                                        {/* The whole description lives here (Tim, 01.12.2026): article text and addition in one box, as the PDF
                                            prints them. They stay two texts, as the finishing line in the addition is rewritten with the finishing. */}
                                        <div className="flex flex-col gap-1">
                                            <span className="text-xs text-muted-foreground">{t("offer.configurator.description")}</span>
                                            <div className={JOINED_BOX_CLASS_NAME}>
                                                <AutoTextarea
                                                    value={description}
                                                    rows={3}
                                                    aria-label={t("offer.configurator.description")}
                                                    onChange={(event) => setDescription(event.target.value)}
                                                    className={cn(JOINED_FIELD_CLASS_NAME, "pb-1 font-semibold")}
                                                />
                                                <AutoTextarea
                                                    value={details}
                                                    rows={1}
                                                    aria-label={t("offer.configurator.details")}
                                                    placeholder={t("offer.configurator.details")}
                                                    onChange={(event) => setDetails(event.target.value)}
                                                    className={cn(JOINED_FIELD_CLASS_NAME, "pt-1")}
                                                />
                                            </div>
                                        </div>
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
                                    {bands.good !== null && bands.min !== null && (
                                        <div className="flex gap-1.5 text-[0.7rem] font-semibold">
                                            <span className="rounded bg-bb-gruen px-1.5 py-0.5">{t("offer.configurator.legendGood", { good: bands.good })}</span>
                                            <span className="rounded bg-bb-lachs px-1.5 py-0.5">{t("offer.configurator.legendWatch", { min: bands.min, good: bands.good })}</span>
                                            <span className="rounded bg-bb-rot px-1.5 py-0.5">{t("offer.configurator.legendLow", { min: bands.min })}</span>
                                        </div>
                                    )}
                                    <div className="flex items-baseline justify-between text-sm">
                                        <span className="text-muted-foreground">{t("offer.configurator.costPrice")}</span>
                                        <span className="font-semibold tabular-nums">{shownCost !== null ? formatChf(shownCost) : "–"}</span>
                                    </div>
                                    <PriceOption isSelected={mode === "formula"} onSelect={() => setMode("formula")} label={t("offer.configurator.formula")}>
                                        <div className="text-right">
                                            <div className="font-semibold tabular-nums">{formulaPrice !== null ? formatChf(formulaPrice) : "–"}</div>
                                            {cost !== null && formulaPrice !== null && (
                                                <div className="text-xs text-muted-foreground tabular-nums">
                                                    {t("offer.configurator.margin", { amount: formatChf(formulaMarginAmount ?? 0) })} · <MarginTag percent={formulaMargin} />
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
                                    <PriceDifference
                                        manualPrice={appliedManual}
                                        formulaPrice={formulaPrice}
                                        manualMargin={manualMargin}
                                        formulaMargin={formulaMargin}
                                        isShop={position.source === PositionSources.SHOP}
                                    />
                                    <div className="grid grid-cols-2 gap-x-3 gap-y-2 border-t border-border pt-3">
                                        <Metric label={t("offer.configurator.marginPercent")}>
                                            {/* A typed margin sets the manual price (Tim, 01.12.2026). */}
                                            <MarginField
                                                percent={margin}
                                                isLoss={marginPerUnit !== null && marginPerUnit < 0}
                                                isDisabled={cost === null || shown.isDemo}
                                                onCommit={(percent) => {
                                                    const typedPrice = cost !== null ? priceForMargin(cost, percent) : null;
                                                    if (typedPrice !== null) {
                                                        setManualPrice(typedPrice);
                                                        setMode("manual");
                                                    }
                                                }}
                                                className="w-24"
                                                inputClassName="py-0.5"
                                            />
                                        </Metric>
                                        <Metric label={t("offer.configurator.marginPerUnit")}>{marginPerUnit !== null ? formatChf(marginPerUnit) : "–"}</Metric>
                                        <Metric label={t("offer.configurator.positionValue")}>{price !== null ? formatChf(price * quantity) : "–"}</Metric>
                                        <Metric label={t("offer.configurator.earnings")}>{marginPerUnit !== null ? formatChf(marginPerUnit * quantity) : "–"}</Metric>
                                    </div>
                                </Panel>
                                {configuration.position.warning !== "" && <ShopWarning text={configuration.position.warning} />}
                                {configuration.source_check !== null && extractionId !== undefined && (
                                    <SourceCheckPanel check={configuration.source_check} extractionId={extractionId} orderQuantity={quantity} />
                                )}
                                {configuration.article !== null && calculation !== null && position.source === PositionSources.SHOP && (
                                    <ShopHandlingPanel article={configuration.article} calculation={calculation} hasFinishing={finishing.finishing !== ""} />
                                )}
                                <MasterData article={configuration.article} calculation={calculation} />
                                {configuration.article !== null && configuration.article.supplier_note !== "" && (
                                    <section className="rounded-lg bg-bb-lachs-25 p-4 text-sm">
                                        <PanelLabel className="mb-2 text-ink">{t("offer.configurator.supplierInfo")}</PanelLabel>
                                        <p className="break-words whitespace-pre-line">{configuration.article.supplier_note}</p>
                                    </section>
                                )}
                                {configuration.supplier_notes.map((note) => (
                                    <section key={note.number} className="rounded-lg bg-bb-lachs-25 p-4 text-sm">
                                        <PanelLabel className="mb-2 text-ink">
                                            {t("offer.configurator.supplierMemo")} {note.number} {note.name}
                                        </PanelLabel>
                                        <p className="break-words whitespace-pre-line">{note.memo}</p>
                                    </section>
                                ))}
                                {calculation !== null && calculation.memo !== "" && (
                                    <Panel className="text-sm">
                                        <PanelLabel className="mb-2">{t("offer.configurator.memo")}</PanelLabel>
                                        <p className="break-words whitespace-pre-line">{calculation.memo}</p>
                                    </Panel>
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
    // Factor on the group sums, so they add up to the cost price shown (below 1 or above 1 only in the Vorzeigemodus).
    scale: number;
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
const CostBars: FunctionComponent<CostBarsProps> = ({ calculation, cost, scale, formulaPrice, manualPrice, margin }) => {
    const { t } = useTranslation();
    const sums = costByGroup(calculation);
    const bars: Bar[] = [];
    let start = 0;
    // Zoll only for a position with a customs row: food, where the P-Konfig brings it, or a row the salesperson added (Tim, 08.12.2026).
    const shownGroups = GROUP_ORDER.filter((group) => group !== ComponentGroups.CUSTOMS || calculation.components.some((component) => component.group === ComponentGroups.CUSTOMS));
    shownGroups.forEach((group, index) => {
        const value = sums[group] * scale;
        bars.push({
            key: group,
            label: t(`offer.configurator.groups.${group}`),
            start,
            value,
            text: index === 0 ? formatChf(value) : `${value > 0 ? "+" : ""}${formatChf(value)}`,
            className: index === 0 ? "bg-bb-grau-dunkel" : value === 0 ? "bg-bb-grau-hell" : "bg-bb-grau-dunkel/70",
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

const CELL_CLASS_NAME = "w-full min-w-0 rounded border border-transparent bg-transparent px-1 py-0.5 hover:border-input focus:border-ink focus:bg-white focus:outline-none";
// A one-line cell is as wide as its text, so the table column cannot squeeze it and cut the value (a factor cut to one decimal, Tim 08.12.2026).
// An invisible copy of the text sets the width; a width in «ch» was too narrow for capitals such as 12_AB1234-05. The copy itself
// has no min-width, else the table may shrink it to that minimum.
const LineInput: FunctionComponent<InputHTMLAttributes<HTMLInputElement> & { value: string; minChars: number }> = ({ value, minChars, className, ...props }) => (
    <span className="inline-grid align-middle" style={{ minWidth: `${minChars}ch` }}>
        {/* A field with a list gets room for the arrow Chrome draws for it. */}
        <span aria-hidden className={cn("invisible col-start-1 row-start-1 border border-transparent px-1 py-0.5 whitespace-pre", props.list ? "pr-5" : "pr-1.5", className)}>
            {value}
        </span>
        <input
            {...props}
            value={value}
            size={1}
            className={cn(
                "col-start-1 row-start-1 w-full min-w-0 rounded border border-transparent bg-transparent px-1 py-0.5 hover:border-input focus:border-ink focus:bg-white focus:outline-none",
                className,
            )}
        />
    </span>
);

// "1.2345" for a typed value: up to maxDecimals, at least minDecimals, without thousands separators so it can be typed again.
const inputText = (value: number, minDecimals: number, maxDecimals: number): string =>
    value.toLocaleString("de-CH", { minimumFractionDigits: minDecimals, maximumFractionDigits: maxDecimals, useGrouping: false });

const parseCell = (text: string): number | null => {
    const cleaned = text.replace(/['’\s]/g, "").replace(",", ".");
    if (cleaned === "") {
        return null;
    }
    const number = Number(cleaned);
    return Number.isNaN(number) ? null : number;
};

// A number in the table: typed freely, taken with Enter, Tab or leaving the cell; an invalid text goes back to the value. A typed value
// is shown in the format of the column at once, also when it does not change the value (Tim, 08.12.2026: «5» shows as «5.00»).
const NumberCell: FunctionComponent<{
    value: number;
    onCommit: (value: number) => void;
    minDecimals?: number;
    maxDecimals?: number;
    className?: string;
    title?: string;
    // Shown only, e.g. an EK made up in the Vorzeigemodus that must not be taken as a real value.
    isReadOnly?: boolean;
}> = ({ value, onCommit, isReadOnly = false, minDecimals = 2, maxDecimals = 4, className, title }) => {
    const shown = inputText(value, minDecimals, maxDecimals);
    const [text, setText] = useState(shown);
    useEffect(() => setText(shown), [shown]);
    const commit = () => {
        const number = parseCell(text);
        if (isReadOnly || number === null || number < 0) {
            setText(shown);
            return;
        }
        const formatted = inputText(number, minDecimals, maxDecimals);
        setText(formatted);
        if (formatted !== shown) {
            onCommit(number);
        }
    };
    return (
        <LineInput
            inputMode="decimal"
            value={text}
            minChars={3}
            title={title}
            readOnly={isReadOnly}
            onChange={(event) => setText(event.target.value)}
            onBlur={commit}
            onKeyDown={(event) => {
                if (event.key === "Enter") {
                    event.currentTarget.blur();
                } else if (event.key === "Escape") {
                    setText(shown);
                }
            }}
            className={cn("text-right tabular-nums", className)}
        />
    );
};

// A text in the table; grows with its text (no cut texts, Tim 30.11.2026).
const TextCell: FunctionComponent<{ value: string; onCommit: (value: string) => void; list?: string; multiline?: boolean; className?: string }> = ({
    value,
    onCommit,
    list,
    multiline = false,
    className,
}) => {
    const [text, setText] = useState(value);
    useEffect(() => setText(value), [value]);
    const commit = () => text !== value && onCommit(text);
    if (multiline) {
        return (
            <AutoTextarea
                value={text}
                rows={1}
                onChange={(event) => setText(event.target.value)}
                onBlur={commit}
                className={cn(CELL_CLASS_NAME, "min-w-[12rem] resize-none", className)}
            />
        );
    }
    return (
        <LineInput
            value={text}
            minChars={4}
            list={list}
            onChange={(event) => setText(event.target.value)}
            onBlur={commit}
            onKeyDown={(event) => {
                if (event.key === "Enter") {
                    event.currentTarget.blur();
                } else if (event.key === "Escape") {
                    setText(value);
                }
            }}
            className={className}
        />
    );
};

interface ComponentTableProps {
    calculation: LineCalculation;
    context: RowContext;
    // Factor on the EK shown (1 outside the Vorzeigemodus): EK and Einstand go up by it and the LF down, so EK × Kurs × LF still
    // gives the VP brutto while the margin shown is the made-up one.
    costScale: number;
    onChange: (component: CalculationComponent, field: RowField, value: RowValue) => void;
    onDrop: (key: string) => void;
}

const ComponentTable: FunctionComponent<ComponentTableProps> = ({ calculation, context, costScale, onChange, onDrop }) => {
    const { t } = useTranslation();
    const isDemo = useDemoMode();
    const listId = useId();
    const components = [...calculation.components].sort(
        (first, second) => GROUP_ORDER.indexOf(first.group) - GROUP_ORDER.indexOf(second.group) || first.position - second.position,
    );
    // No «folgt» rows for Zoll or Transport: transport is part of every article position, closing lines have none, and customs
    // only food (Tim, 08.12.2026).
    // The columns of the P-Konfig in enventa (Tim, 01.12.2026): Pos in steps of 10; Artikel is the enventa number with «_P» (only in the
    // P-Konfig); a flat row (Pauschal) has the EK for all pieces, so EK and VP brutto are totals and VP netto is per piece; VP brutto =
    // EK × Kurs × LF × AF × IQ; Menge mostly 1; AF (Artikelfaktor) and IQ (Importquote) come from the shop export; VK fix keeps the price.
    // Every value can be changed (Tim, 01.12.2026); the row is then kept over the calculated one and shown yellow.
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
        "fixed",
        "source",
    ] as const;
    const rightAligned = new Set<string>(["purchase", "rate", "purchaseChf", "gross", "discount", "sales", "quantity", "factor", "articleFactor", "importQuota"]);
    const centred = new Set<string>(["flat", "fixed"]);
    const groupOptions = GROUP_ORDER.map((group) => ({ value: group, label: t(`offer.configurator.groups.${group}`) }));

    return (
        <div className="overflow-x-auto">
            <datalist id={listId}>
                {context.articles.map((costArticle) => (
                    <option key={costArticle.reference} value={articleReferenceOf(costArticle, context.articleReference)}>
                        {costArticle.label}
                    </option>
                ))}
            </datalist>
            <table className="w-full min-w-[1200px] text-sm">
                <thead>
                    <tr className="border-b border-border text-left text-[0.7rem] tracking-[0.06em] text-muted-foreground uppercase">
                        {columns.map((column) => (
                            <th
                                key={column}
                                className={cn("px-2 py-2 font-medium whitespace-nowrap", rightAligned.has(column) && "text-right", centred.has(column) && "text-center")}
                            >
                                {t(`offer.configurator.columns.${column}`)}
                            </th>
                        ))}
                        <th className="px-1 py-2" />
                    </tr>
                </thead>
                <tbody className="tabular-nums">
                    {components.map((component) => {
                        const purchase = purchaseOf(component) * costScale;
                        const rate = rateOf(component);
                        const change = (field: RowField) => (value: RowValue) => onChange(component, field, value);
                        const isChanged = component.edited || component.manual;
                        return (
                            <tr key={component.key} className={cn("border-b border-border align-top", isChanged && "bg-bb-gelb-25")} title={isDemo ? undefined : component.note}>
                                <td className="px-1 py-1.5 whitespace-nowrap">
                                    <NumberCell value={component.position} minDecimals={0} maxDecimals={0} onCommit={change("position")} className="w-12 text-left font-semibold" />
                                    <select
                                        value={component.group}
                                        onChange={(event) => change("group")(event.target.value)}
                                        className="mt-0.5 cursor-pointer bg-transparent text-[0.7rem] text-muted-foreground focus:outline-none"
                                    >
                                        {groupOptions.map((option) => (
                                            <option key={option.value} value={option.value}>
                                                {option.label}
                                            </option>
                                        ))}
                                    </select>
                                </td>
                                <td className="px-1 py-1.5 text-xs whitespace-nowrap">
                                    {/* The article number of the P-Konfig with «_P»; the list offers bb's cost articles. */}
                                    <TextCell value={component.reference} list={listId} onCommit={change("reference")} />
                                    {component.reference !== "" && <div className="px-1 text-[0.7rem] text-muted-foreground">{pkonfigArticle(component.reference)}</div>}
                                </td>
                                <td className="px-1 py-1.5">
                                    <TextCell value={component.label} multiline onCommit={change("label")} />
                                </td>
                                <td className="px-1 py-1.5 whitespace-nowrap" title={component.supplier_name}>
                                    <TextCell value={component.supplier} onCommit={change("supplier")} />
                                </td>
                                <td className="px-1 py-1.5 whitespace-nowrap">
                                    <TextCell value={component.purchase_currency} onCommit={change("currency")} className="uppercase" />
                                </td>
                                <td
                                    className="px-1 py-1.5 text-right whitespace-nowrap"
                                    title={
                                        !isDemo && component.list_price !== null && component.supplier_discount_percent > 0
                                            ? t("offer.configurator.listPrice", { price: RATE_FORMAT.format(component.list_price), percent: component.supplier_discount_percent })
                                            : undefined
                                    }
                                >
                                    <NumberCell value={purchase} isReadOnly={isDemo} onCommit={change("purchase")} />
                                    {component.list_price !== null && component.supplier_discount_percent > 0 && (
                                        <div className="text-[0.7rem] text-muted-foreground">−{component.supplier_discount_percent} %</div>
                                    )}
                                </td>
                                <td className="px-1 py-1.5 text-right">
                                    <NumberCell value={rate} onCommit={change("rate")} />
                                    {/* The quote rate the sales price is calculated with, when it is not the purchase rate (shop articles). */}
                                    {component.sales_exchange_rate !== null && component.sales_exchange_rate !== rate && (
                                        <div className="px-1 text-[0.7rem] whitespace-nowrap text-muted-foreground" title={t("offer.configurator.salesRateHint")}>
                                            {t("offer.configurator.salesRate", { rate: RATE_FORMAT.format(component.sales_exchange_rate) })}
                                        </div>
                                    )}
                                </td>
                                <td className="px-2 py-2 text-right">{formatChf(purchase * rate)}</td>
                                <td className="px-2 py-2 text-center">
                                    {/* Pauschal: the EK is for all pieces; without, it is per piece (Tim, 01.12.2026). */}
                                    <input
                                        type="checkbox"
                                        checked={component.flat}
                                        onChange={(event) => change("flat")(event.target.checked)}
                                        aria-label={t("offer.configurator.columns.flat")}
                                        className="size-4 cursor-pointer accent-ink"
                                    />
                                </td>
                                <td className="px-1 py-1.5 text-right">
                                    <NumberCell value={grossOf(component)} maxDecimals={2} onCommit={change("gross")} />
                                    {/* VK fix: the price stays, the stored calculation is shown below it (Tim, 01.12.2026). */}
                                    {component.fixed_price && (
                                        <div className="px-1 text-[0.7rem] whitespace-nowrap text-muted-foreground">
                                            {t("offer.configurator.calculatedGross", { price: formatChf(calculatedGrossOf(component)) })}
                                        </div>
                                    )}
                                </td>
                                <td className="px-1 py-1.5 text-right whitespace-nowrap">
                                    {/* The bb Rabatt applies to the article row only (Tim, 02.12.2026); a row that still has one can clear it. */}
                                    {(component.group === ComponentGroups.ARTICLE || component.discount_percent !== 0) && (
                                        <NumberCell value={component.discount_percent} minDecimals={0} maxDecimals={2} onCommit={change("discount")} />
                                    )}
                                </td>
                                <td className="px-1 py-1.5 text-right">
                                    <NumberCell value={component.sales_price_per_unit} maxDecimals={2} onCommit={change("sales")} className="font-semibold" />
                                </td>
                                <td className="px-1 py-1.5 text-right">
                                    <NumberCell value={piecesOf(component)} minDecimals={0} maxDecimals={3} onCommit={change("quantity")} />
                                </td>
                                <td className="px-1 py-1.5 text-right whitespace-nowrap">
                                    <NumberCell
                                        value={supplierFactorOf(component) / costScale}
                                        maxDecimals={2}
                                        isReadOnly={isDemo}
                                        onCommit={change("factor")}
                                        title={component.sales_price !== null && !component.fixed_price ? t("offer.configurator.fromShop") : undefined}
                                    />
                                </td>
                                <td className="px-1 py-1.5 text-right">
                                    <NumberCell value={component.factors[ARTICLE_FACTOR] ?? 1} onCommit={change("articleFactor")} />
                                </td>
                                <td className="px-1 py-1.5 text-right">
                                    <NumberCell value={component.factors[IMPORT_QUOTA] ?? 1} onCommit={change("importQuota")} />
                                </td>
                                <td className="px-2 py-2 text-center" title={t("offer.configurator.fixedHint")}>
                                    <input
                                        type="checkbox"
                                        checked={component.fixed_price}
                                        onChange={(event) => change("fixed")(event.target.checked)}
                                        aria-label={t("offer.configurator.columns.fixed")}
                                        className="size-4 cursor-pointer accent-ink"
                                    />
                                </td>
                                <td className="px-2 py-2 whitespace-nowrap text-muted-foreground">{component.source || "–"}</td>
                                <td className="px-1 py-1.5">
                                    {component.manual ? (
                                        <button
                                            type="button"
                                            title={t("offer.configurator.removeRow")}
                                            aria-label={t("offer.configurator.removeRow")}
                                            onClick={() => onDrop(component.key)}
                                            className="cursor-pointer rounded p-1 text-muted-foreground hover:bg-surface hover:text-ink [&_svg]:size-4"
                                        >
                                            <Trash2 />
                                        </button>
                                    ) : (
                                        component.edited && (
                                            <button
                                                type="button"
                                                title={t("offer.configurator.resetRow")}
                                                aria-label={t("offer.configurator.resetRow")}
                                                onClick={() => onDrop(component.key)}
                                                className="cursor-pointer rounded p-1 text-muted-foreground hover:bg-surface hover:text-ink [&_svg]:size-4"
                                            >
                                                <RotateCcw />
                                            </button>
                                        )
                                    )}
                                </td>
                            </tr>
                        );
                    })}
                    <tr className="bg-[#fafafa] font-semibold">
                        <td className="px-2 py-2" colSpan={11}>
                            {t("offer.configurator.total")}
                            {calculation.cost_price !== null && !isDemo && (
                                <span className="ml-3 font-normal text-muted-foreground">{t("offer.configurator.costTotal", { price: formatChf(calculation.cost_price) })}</span>
                            )}
                        </td>
                        <td className="px-2 py-2 text-right">{calculation.calculated_price !== null ? formatChf(calculation.calculated_price) : "–"}</td>
                        <td className="px-2 py-2" colSpan={7} />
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
    const selected = article?.variants.find((variant) => variant.sku === article.selected_variant);
    const supplier = article?.supplier || articleComponent?.supplier || "";
    const supplierName = article?.supplier_name || (articleComponent !== undefined && articleComponent.supplier_name !== "Onlineshop" ? articleComponent.supplier_name : "");
    const rows: { label: string; value: string; title?: string }[] = [
        { label: t("offer.configurator.articleGroup"), value: article?.categories.join(", ") || "–" },
        { label: t("offer.configurator.mainSupplier"), value: [supplier, supplierName].filter((part) => part !== "").join(" ") || "–" },
        { label: t("offer.configurator.origin"), value: article?.origin || "–" },
        { label: t("offer.configurator.customsTariff"), value: article?.customs_tariff || "–" },
        { label: t("offer.configurator.minimum"), value: article?.min_quantity != null ? `${formatQuantity(article.min_quantity)} Stk` : "–" },
        ...(selected !== undefined && selected.discount_group !== "" ? [{ label: t("offer.configurator.discountGroup"), value: selected.discount_group }] : []),
        ...(selected?.fixed_sales_price === true ? [{ label: t("offer.configurator.fixedPrice"), value: t("offer.configurator.yes") }] : []),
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

const PriceDifference: FunctionComponent<{
    manualPrice: number | null;
    formulaPrice: number | null;
    manualMargin: number | null;
    formulaMargin: number | null;
    // Shop articles compare with the shop price.
    isShop: boolean;
}> = ({ manualPrice, formulaPrice, manualMargin, formulaMargin, isShop }) => {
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
                ? t(isShop ? "offer.configurator.belowShop" : "offer.configurator.belowFormula", { amount: formatChf(-difference), points: points.replace("-", "−") })
                : t(isShop ? "offer.configurator.aboveShop" : "offer.configurator.aboveFormula", { amount: formatChf(difference), points })}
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
