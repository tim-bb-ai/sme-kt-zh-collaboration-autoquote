import { useState } from "react";
import type { FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { ArrowDown, ArrowUp, SlidersHorizontal, Trash2 } from "lucide-react";
import { cn } from "cn";
import {
    ActionButton,
    FieldLabel,
    formatChf,
    marginClassName,
    MarginField,
    marginPercent,
    NumberField,
    priceForMargin,
    QUOTE_GRID_CLASS_NAME,
    SEGMENTS_CLASS_NAME,
    SelectField,
    ShopWarning,
    TextField,
} from "@/components/offer/fields";
import { FinishingFields, finishingCodesOf, finishingValues, useArticleOptions } from "@/components/offer/finishing-fields";
import { ExtensionPanels } from "@/components/offer/extension-panels";
import { PositionConfigurator } from "@/components/offer/position-configurator";
import { SourceDialog, SourceTabs, tabOfSource } from "@/components/offer/source-dialog";
import type { SourceTab } from "@/components/offer/source-dialog";
import { PositionSources } from "@/services/quote-draft";
import type { DraftPosition } from "@/services/quote-draft";
import type { LineCalculation } from "@/services/extraction";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";
import { useShownMargins } from "@/hooks/useDemoMode";

const MAX_COMPONENTS_SHOWN = 5;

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
    const options = useArticleOptions(position.source === PositionSources.SHOP ? position.product_reference : null);
    // The source tab the article dialog is open at; null while it is closed.
    const [sourceDialog, setSourceDialog] = useState<SourceTab | null>(null);
    const [isConfiguring, setIsConfiguring] = useState(false);
    const update = workspace.updatePosition.bind(null, position.id);

    const shown = useShownMargins();
    const cost = calculation?.cost_price ?? null;
    const formulaMargin = shown.percent(marginPercent(position.formula_price, cost), `${position.id}|formula`);
    const manualMargin = shown.percent(marginPercent(position.manual_price, cost), `${position.id}|manual`);
    const isManual = position.manual_price !== null;
    const difference = isManual && position.formula_price !== null ? position.manual_price! - position.formula_price : null;
    const earnings = shown.amount(cost !== null ? (position.unit_price - cost) * position.quantity : null, position.total, `${position.id}|${isManual ? "manual" : "formula"}`);
    const hasNoPrice = position.formula_price === null && position.manual_price === null;
    const title = position.description.split("\n").find((line) => line.trim() !== "") ?? "";

    const colourOptions = options?.colours ?? [];
    const sizeOptions = options?.sizes ?? [];
    const finishingCodes = finishingCodesOf(position.finishing, position.finishing_sides);
    // Other colours of this shop article in the quote: ordered together, the price tier of the total counts (Tim, 21.12.2026).
    const otherColours = (workspace.draft?.positions ?? []).filter(
        (other) =>
            other.id !== position.id &&
            position.source === PositionSources.SHOP &&
            other.source === PositionSources.SHOP &&
            other.product_reference === position.product_reference &&
            other.color !== position.color,
    );
    const tierQuantity = position.tier_quantity ?? 0;
    const saveFinishings = (codes: string[]) => update(finishingValues(codes));

    return (
        // Positions 2, 4, 6 … light blue, the others white, so the positions stand apart (Tim, 01.12.2026); the first is white below the
        // instruction field in Blau 50 % (Tim, 09.12.2026).
        // A position without a price is red until sales sets one (Tim, 02.12.2026).
        <article className={cn("rounded-xl border shadow-panel", hasNoPrice ? "border-bb-rot bg-bb-rot-25" : cn("border-border", number % 2 === 0 ? "bg-bb-blau-25" : "bg-white"))}>
            {/* The source stands in the middle of the card without a label (Tim, 29.12.2026), on narrow cards in a row of its own. */}
            <div className="@container border-b border-border">
                <div className="grid min-h-12 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 px-5 py-2 @2xl:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
                    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                        <span className="flex h-6 min-w-6 items-center justify-center rounded-full bg-ink px-1.5 text-xs font-bold text-white tabular-nums">{number}</span>
                        {position.product_reference !== null && <span className="min-w-0 text-sm font-semibold break-words tabular-nums">{position.product_reference}</span>}
                        {position.source === PositionSources.MANUAL && (
                            <span className="rounded bg-bb-gelb-50 px-2 py-0.5 text-xs leading-4">{t(`offer.positions.sources.${position.source}`)}</span>
                        )}
                    </div>
                    <div className="order-last col-span-full justify-self-center @2xl:order-none @2xl:col-span-1">
                        <SourceTabs active={tabOfSource(position.source)} onSelect={setSourceDialog} compact />
                    </div>
                    <div className="-mr-2 flex items-center gap-0.5 justify-self-end">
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
            </div>

            {/* The article title above the calculation; the whole description is edited in the P-Konfig (Tim, 01.12.2026). */}
            <div className="flex flex-col gap-1 px-5 py-4">
                <h3 className="text-lg leading-6 font-semibold">{title || "–"}</h3>
                {position.note !== "" && <p className="text-xs leading-4 text-muted-foreground">{position.note}</p>}
                {/* Stock and delivery date as the shop shows them today (Tim, 29.12.2026). */}
                {calculation !== undefined && calculation.shop_info !== "" && <p className="text-xs leading-4 text-muted-foreground">{calculation.shop_info}</p>}
                {position.warning !== "" && (
                    <div className="pt-1.5">
                        <ShopWarning text={position.warning} />
                    </div>
                )}
            </div>
            <div className={cn(QUOTE_GRID_CLASS_NAME, "border-y border-border px-5 py-4", hasNoPrice || number % 2 === 0 ? "bg-white/60" : "bg-surface/70")}>
                <NumberField
                    label={t("offer.positions.quantity")}
                    value={position.quantity}
                    min={0.0001}
                    onCommit={(quantity) => quantity !== null && void update({ quantity })}
                    inputClassName="text-base leading-5 font-semibold"
                />
                <NumberField
                    label={t("offer.positions.manualPrice")}
                    value={position.manual_price}
                    allowEmpty
                    decimals={2}
                    placeholder={position.formula_price !== null ? formatChf(position.formula_price) : ""}
                    onCommit={(price) => void update(price === null ? { clear_manual_price: true } : { manual_price: price })}
                    inputClassName={cn("text-base leading-5 font-semibold", isManual && "border-ink")}
                />
                {/* DB-Marge (Tim, 01.12.2026): the formula's margin, and next to it a margin to type in that sets the price. */}
                <div className="flex min-w-0 flex-col gap-1.5">
                    <FieldLabel>{t("offer.positions.marginLabel")}</FieldLabel>
                    <div className={cn(SEGMENTS_CLASS_NAME, "flex")}>
                        <button
                            type="button"
                            disabled={!isManual}
                            onClick={() => void update({ clear_manual_price: true })}
                            title={isManual ? t("offer.positions.useFormula") : t("offer.positions.formula")}
                            className={cn("flex shrink-0 items-center rounded-[5px] px-1.5", !isManual && "bg-ink", isManual && "cursor-pointer opacity-60 hover:opacity-100")}
                        >
                            {formulaMargin !== null ? <MarginTag percent={formulaMargin} /> : <span className={cn("px-1", !isManual && "text-white")}>–</span>}
                        </button>
                        <div className={cn("flex min-w-0 flex-1 items-center gap-1 rounded-[5px] py-0.5 pr-0.5 pl-1.5", isManual ? "bg-ink text-white" : "text-muted-foreground")}>
                            <span>{t("offer.positions.manual")}</span>
                            <MarginField
                                percent={isManual ? manualMargin : null}
                                isLoss={isManual && cost !== null && position.manual_price! < cost}
                                onCommit={(percent) => {
                                    const price = cost !== null ? priceForMargin(cost, percent) : null;
                                    if (price !== null) {
                                        void update({ manual_price: price });
                                    }
                                }}
                                placeholder={cost !== null ? "" : "–"}
                                isDisabled={cost === null || shown.isDemo}
                                className="h-full flex-1"
                                boxClassName="h-full min-h-0 rounded-[4px] border-transparent"
                                inputClassName="pl-0.5"
                            />
                        </div>
                    </div>
                </div>
                <div className="flex min-w-0 flex-col items-end gap-1.5 text-right">
                    <FieldLabel>
                        {t("offer.positions.total")}
                        {earnings !== null && ` · ${t("offer.positions.earnings", { amount: formatChf(earnings) })}`}
                    </FieldLabel>
                    <span className="text-2xl leading-9 font-bold tabular-nums">{formatChf(position.total)}</span>
                </div>
                {otherColours.length > 0 && (
                    <label className="col-span-full flex cursor-pointer items-center gap-2 text-xs leading-4" title={t("offer.positions.coloursTogetherHint")}>
                        <input
                            type="checkbox"
                            checked={position.colours_together === true}
                            disabled={workspace.isSaving}
                            onChange={(event) => void update({ colours_together: event.target.checked })}
                            className="size-4 accent-ink"
                        />
                        {tierQuantity > 0 ? t("offer.positions.coloursTogetherFor", { quantity: tierQuantity }) : t("offer.positions.coloursTogether")}
                    </label>
                )}
                {(hasNoPrice || (difference !== null && difference !== 0)) && (
                    <p className="col-span-full flex items-center gap-2 text-xs leading-4">
                        {hasNoPrice ? (
                            <span className="font-medium text-bb-rot">{t("offer.positions.noPrice")}</span>
                        ) : (
                            <>
                                <span className={cn("size-2 shrink-0 rounded-full", difference! < 0 ? "bg-bb-rot" : "bg-bb-gruen")} />
                                {t(`offer.positions.${difference! < 0 ? "below" : "above"}${position.source === PositionSources.SHOP ? "Shop" : "Formula"}`, {
                                    amount: formatChf(Math.abs(difference!)),
                                })}
                            </>
                        )}
                    </p>
                )}
            </div>
            <div className={cn(QUOTE_GRID_CLASS_NAME, "px-5 py-4")}>
                {calculation?.has_data === true ? (
                    // The parts of the price as a list: label on the left edge, amount on the right one (Tim, 28.12.2026).
                    <dl className="flex flex-col text-sm leading-5 sm:col-span-2 xl:col-span-3">
                        {calculation.components.slice(0, MAX_COMPONENTS_SHOWN).map((component) => (
                            <PriceRow key={`${component.position}-${component.reference}`} label={component.label} amount={component.sales_price_per_unit} />
                        ))}
                        {cost !== null && <PriceRow label={t("offer.positions.costPrice")} amount={cost} isStrong />}
                    </dl>
                ) : (
                    <span className="text-xs leading-4 text-muted-foreground sm:col-span-2 xl:col-span-3">{t("offer.positions.noCalculation")}</span>
                )}
                <div className="flex flex-wrap gap-2 *:flex-1 sm:col-span-2 xl:col-span-1 xl:flex-col xl:*:flex-none">
                    <ActionButton onClick={() => setIsConfiguring(true)} title={t("offer.positions.configuratorHint")}>
                        <SlidersHorizontal />
                        {t("offer.positions.configurator")}
                    </ActionButton>
                    <ExtensionPanels positionId={position.id} workspace={workspace} />
                </div>
            </div>

            <div className="flex flex-col gap-3 border-t border-border px-5 pt-4 pb-5">
                <div className={QUOTE_GRID_CLASS_NAME}>
                    {colourOptions.length > 0 ? (
                        <SelectField
                            label={t("offer.positions.colour")}
                            value={position.color}
                            options={[{ value: "", label: t("offer.positions.colourStandard") }, ...colourOptions.map((colour) => ({ value: colour, label: colour }))]}
                            onChange={(color) => void update({ color })}
                            className="sm:col-span-2 xl:col-span-1"
                        />
                    ) : (
                        <TextField
                            label={t("offer.positions.colour")}
                            value={position.color}
                            onCommit={(color) => void update({ color })}
                            className="sm:col-span-2 xl:col-span-1"
                        />
                    )}
                    {/* One more finishing dropdown per further finishing position (Tim, 01.12.2026), under the first one. */}
                    <FinishingFields
                        codes={finishingCodes}
                        options={options}
                        onChange={(codes) => void saveFinishings(codes)}
                        className="sm:col-span-2"
                        buttonClassName="sm:col-span-2 xl:col-span-1"
                        extraClassName="sm:col-span-2 xl:col-start-2"
                    />
                </div>
                {(sizeOptions.length > 0 || position.size !== "") && (
                    <div className="flex flex-col gap-1.5">
                        <TextField
                            label={t("offer.positions.size")}
                            value={position.size}
                            placeholder={t("offer.positions.sizePlaceholder")}
                            onCommit={(size) => void update({ size })}
                        />
                        {sizeOptions.length > 0 && (
                            <span className="text-xs leading-4 text-muted-foreground">{t("offer.positions.sizesAvailable", { sizes: sizeOptions.join(", ") })}</span>
                        )}
                    </div>
                )}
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

const PriceRow: FunctionComponent<{ label: string; amount: number; isStrong?: boolean }> = ({ label, amount, isStrong = false }) => (
    <div className={cn("flex items-end justify-between gap-6 py-1.5 not-first:border-t first:pt-0 last:pb-0", isStrong ? "border-ink font-semibold" : "border-black/10")}>
        <dt className={cn("min-w-0", !isStrong && "text-muted-foreground")}>{label}</dt>
        <dd className="font-semibold tabular-nums">{formatChf(amount)}</dd>
    </div>
);

const MarginTag: FunctionComponent<{ percent: number | null }> = ({ percent }) =>
    percent === null ? null : (
        <span className={cn("rounded px-1 text-xs leading-5 font-semibold whitespace-nowrap text-ink tabular-nums", marginClassName(percent))}>{percent.toFixed(1)} %</span>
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
