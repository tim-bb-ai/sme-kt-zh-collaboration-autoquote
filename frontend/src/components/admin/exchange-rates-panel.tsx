import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { LoaderCircleIcon, PlusIcon, SaveIcon, Trash2Icon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { exchangeRatesService } from "@/services/exchange-rates";
import type { ExchangeRates } from "@/services/exchange-rates";

interface RateRow {
    id: number;
    currency: string;
    rate: string;
    // Empty: the purchase rate also applies to quotes in this currency.
    quoteRate: string;
    isNew: boolean;
}

const CURRENCY_PATTERN = /^[A-Z]{3}$/;
const BASE_CURRENCY = "CHF";

const getErrorDetail = (error: unknown): string => (error instanceof Error ? error.message : String(error));
// Accepts «1.10» and «1,10».
const parseRate = (text: string): number => Number(text.trim().replace(",", "."));
const toRows = ({ rates, quote_rates }: ExchangeRates): RateRow[] =>
    Object.entries(rates)
        .sort(([first], [second]) => first.localeCompare(second))
        .map(([currency, rate], index) => ({
            id: index,
            currency,
            rate: String(rate),
            quoteRate: currency in quote_rates ? String(quote_rates[currency]) : "",
            isNew: false,
        }));

// The CFO's exchange rates (CHF per unit of the currency): the purchase rate, and the quote rate for a quote to the customer in that
// currency (bb, 02.12.2026: GBP is quoted at another rate than it is bought). A change applies to every price calculated after saving: the shop
// prices with a purchase price in that currency, the price lists and the supplier articles. Quotes already calculated keep
// their prices until they are calculated again.
export const ExchangeRatesPanel: FunctionComponent = () => {
    const { t } = useTranslation();
    const [rows, setRows] = useState<RateRow[]>([]);
    const [nextId, setNextId] = useState(1000);
    const [isLoading, setIsLoading] = useState(true);
    const [isSaving, setIsSaving] = useState(false);
    const [message, setMessage] = useState<{ isError: boolean; text: string } | null>(null);

    useEffect(() => {
        exchangeRatesService
            .getRates()
            .then((result) => setRows(toRows(result)))
            .catch((error: unknown) => setMessage({ isError: true, text: t("admin.rates.error", { detail: getErrorDetail(error) }) }))
            .finally(() => setIsLoading(false));
    }, [t]);

    const update = (id: number, change: Partial<RateRow>) => {
        setRows((current) => current.map((row) => (row.id === id ? { ...row, ...change } : row)));
        setMessage(null);
    };

    const addRow = () => {
        setRows((current) => [...current, { id: nextId, currency: "", rate: "", quoteRate: "", isNew: true }]);
        setNextId(nextId + 1);
        setMessage(null);
    };

    const removeRow = (id: number) => {
        setRows((current) => current.filter((row) => row.id !== id));
        setMessage(null);
    };

    // The problem with the rows, or null when they can be saved.
    const problem = (): string | null => {
        const seen = new Set<string>();
        for (const row of rows) {
            const currency = row.currency.trim().toUpperCase();
            if (!CURRENCY_PATTERN.test(currency) || currency === BASE_CURRENCY) {
                return t("admin.rates.invalidCurrency", { currency: row.currency });
            }
            if (seen.has(currency)) {
                return t("admin.rates.duplicate", { currency });
            }
            seen.add(currency);
            const rate = parseRate(row.rate);
            if (!Number.isFinite(rate) || rate <= 0) {
                return t("admin.rates.invalidRate", { currency });
            }
            const quoteRate = parseRate(row.quoteRate);
            if (row.quoteRate.trim() !== "" && (!Number.isFinite(quoteRate) || quoteRate <= 0)) {
                return t("admin.rates.invalidQuoteRate", { currency });
            }
        }
        return null;
    };

    const save = async () => {
        const found = problem();
        if (found !== null) {
            setMessage({ isError: true, text: found });
            return;
        }
        setIsSaving(true);
        try {
            const rates = Object.fromEntries(rows.map((row) => [row.currency.trim().toUpperCase(), parseRate(row.rate)]));
            const quoteRates = Object.fromEntries(rows.filter((row) => row.quoteRate.trim() !== "").map((row) => [row.currency.trim().toUpperCase(), parseRate(row.quoteRate)]));
            const result = await exchangeRatesService.setRates({ rates, quote_rates: quoteRates });
            setRows(toRows(result));
            setMessage({ isError: false, text: t("admin.rates.saved") });
        } catch (error) {
            setMessage({ isError: true, text: t("admin.rates.error", { detail: getErrorDetail(error) }) });
        } finally {
            setIsSaving(false);
        }
    };

    return (
        <section aria-labelledby="rates-title" className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
                <h2 id="rates-title" className="text-xl font-bold">
                    {t("admin.rates.title")}
                </h2>
                <p className="text-sm text-muted-foreground">{t("admin.rates.text")}</p>
            </div>
            <div className="flex flex-col gap-3 rounded-lg border border-border bg-card p-5">
                {isLoading ? (
                    <span className="flex items-center gap-2 text-sm text-muted-foreground">
                        <LoaderCircleIcon aria-hidden="true" className="size-4 animate-spin" />
                        {t("admin.rates.loading")}
                    </span>
                ) : (
                    <table className="w-full max-w-3xl text-sm">
                        <thead>
                            <tr className="text-left text-xs text-muted-foreground">
                                <th className="py-1 pr-3 font-normal">{t("admin.rates.currency")}</th>
                                <th className="py-1 pr-3 font-normal">{t("admin.rates.rate")}</th>
                                <th className="py-1 pr-3 font-normal">{t("admin.rates.quoteRate")}</th>
                                <th className="py-1 font-normal">
                                    <span className="sr-only">{t("admin.rates.remove")}</span>
                                </th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((row) => (
                                <tr key={row.id}>
                                    <td className="py-1 pr-3 align-middle">
                                        {row.isNew ? (
                                            <Input
                                                aria-label={t("admin.rates.currency")}
                                                className="h-9 w-24 uppercase"
                                                maxLength={3}
                                                placeholder="GBP"
                                                value={row.currency}
                                                onChange={(event) => update(row.id, { currency: event.target.value })}
                                            />
                                        ) : (
                                            <span className="font-semibold">{row.currency}</span>
                                        )}
                                    </td>
                                    <td className="py-1 pr-3 align-middle">
                                        <div className="flex items-center gap-2">
                                            <Input
                                                aria-label={t("admin.rates.rateFor", { currency: row.currency })}
                                                className="h-9 w-32 text-right"
                                                inputMode="decimal"
                                                value={row.rate}
                                                onChange={(event) => update(row.id, { rate: event.target.value })}
                                            />
                                            <span className="text-xs whitespace-nowrap text-muted-foreground">{t("admin.rates.unit", { currency: row.currency || "…" })}</span>
                                        </div>
                                    </td>
                                    <td className="py-1 pr-3 align-middle">
                                        <Input
                                            aria-label={t("admin.rates.quoteRateFor", { currency: row.currency })}
                                            className="h-9 w-32 text-right"
                                            inputMode="decimal"
                                            placeholder={t("admin.rates.quoteRateEmpty")}
                                            value={row.quoteRate}
                                            onChange={(event) => update(row.id, { quoteRate: event.target.value })}
                                        />
                                    </td>
                                    <td className="py-1 align-middle">
                                        <Button
                                            variant="ghost"
                                            size="icon"
                                            aria-label={t("admin.rates.removeCurrency", { currency: row.currency })}
                                            onClick={() => removeRow(row.id)}
                                        >
                                            <Trash2Icon />
                                        </Button>
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
                <div className="flex flex-wrap items-center gap-3">
                    <Button variant="outline" disabled={isLoading || isSaving} onClick={addRow}>
                        <PlusIcon />
                        {t("admin.rates.add")}
                    </Button>
                    <Button disabled={isLoading || isSaving} onClick={() => void save()}>
                        {isSaving ? <LoaderCircleIcon aria-hidden="true" className="animate-spin" /> : <SaveIcon />}
                        {t("admin.rates.save")}
                    </Button>
                </div>
                {message !== null && (
                    <div
                        role={message.isError ? "alert" : "status"}
                        className={message.isError ? "rounded-md bg-bb-rot-25 px-3 py-2 text-sm" : "rounded-md bg-bb-gruen-25 px-3 py-2 text-sm"}
                    >
                        {message.text}
                    </div>
                )}
            </div>
        </section>
    );
};
