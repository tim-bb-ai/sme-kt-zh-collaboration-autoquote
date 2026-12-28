import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { LoaderCircleIcon, SaveIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { AdminPageHeader } from "@/components/admin/admin-page-header";
import { AdminSection } from "@/components/admin/admin-section";
import { SEGMENTS_CLASS_NAME, segmentClassName } from "@/components/offer/fields";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatTokens, formatTotalsCost, formatUsd } from "@/components/usage-format";
import { UsagePeriods, usageService } from "@/services/usage";
import type { ModelPrice, UsageBucket, UsageOverview, UsagePeriod, UsageTotals } from "@/services/usage";

const getErrorDetail = (error: unknown): string => (error instanceof Error ? error.message : String(error));
const DAY_FORMAT = new Intl.DateTimeFormat("de-CH", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric" });
const SHORT_DAY_FORMAT = new Intl.DateTimeFormat("de-CH", { day: "2-digit", month: "2-digit" });
const MONTH_FORMAT = new Intl.DateTimeFormat("de-CH", { month: "long", year: "numeric" });
const RATE_FORMAT = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 4 });
const DAYS_PER_WEEK = 7;
const MS_PER_DAY = 86_400_000;
const PERIOD_OPTIONS: UsagePeriod[] = [UsagePeriods.DAY, UsagePeriods.WEEK, UsagePeriods.MONTH];

// ISO calendar week (weeks start on Monday, week 1 holds the first Thursday).
const isoWeek = (day: Date): number => {
    const thursday = new Date(Date.UTC(day.getFullYear(), day.getMonth(), day.getDate() + 3 - ((day.getDay() + 6) % DAYS_PER_WEEK)));
    const firstThursday = new Date(Date.UTC(thursday.getUTCFullYear(), 0, 4));
    return 1 + Math.round((thursday.getTime() - firstThursday.getTime()) / MS_PER_DAY / DAYS_PER_WEEK);
};

const parseDay = (value: string): Date => {
    const [year, month, day] = value.split("-").map(Number);
    return new Date(year, month - 1, day);
};

// A price field: empty is allowed only where the price is optional.
interface PriceRow {
    model: string;
    input: string;
    cachedInput: string;
    output: string;
    stored: ModelPrice;
}

const toText = (value: number | null): string => (value === null ? "" : String(value));
const parseNumber = (value: string): number | null => {
    const trimmed = value.trim().replace(",", ".");
    if (trimmed === "") {
        return null;
    }
    const parsed = Number(trimmed);
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : Number.NaN;
};

// What the calls to the model provider cost per day, week and month (Tim, 14.12.2026), and the list prices they are priced with.
export const ApiCostsPanel: FunctionComponent = () => {
    const { t } = useTranslation();
    const [period, setPeriod] = useState<UsagePeriod>(UsagePeriods.DAY);
    const [overview, setOverview] = useState<UsageOverview | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [reloadKey, setReloadKey] = useState(0);

    useEffect(() => {
        let isCurrent = true;
        usageService
            .getOverview(period)
            .then((result) => {
                if (isCurrent) {
                    setOverview(result);
                    setError(null);
                }
            })
            .catch((caught: unknown) => {
                if (isCurrent) {
                    setError(t("admin.apiCosts.loadError", { detail: getErrorDetail(caught) }));
                }
            });
        return () => {
            isCurrent = false;
        };
    }, [period, reloadKey]);

    const bucketLabel = (bucket: UsageBucket): string => {
        const start = parseDay(bucket.start);
        if (period === UsagePeriods.WEEK) {
            const end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + DAYS_PER_WEEK - 1);
            return t("admin.apiCosts.week", { week: isoWeek(start), from: SHORT_DAY_FORMAT.format(start), to: SHORT_DAY_FORMAT.format(end) });
        }
        return period === UsagePeriods.MONTH ? MONTH_FORMAT.format(start) : DAY_FORMAT.format(start);
    };

    return (
        <div className="flex min-w-0 flex-1 flex-col gap-6">
            <AdminPageHeader
                title={t("admin.apiCosts.title")}
                description={t("admin.apiCosts.description")}
                meta={
                    overview === null
                        ? undefined
                        : overview.usd_rate !== null
                          ? t("admin.apiCosts.rate", { rate: RATE_FORMAT.format(overview.usd_rate) })
                          : t("admin.apiCosts.noRate")
                }
            />
            {error !== null && <p className="text-sm text-destructive">{error}</p>}
            {overview === null ? (
                error === null && <LoaderCircleIcon className="size-5 animate-spin text-muted-foreground" />
            ) : (
                <>
                    <div className="grid gap-4 sm:grid-cols-3">
                        <SummaryCard label={t("admin.apiCosts.today")} totals={overview.today} />
                        <SummaryCard label={t("admin.apiCosts.thisWeek")} totals={overview.this_week} />
                        <SummaryCard label={t("admin.apiCosts.thisMonth")} totals={overview.this_month} />
                    </div>
                    <AdminSection
                        id="api-costs-periods"
                        title={t("admin.apiCosts.history")}
                        actions={
                            <div role="group" aria-label={t("admin.apiCosts.period")} className={SEGMENTS_CLASS_NAME}>
                                {PERIOD_OPTIONS.map((option) => (
                                    <button
                                        key={option}
                                        type="button"
                                        aria-pressed={period === option}
                                        onClick={() => setPeriod(option)}
                                        className={cn(segmentClassName(period === option), "px-3")}
                                    >
                                        {t(`admin.apiCosts.periods.${option}`)}
                                    </button>
                                ))}
                            </div>
                        }
                    >
                        <div className="overflow-x-auto">
                            <table className="w-full text-sm leading-5 tabular-nums [&_td]:pr-6 [&_td:last-child]:pr-0 [&_th]:pr-6 [&_th:last-child]:pr-0">
                                <thead>
                                    <tr className="border-b border-border text-left text-xs leading-4 text-muted-foreground">
                                        <th className="pb-2 font-normal">{t("admin.apiCosts.columns.period")}</th>
                                        <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.runs")}</th>
                                        <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.calls")}</th>
                                        <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.inputTokens")}</th>
                                        <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.outputTokens")}</th>
                                        <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.cost")}</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {overview.buckets.map((bucket) => (
                                        <tr key={bucket.start} className={cn("border-b border-border last:border-0", bucket.calls === 0 && "text-muted-foreground")}>
                                            <td className="py-2">{bucketLabel(bucket)}</td>
                                            <td className="py-2 text-right">{bucket.runs}</td>
                                            <td className="py-2 text-right">{bucket.calls}</td>
                                            <td className="py-2 text-right">{formatTokens(bucket.input_tokens)}</td>
                                            <td className="py-2 text-right">{formatTokens(bucket.output_tokens)}</td>
                                            <td className="py-2 text-right font-semibold whitespace-nowrap" title={formatUsd(bucket.cost_usd)}>
                                                {bucket.calls === 0 ? "" : formatTotalsCost(bucket)}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    </AdminSection>
                    {overview.by_model.length > 0 && (
                        <AdminSection id="api-costs-models" title={t("admin.apiCosts.byModel")}>
                            <div className="overflow-x-auto">
                                <table className="w-full text-sm leading-5 tabular-nums [&_td]:pr-6 [&_td:last-child]:pr-0 [&_th]:pr-6 [&_th:last-child]:pr-0">
                                    <thead>
                                        <tr className="border-b border-border text-left text-xs leading-4 text-muted-foreground">
                                            <th className="pb-2 font-normal">{t("admin.apiCosts.columns.model")}</th>
                                            <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.calls")}</th>
                                            <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.inputTokens")}</th>
                                            <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.outputTokens")}</th>
                                            <th className="pb-2 text-right font-normal">{t("admin.apiCosts.columns.cost")}</th>
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {overview.by_model.map((model) => (
                                            <tr key={model.model} className="border-b border-border last:border-0">
                                                <td className="py-2 break-all">{model.model}</td>
                                                <td className="py-2 text-right">{model.calls}</td>
                                                <td className="py-2 text-right">{formatTokens(model.input_tokens)}</td>
                                                <td className="py-2 text-right">{formatTokens(model.output_tokens)}</td>
                                                <td className="py-2 text-right font-semibold whitespace-nowrap" title={formatUsd(model.cost_usd)}>
                                                    {model.models_without_price.length > 0 ? (
                                                        <span className="text-destructive">{t("admin.apiCosts.noPrice")}</span>
                                                    ) : (
                                                        formatTotalsCost(model)
                                                    )}
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        </AdminSection>
                    )}
                </>
            )}
            <PricesEditor onSaved={() => setReloadKey((key) => key + 1)} />
        </div>
    );
};

const SummaryCard: FunctionComponent<{ label: string; totals: UsageTotals }> = ({ label, totals }) => {
    const { t } = useTranslation();

    return (
        <div className="flex flex-col gap-1 rounded-xl border border-border bg-card px-6 py-5 shadow-panel">
            <span className="text-sm leading-5 font-semibold">{label}</span>
            <span className="text-2xl leading-8 font-bold tabular-nums" title={formatUsd(totals.cost_usd)}>
                {formatTotalsCost(totals)}
            </span>
            <span className="text-xs leading-4 text-muted-foreground">{t("admin.apiCosts.summary", { runs: totals.runs, calls: totals.calls })}</span>
            {totals.models_without_price.length > 0 && (
                <span className="text-xs break-words text-destructive">{t("admin.apiCosts.missingPrice", { models: totals.models_without_price.join(", ") })}</span>
            )}
        </div>
    );
};

const PricesEditor: FunctionComponent<{ onSaved: () => void }> = ({ onSaved }) => {
    const { t } = useTranslation();
    const [rows, setRows] = useState<PriceRow[] | null>(null);
    const [isSaving, setIsSaving] = useState(false);
    const [message, setMessage] = useState<{ isError: boolean; text: string } | null>(null);

    const load = (models: Record<string, ModelPrice>) =>
        setRows(
            Object.entries(models).map(([model, price]) => ({
                model,
                input: toText(price.input),
                cachedInput: toText(price.cached_input),
                output: toText(price.output),
                stored: price,
            })),
        );

    useEffect(() => {
        usageService
            .getPrices()
            .then((prices) => load(prices.models))
            .catch((caught: unknown) => {
                setRows([]);
                setMessage({ isError: true, text: t("admin.apiCosts.prices.loadError", { detail: getErrorDetail(caught) }) });
            });
    }, []);

    const update = (model: string, changes: Partial<PriceRow>) => setRows((current) => (current ?? []).map((row) => (row.model === model ? { ...row, ...changes } : row)));

    const save = async () => {
        if (rows === null) {
            return;
        }
        const models: Record<string, ModelPrice> = {};
        for (const row of rows) {
            const input = parseNumber(row.input);
            const cachedInput = parseNumber(row.cachedInput);
            const output = parseNumber(row.output);
            if ([input, cachedInput, output].some((value) => value !== null && Number.isNaN(value))) {
                setMessage({ isError: true, text: t("admin.apiCosts.prices.invalid", { model: row.model }) });
                return;
            }
            // The long-context prices are kept as they are; they apply only to very large requests.
            models[row.model] = { ...row.stored, input: input ?? 0, cached_input: cachedInput, output: output ?? 0 };
        }
        setIsSaving(true);
        setMessage(null);
        try {
            const result = await usageService.setPrices({ models });
            load(result.models);
            setMessage({ isError: false, text: t("admin.apiCosts.prices.saved") });
            onSaved();
        } catch (caught: unknown) {
            setMessage({ isError: true, text: t("admin.apiCosts.prices.error", { detail: getErrorDetail(caught) }) });
        } finally {
            setIsSaving(false);
        }
    };

    return (
        <AdminSection id="api-costs-prices" title={t("admin.apiCosts.prices.title")} text={t("admin.apiCosts.prices.text")}>
            {rows === null ? (
                <LoaderCircleIcon className="size-5 animate-spin text-muted-foreground" />
            ) : rows.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("admin.apiCosts.prices.none")}</p>
            ) : (
                <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                        <thead>
                            <tr className="text-left text-xs leading-4 text-muted-foreground">
                                <th className="py-1 font-normal">{t("admin.apiCosts.columns.model")}</th>
                                <th className="py-1 pl-4 text-right font-normal">{t("admin.apiCosts.prices.input")}</th>
                                <th className="py-1 pl-4 text-right font-normal">{t("admin.apiCosts.prices.cachedInput")}</th>
                                <th className="py-1 pl-4 text-right font-normal">{t("admin.apiCosts.prices.output")}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((row) => (
                                <tr key={row.model}>
                                    <td className="py-1 align-middle font-semibold break-all">{row.model}</td>
                                    <td className="py-1 pl-4 align-middle">
                                        <Input
                                            aria-label={t("admin.apiCosts.prices.inputFor", { model: row.model })}
                                            className="ml-auto block w-28 text-right tabular-nums"
                                            inputMode="decimal"
                                            value={row.input}
                                            onChange={(event) => update(row.model, { input: event.target.value })}
                                        />
                                    </td>
                                    <td className="py-1 pl-4 align-middle">
                                        <Input
                                            aria-label={t("admin.apiCosts.prices.cachedInputFor", { model: row.model })}
                                            className="ml-auto block w-28 text-right tabular-nums"
                                            inputMode="decimal"
                                            placeholder={t("admin.apiCosts.prices.optional")}
                                            value={row.cachedInput}
                                            onChange={(event) => update(row.model, { cachedInput: event.target.value })}
                                        />
                                    </td>
                                    <td className="py-1 pl-4 align-middle">
                                        <Input
                                            aria-label={t("admin.apiCosts.prices.outputFor", { model: row.model })}
                                            className="ml-auto block w-28 text-right tabular-nums"
                                            inputMode="decimal"
                                            value={row.output}
                                            onChange={(event) => update(row.model, { output: event.target.value })}
                                        />
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
            <div className="flex flex-wrap items-center gap-3">
                <Button disabled={rows === null || rows.length === 0 || isSaving} onClick={() => void save()}>
                    {isSaving ? <LoaderCircleIcon className="animate-spin" /> : <SaveIcon />}
                    {t("admin.apiCosts.prices.save")}
                </Button>
                {message !== null && <span className={message.isError ? "text-sm text-destructive" : "text-sm text-muted-foreground"}>{message.text}</span>}
            </div>
        </AdminSection>
    );
};
