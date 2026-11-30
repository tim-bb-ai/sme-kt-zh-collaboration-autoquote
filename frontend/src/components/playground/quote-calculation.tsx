import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { InfoIcon, LoaderCircleIcon, TriangleAlertIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { formatUnitPrice } from "@/lib/products";
import { cn } from "@/lib/utils";
import { extractionService } from "@/services/extraction";
import type { CalculationComponent, Extraction, LineCalculation, QuoteCalculation } from "@/services/extraction";

const COLUMNS_CLASS_NAME = "grid grid-cols-[minmax(140px,1fr)_64px_88px_64px_56px_64px] gap-x-2";

const numberFormatter = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 4 });
const percentFormatter = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const formatPercent = (value: number | null): string => (value === null ? "–" : `${percentFormatter.format(value)} %`);
const formatAmount = (value: number | null): string => (value === null ? "–" : formatUnitPrice(value));

interface Props {
    extractionId: Extraction["id"];
}

// Shows how each quote price is built bottom-up, like the product configurator (P-Kon) in the ERP. Loaded when the tab opens;
// the purchase prices come from the backend and are never part of the quote itself.
export const QuoteCalculationPanel: FunctionComponent<Props> = (props: Props) => {
    const { extractionId } = props;
    const { t } = useTranslation();
    const [calculation, setCalculation] = useState<QuoteCalculation | null>(null);
    const [hasError, setHasError] = useState(false);

    useEffect(() => {
        const loadCalculation = async () => {
            try {
                setCalculation(await extractionService.getQuoteCalculation(extractionId));
            } catch {
                setHasError(true);
            }
        };
        void loadCalculation();
    }, [extractionId]);

    if (hasError) {
        return (
            <div role="alert" className="flex items-start gap-3 rounded-lg bg-warning/20 px-4 py-3 text-sm text-ink">
                <TriangleAlertIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                <span>{t("playground.calculation.loadError")}</span>
            </div>
        );
    }
    if (calculation === null) {
        return (
            <div role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <LoaderCircleIcon aria-hidden="true" className="size-4 animate-spin" />
                {t("playground.calculation.loading")}
            </div>
        );
    }

    return (
        <div className="flex flex-col gap-8">
            <p className="text-sm text-muted-foreground">{t("playground.calculation.description")}</p>
            {calculation.lines.map((line, lineIndex) => (
                <LineCalculationView key={lineIndex} line={line} />
            ))}
        </div>
    );
};

const LineCalculationView: FunctionComponent<{ line: LineCalculation }> = (props) => {
    const { line } = props;
    const { t } = useTranslation();

    return (
        <section className="flex flex-col gap-3">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 className="text-lg">{line.description}</h3>
                <span className="text-sm text-muted-foreground">
                    {line.product_reference !== null && <code className="mr-3">{line.product_reference}</code>}
                    {t("playground.calculation.quantity", { quantity: line.quantity })}
                </span>
            </div>

            {!line.has_data ? (
                <div className="flex items-start gap-3 rounded-lg bg-surface px-4 py-3 text-sm text-muted-foreground">
                    <InfoIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                    <span>
                        {t("playground.calculation.noData")} {t("playground.calculation.quotedPrice")}: {formatUnitPrice(line.quoted_price)}
                    </span>
                </div>
            ) : (
                <>
                    {line.note !== "" && <p className="text-sm text-muted-foreground">{line.note}</p>}
                    <div className="overflow-x-auto">
                        <div className="min-w-[520px]">
                            <div aria-hidden="true" className={cn(COLUMNS_CLASS_NAME, "px-3 pb-2.5 text-xs font-medium tracking-[0.05em] text-muted-foreground uppercase")}>
                                <span>{t("playground.calculation.columns.label")}</span>
                                <span className="text-right">{t("playground.calculation.columns.purchasePrice")}</span>
                                <span>{t("playground.calculation.columns.factors")}</span>
                                <span className="text-right">{t("playground.calculation.columns.grossPrice")}</span>
                                <span className="text-right">{t("playground.calculation.columns.discount")}</span>
                                <span className="text-right">{t("playground.calculation.columns.salesPrice")}</span>
                            </div>
                            {line.components.map((component) => (
                                <ComponentRow key={`${component.position}-${component.reference}`} component={component} />
                            ))}
                            <div className={cn(COLUMNS_CLASS_NAME, "border-t-2 border-ink p-3 text-sm font-semibold")}>
                                <span>{t("playground.calculation.perUnit")}</span>
                                <span className="text-right">{formatAmount(line.cost_price)}</span>
                                <span />
                                <span />
                                <span />
                                <span className="text-right">{formatAmount(line.calculated_price)}</span>
                            </div>
                        </div>
                    </div>
                    <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                        <SummaryTile label={t("playground.calculation.costPrice")} value={formatAmount(line.cost_price)} />
                        <SummaryTile
                            label={t("playground.calculation.calculatedPrice")}
                            value={formatAmount(line.calculated_price)}
                            margin={t("playground.calculation.margin", {
                                amount: formatAmount(line.calculated_margin),
                                percent: formatPercent(line.calculated_margin_percent),
                            })}
                        />
                        <SummaryTile
                            label={t("playground.calculation.quotedPrice")}
                            value={formatAmount(line.quoted_price)}
                            margin={t("playground.calculation.margin", {
                                amount: formatAmount(line.quoted_margin),
                                percent: formatPercent(line.quoted_margin_percent),
                            })}
                            isHighlighted
                        />
                    </dl>
                </>
            )}
        </section>
    );
};

const ComponentRow: FunctionComponent<{ component: CalculationComponent }> = (props) => {
    const { component } = props;
    const { t } = useTranslation();
    const factors = Object.entries(component.factors);
    const isEmpty = component.purchase_price_per_unit === 0 && component.sales_price_per_unit === 0;
    const supplier = [component.supplier, component.supplier_name].filter((part) => part !== "").join(" ");

    return (
        <div className={cn(COLUMNS_CLASS_NAME, "items-start border-t border-border p-3 text-sm", isEmpty && "text-muted-foreground")}>
            <span className="flex min-w-0 flex-col gap-1 [overflow-wrap:anywhere]">
                <code className="text-[0.75rem] text-muted-foreground">
                    {component.position} · {component.reference}
                </code>
                {component.label}
                {supplier !== "" && <span className="text-xs text-muted-foreground">{supplier}</span>}
                {component.list_price !== null && (
                    <span className="text-xs text-muted-foreground">
                        {t("playground.calculation.listPrice", {
                            price: formatUnitPrice(component.list_price),
                            discount: numberFormatter.format(component.supplier_discount_percent),
                        })}
                    </span>
                )}
                {component.flat && <span className="text-xs text-muted-foreground">{t("playground.calculation.flat")}</span>}
                {component.note !== "" && <span className="text-xs text-muted-foreground">{component.note}</span>}
            </span>
            <span className="text-right">{formatUnitPrice(component.purchase_price_per_unit)}</span>
            <span className="flex flex-col">
                {factors.length === 0
                    ? "–"
                    : factors.map(([name, value]) => (
                          <span key={name}>
                              {name} × {numberFormatter.format(value)}
                          </span>
                      ))}
            </span>
            <span className="text-right">{formatUnitPrice(component.gross_price_per_unit)}</span>
            <span className="text-right">{component.discount_percent === 0 ? "–" : `${numberFormatter.format(component.discount_percent)} %`}</span>
            <span className="text-right">{formatUnitPrice(component.sales_price_per_unit)}</span>
        </div>
    );
};

const SummaryTile: FunctionComponent<{ label: string; value: string; margin?: string; isHighlighted?: boolean }> = (props) => {
    const { label, value, margin, isHighlighted = false } = props;

    return (
        <div className={cn("flex flex-col gap-1 rounded-lg border px-4 py-3", isHighlighted ? "border-ink" : "border-border")}>
            <dt className="text-xs font-medium tracking-[0.05em] text-muted-foreground uppercase">{label}</dt>
            <dd className="text-xl font-semibold">{value}</dd>
            {margin !== undefined && <dd className="text-sm text-muted-foreground">{margin}</dd>}
        </div>
    );
};
