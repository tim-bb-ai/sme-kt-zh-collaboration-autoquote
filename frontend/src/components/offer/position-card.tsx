import { useEffect, useState } from "react";
import type { FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ArrowDown, ArrowUp, SlidersHorizontal, Trash2 } from "lucide-react";
import { cn } from "cn";
import { ActionButton, NumberField, SelectField, TextField, formatChf, marginClassName } from "@/components/offer/fields";
import { PositionConfigurator } from "@/components/offer/position-configurator";
import { SourceDialog, SourceTabs, tabOfSource } from "@/components/offer/source-dialog";
import type { SourceTab } from "@/components/offer/source-dialog";
import { PositionSources, quoteDraftService } from "@/services/quote-draft";
import type { DraftPosition, ShopArticleOptions } from "@/services/quote-draft";
import type { LineCalculation } from "@/services/extraction";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

const MAX_SIDES = 4;
const MAX_COMPONENTS_SHOWN = 5;

// Colours and finishings of shop articles, loaded once per article while the page is open.
const optionsCache = new Map<string, Promise<ShopArticleOptions | null>>();

const loadOptions = (reference: string): Promise<ShopArticleOptions | null> => {
    let options = optionsCache.get(reference);
    if (options === undefined) {
        options = quoteDraftService.getArticleOptions(reference).catch(() => null);
        optionsCache.set(reference, options);
    }
    return options;
};

const useArticleOptions = (position: DraftPosition): ShopArticleOptions | null => {
    const [options, setOptions] = useState<ShopArticleOptions | null>(null);
    const reference = position.source === PositionSources.SHOP ? position.product_reference : null;
    useEffect(() => {
        setOptions(null);
        if (reference === null) {
            return;
        }
        let isCurrent = true;
        void loadOptions(reference).then((result) => isCurrent && setOptions(result));
        return () => {
            isCurrent = false;
        };
    }, [reference]);
    return options;
};

const marginPercent = (price: number | null, cost: number | null): number | null =>
    price === null || cost === null || price === 0 ? null : Math.round(((price - cost) / price) * 1000) / 10;

interface Props {
    position: DraftPosition;
    number: number;
    calculation: LineCalculation | undefined;
    isFirst: boolean;
    isLast: boolean;
    workspace: QuoteWorkspace;
}

export const PositionCard: FunctionComponent<Props> = ({ position, number, calculation, isFirst, isLast, workspace }) => {
    const { t } = useTranslation();
    const options = useArticleOptions(position);
    // The source tab the article dialog is open at; null while it is closed.
    const [sourceDialog, setSourceDialog] = useState<SourceTab | null>(null);
    const [isConfiguring, setIsConfiguring] = useState(false);
    const update = workspace.updatePosition.bind(null, position.id);

    const cost = calculation?.cost_price ?? null;
    const formulaMargin = marginPercent(position.formula_price, cost);
    const manualMargin = marginPercent(position.manual_price, cost);
    const isManual = position.manual_price !== null;
    const difference = isManual && position.formula_price !== null ? position.manual_price! - position.formula_price : null;
    const earnings = cost !== null ? (position.unit_price - cost) * position.quantity : null;
    const hasNoPrice = position.formula_price === null && position.manual_price === null;

    const colourOptions = options?.colours ?? [];
    const sizeOptions = options?.sizes ?? [];
    const finishingOptions = [
        { value: "", label: t("offer.positions.noFinishing") },
        ...(options?.finishings.map((finishing) => ({
            value: finishing.code,
            label: finishing.places.length > 0 ? `${finishing.label} (${finishing.places.join(", ")})` : finishing.label,
        })) ?? []),
    ];
    if (position.finishing !== "" && !finishingOptions.some((option) => option.value === position.finishing)) {
        finishingOptions.push({ value: position.finishing, label: position.finishing });
    }

    return (
        <article className={cn("rounded-lg border bg-white", hasNoPrice ? "border-bb-rot" : "border-border")}>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-5 py-2.5">
                <span className="flex h-6 min-w-6 items-center justify-center rounded-full bg-ink px-1.5 text-xs font-bold text-white tabular-nums">{number}</span>
                {position.product_reference !== null && <span className="text-sm font-semibold tabular-nums">{position.product_reference}</span>}
                <span className="text-xs text-muted-foreground">{t("offer.positions.sourceLabel")}</span>
                <SourceTabs active={tabOfSource(position.source)} onSelect={setSourceDialog} compact />
                {position.source === PositionSources.MANUAL && (
                    <span className="rounded bg-bb-gelb-50 px-1.5 py-0.5 text-xs">{t(`offer.positions.sources.${position.source}`)}</span>
                )}
                {position.note !== "" && <span className="w-full text-xs text-muted-foreground">{position.note}</span>}
                <div className="ml-auto flex items-center gap-0.5">
                    <IconButton title={t("offer.positions.moveUp")} disabled={isFirst} onClick={() => void workspace.movePosition(position.id, -1)}>
                        <ArrowUp />
                    </IconButton>
                    <IconButton title={t("offer.positions.moveDown")} disabled={isLast} onClick={() => void workspace.movePosition(position.id, 1)}>
                        <ArrowDown />
                    </IconButton>
                    <IconButton title={t("offer.positions.delete")} onClick={() => void workspace.deletePosition(position.id)}>
                        <Trash2 />
                    </IconButton>
                </div>
            </div>

            <div className="flex flex-col gap-5 p-5 sm:flex-row">
                <div className="flex min-w-0 flex-1 flex-col gap-3">
                    <TextField
                        label={t("offer.positions.descriptionLabel")}
                        value={position.description}
                        multiline
                        rows={1}
                        onCommit={(description) => void update({ description })}
                        inputClassName="font-semibold"
                    />
                    <TextField
                        label={t("offer.positions.detailsLabel")}
                        value={position.details}
                        multiline
                        rows={1}
                        placeholder={t("offer.positions.detailsPlaceholder")}
                        onCommit={(details) => void update({ details })}
                    />
                    <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_5.5rem]">
                        {colourOptions.length > 0 ? (
                            <SelectField
                                label={t("offer.positions.colour")}
                                value={position.color}
                                options={[{ value: "", label: t("offer.positions.colourStandard") }, ...colourOptions.map((colour) => ({ value: colour, label: colour }))]}
                                onChange={(color) => void update({ color })}
                            />
                        ) : (
                            <TextField label={t("offer.positions.colour")} value={position.color} onCommit={(color) => void update({ color })} />
                        )}
                        <SelectField
                            label={t("offer.positions.finishing")}
                            value={position.finishing}
                            options={finishingOptions}
                            disabled={options === null && position.finishing === ""}
                            onChange={(finishing) => void update({ finishing, finishing_sides: finishing === "" ? 0 : Math.max(position.finishing_sides, 1) })}
                        />
                        <NumberField
                            label={t("offer.positions.sides")}
                            value={position.finishing_sides}
                            decimals={0}
                            disabled={position.finishing === ""}
                            onCommit={(sides) => sides !== null && sides <= MAX_SIDES && void update({ finishing_sides: Math.round(sides) })}
                        />
                    </div>
                    {(sizeOptions.length > 0 || position.size !== "") && (
                        <div className="flex flex-col gap-1">
                            <TextField
                                label={t("offer.positions.size")}
                                value={position.size}
                                placeholder={t("offer.positions.sizePlaceholder")}
                                onCommit={(size) => void update({ size })}
                            />
                            {sizeOptions.length > 0 && (
                                <span className="text-xs text-muted-foreground">{t("offer.positions.sizesAvailable", { sizes: sizeOptions.join(", ") })}</span>
                            )}
                        </div>
                    )}
                </div>
            </div>

            <div className="mx-5 mb-5 flex flex-wrap items-end gap-x-6 gap-y-4 rounded-lg bg-surface px-4 py-3.5">
                <NumberField
                    label={t("offer.positions.quantity")}
                    value={position.quantity}
                    min={0.0001}
                    onCommit={(quantity) => quantity !== null && void update({ quantity })}
                    className="w-28"
                    inputClassName="text-base font-semibold"
                />
                <NumberField
                    label={t("offer.positions.manualPrice")}
                    value={position.manual_price}
                    allowEmpty
                    decimals={2}
                    placeholder={position.formula_price !== null ? formatChf(position.formula_price) : "–"}
                    onCommit={(price) => void update(price === null ? { clear_manual_price: true } : { manual_price: price })}
                    className="w-32"
                    inputClassName={cn("text-base font-semibold", isManual && "border-ink")}
                />
                <div className="flex min-w-[15rem] flex-col gap-1">
                    <span className="text-xs text-muted-foreground">{t("offer.positions.priceLabel")}</span>
                    <div className="flex rounded-md border border-input bg-white p-0.5 text-sm">
                        <button
                            type="button"
                            disabled={!isManual}
                            onClick={() => void update({ clear_manual_price: true })}
                            title={isManual ? t("offer.positions.useFormula") : undefined}
                            className={cn(
                                "flex flex-1 items-center justify-between gap-2 rounded px-2.5 py-1",
                                !isManual && "bg-ink text-white",
                                isManual && "cursor-pointer text-muted-foreground hover:text-ink",
                            )}
                        >
                            <span className="whitespace-nowrap">
                                {t("offer.positions.formula")} {position.formula_price !== null ? formatChf(position.formula_price) : "–"}
                            </span>
                            <MarginTag percent={formulaMargin} />
                        </button>
                        <div className={cn("flex flex-1 items-center justify-between gap-2 rounded px-2.5 py-1", isManual ? "bg-ink text-white" : "text-muted-foreground")}>
                            <span className="whitespace-nowrap">
                                {t("offer.positions.manual")} {isManual ? formatChf(position.manual_price!) : "–"}
                            </span>
                            {isManual && <MarginTag percent={manualMargin} />}
                        </div>
                    </div>
                </div>
                <div className="ml-auto flex flex-col items-end gap-0.5">
                    <span className="text-xs text-muted-foreground">
                        {t("offer.positions.total")}
                        {earnings !== null && ` · ${t("offer.positions.earnings", { amount: formatChf(earnings) })}`}
                    </span>
                    <span className="text-2xl font-bold tabular-nums">{formatChf(position.total)}</span>
                </div>
                {(hasNoPrice || (difference !== null && difference !== 0)) && (
                    <p className="flex w-full items-center gap-1.5 text-xs">
                        {hasNoPrice ? (
                            <span className="font-medium text-bb-rot">{t("offer.positions.noPrice")}</span>
                        ) : (
                            <>
                                <span className={cn("size-2 rounded-full", difference! < 0 ? "bg-bb-rot" : "bg-bb-gruen")} />
                                {difference! < 0
                                    ? t("offer.positions.belowFormula", { amount: formatChf(-difference!) })
                                    : t("offer.positions.aboveFormula", { amount: formatChf(difference!) })}
                            </>
                        )}
                    </p>
                )}
            </div>

            <div className="flex flex-wrap items-center gap-x-6 gap-y-3 rounded-b-lg border-t border-border px-5 py-3">
                {calculation?.has_data === true ? (
                    <>
                        {calculation.components.slice(0, MAX_COMPONENTS_SHOWN).map((component) => (
                            <div key={`${component.position}-${component.reference}`} className="max-w-[14rem]">
                                <div className="text-[0.65rem] leading-tight tracking-[0.06em] text-muted-foreground uppercase">{component.label}</div>
                                <div className="text-sm font-semibold tabular-nums">{formatChf(component.sales_price_per_unit)}</div>
                            </div>
                        ))}
                        {cost !== null && (
                            <div className="border-l-2 border-ink pl-3">
                                <div className="text-[0.65rem] tracking-[0.06em] text-muted-foreground uppercase">{t("offer.positions.costPrice")}</div>
                                <div className="text-sm font-semibold tabular-nums">{formatChf(cost)}</div>
                            </div>
                        )}
                    </>
                ) : (
                    <span className="text-xs text-muted-foreground">{t("offer.positions.noCalculation")}</span>
                )}
                <ActionButton onClick={() => setIsConfiguring(true)} title={t("offer.positions.configuratorHint")} className="ml-auto">
                    <SlidersHorizontal />
                    {t("offer.positions.configurator")}
                </ActionButton>
            </div>
            {isConfiguring && <PositionConfigurator position={position} number={number} workspace={workspace} onClose={() => setIsConfiguring(false)} />}
            {sourceDialog !== null && workspace.extraction !== null && (
                <SourceDialog
                    title={t("offer.source.changeTitle", { number })}
                    extractionId={workspace.extraction.id}
                    mails={workspace.extraction.mails ?? []}
                    initialTab={sourceDialog}
                    currentSource={position.source}
                    initialQuery={position.description.split("\n")[0]}
                    initialQuantity={position.quantity}
                    onClose={() => setSourceDialog(null)}
                    onPickArticle={(source, result) => {
                        setSourceDialog(null);
                        // A new article brings its own description, colours and finishings.
                        void update({ source, product_reference: result.product_reference, color: "", finishing: "", finishing_sides: 0 });
                    }}
                    onPickSupplierArticle={(source, article) => {
                        setSourceDialog(null);
                        void update({ source, supplier_article: article });
                    }}
                />
            )}
        </article>
    );
};

const MarginTag: FunctionComponent<{ percent: number | null }> = ({ percent }) =>
    percent === null ? null : (
        <span className={cn("rounded px-1 text-xs font-semibold whitespace-nowrap text-ink tabular-nums", marginClassName(percent))}>{percent.toFixed(1)} %</span>
    );

const IconButton: FunctionComponent<{ title: string; disabled?: boolean; onClick: () => void; children: ReactNode }> = ({ title, disabled, onClick, children }) => (
    <button
        type="button"
        title={title}
        aria-label={title}
        disabled={disabled}
        onClick={onClick}
        className="flex size-8 cursor-pointer items-center justify-center rounded-md text-ink hover:bg-surface disabled:cursor-default disabled:opacity-30 [&_svg]:size-4"
    >
        {children}
    </button>
);
