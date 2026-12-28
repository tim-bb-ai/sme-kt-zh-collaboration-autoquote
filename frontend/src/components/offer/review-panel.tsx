import { useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { Check, Plus, RotateCcw } from "lucide-react";
import { cn } from "cn";
import { PANEL_CLASS_NAME, PanelHeader, formatChf, formatQuantity } from "@/components/offer/fields";
import { PositionSources, ReviewKinds } from "@/services/quote-draft";
import type { DraftPosition, PositionSource, QuoteDraft, ReviewItem } from "@/services/quote-draft";
import type { QuoteCalculation } from "@/services/extraction";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The "Zu prüfen" list: what the model could not settle (missing products with shop suggestions, questions for the salesperson,
// questions of the customer, a further mail), positions that have no price yet, positions sold at or below cost and article texts
// without a mandatory line.

export const openReviewItems = (items: ReviewItem[]): ReviewItem[] => items.filter((item) => !item.resolved);

const RAPPEN = 100;

// Positions with a DB of 0 or below, to the Rappen (Tim, 08.12.2026: the salesperson confirms that it is meant). Closing lines and
// positions without price are left out, and so is a price 0 at cost 0 (nothing to check).
export const positionsWithoutMargin = (draft: QuoteDraft, calculation: QuoteCalculation | null): { position: DraftPosition; number: number }[] =>
    draft.positions.flatMap((position, index) => {
        const line = calculation?.lines[index];
        const cost = line !== undefined && line.product_reference === position.product_reference ? line.cost_price : null;
        const isChecked =
            cost !== null &&
            !position.closing &&
            !draft.positions_without_price.includes(position.id) &&
            !(position.unit_price === 0 && cost === 0) &&
            Math.round((position.unit_price - cost) * RAPPEN) <= 0;
        return isChecked ? [{ position, number: index + 1 }] : [];
    });

const titleOf = (position: DraftPosition): string => position.description.split("\n").find((line) => line.trim() !== "") ?? position.product_reference ?? "";

// The lines every article text needs (Tim, 08.12.2026); the finishing line may also stand in the details. Other spellings of a label as
// the texts of older quotes have them.
// The packaging is left out where the article data has none (shop, price list, URL, supplier offer; Tim, 10.12.2026, R02): only a
// position written by hand must name it.
type MandatoryLabel = "Farben" | "Material" | "Details" | "Verpackung" | "Veredelung";
const MANDATORY_LINES: { label: MandatoryLabel; spellings: string[] }[] = [
    { label: "Farben", spellings: ["farben", "farbe"] },
    { label: "Material", spellings: ["material", "materialien"] },
    { label: "Details", spellings: ["details"] },
    { label: "Verpackung", spellings: ["verpackung"] },
    { label: "Veredelung", spellings: ["veredelung"] },
];
const ARTICLE_SOURCES: PositionSource[] = [PositionSources.SHOP, PositionSources.URL, PositionSources.SUPPLIER_OFFER];
const LABEL_LINE = /^(\p{L}[^:]{0,40}):\s*(.*)$/u;

const labelOf = (line: string): { label: string; value: string } | null => {
    const match = LABEL_LINE.exec(line.trim());
    return match === null ? null : { label: match[1].trim().toLowerCase(), value: match[2].trim() };
};

// An article text: a position from the shop, a URL or a supplier offer, or a text of «Label: value» lines below its title. Lines of
// costs (one line) and texts with lists (gift set, Konfektion) are no article texts.
const hasArticleText = (position: DraftPosition): boolean => {
    if (ARTICLE_SOURCES.includes(position.source) || position.supplier_article !== null) {
        return true;
    }
    const body = position.description
        .split("\n")
        .slice(1)
        .filter((line) => line.trim() !== "");
    return body.length > 0 && body.every((line) => (labelOf(line)?.value ?? "") !== "");
};

// Article positions whose text lacks one of the mandatory lines, with the labels missing. A following position of the same article
// prints «wie oben» and is reported with the first one only.
// The calculation's points to check per position (from the local extensions), with whether they are done.
export const positionHints = (
    draft: QuoteDraft,
    calculation: Parameters<typeof positionsWithoutMargin>[1],
): { position: DraftPosition; number: number; hint: string; isDone: boolean }[] =>
    draft.positions.flatMap((position, index) => {
        const line = calculation?.lines[index];
        if (line === undefined || line.product_reference !== position.product_reference) {
            return [];
        }
        return line.checks.map((hint) => ({ position, number: index + 1, hint, isDone: position.checked_hints.includes(hint) }));
    });

// Positions that stand with 0 in the quote until a price is set.
export const positionsWithoutPrice = (draft: QuoteDraft): DraftPosition[] => draft.positions.filter((position) => draft.positions_without_price.includes(position.id));

// Infos under «Zu prüfen» not yet marked done (the count on the tab).
export const openReviewCount = (draft: QuoteDraft, calculation: Parameters<typeof positionsWithoutMargin>[1]): number =>
    openReviewItems(draft.review_items).length +
    positionsWithoutPrice(draft).filter((position) => !position.price_checked).length +
    positionsWithoutMargin(draft, calculation).filter(({ position }) => !position.margin_confirmed).length +
    positionsWithMissingLines(draft).filter(({ position }) => !position.text_checked).length +
    positionHints(draft, calculation).filter(({ isDone }) => !isDone).length;

export const positionsWithMissingLines = (draft: QuoteDraft): { position: DraftPosition; number: number; missing: MandatoryLabel[] }[] => {
    const seen = new Set<string>();
    return draft.positions.flatMap((position, index) => {
        if (position.closing || position.ancillary_for !== "" || !hasArticleText(position)) {
            return [];
        }
        const article = `${position.product_reference ?? ""}\n${titleOf(position)}`.toLowerCase();
        if (position.product_reference !== null && seen.has(article)) {
            return [];
        }
        seen.add(article);
        const given = new Set(
            [...position.description.split("\n").slice(1), ...position.details.split("\n")].flatMap((line) => {
                const attribute = labelOf(line);
                return attribute !== null && attribute.value !== "" ? [attribute.label] : [];
            }),
        );
        const missing = MANDATORY_LINES.filter(
            ({ label, spellings }) => !spellings.some((spelling) => given.has(spelling)) && !(label === "Verpackung" && position.source !== PositionSources.MANUAL),
        ).map(({ label }) => label);
        return missing.length > 0 ? [{ position, number: index + 1, missing }] : [];
    });
};

export const ReviewPanel: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const [showDone, setShowDone] = useState(false);
    const { draft, calculation, isSaving } = workspace;
    if (draft === null) {
        return null;
    }
    const open = openReviewItems(draft.review_items);
    const done = draft.review_items.filter((item) => item.resolved);
    const unpriced = positionsWithoutPrice(draft);
    const withoutPrice = unpriced.filter((position) => !position.price_checked);
    const priceDone = unpriced.filter((position) => position.price_checked);
    const withoutMargin = positionsWithoutMargin(draft, calculation);
    const marginOpen = withoutMargin.filter(({ position }) => !position.margin_confirmed);
    const marginDone = withoutMargin.filter(({ position }) => position.margin_confirmed);
    const incomplete = positionsWithMissingLines(draft);
    const missingLines = incomplete.filter(({ position }) => !position.text_checked);
    const textDone = incomplete.filter(({ position }) => position.text_checked);
    const hints = positionHints(draft, calculation);
    const hintsOpen = hints.filter(({ isDone }) => !isDone);
    const hintsDone = hints.filter(({ isDone }) => isDone);
    const setHintDone = (position: DraftPosition, hint: string, isDone: boolean) =>
        void workspace.updatePosition(position.id, {
            checked_hints: isDone ? [...position.checked_hints.filter((text) => text !== hint), hint] : position.checked_hints.filter((text) => text !== hint),
        });
    const openCount = open.length + withoutPrice.length + marginOpen.length + missingLines.length + hintsOpen.length;
    const doneCount = done.length + marginDone.length + priceDone.length + textDone.length + hintsDone.length;
    const doneButton = (onClick: () => void) => (
        <button type="button" disabled={isSaving} onClick={onClick} className={DONE_BUTTON_CLASS_NAME}>
            <Check aria-hidden="true" />
            {t("offer.review.markDone")}
        </button>
    );
    const doneEntry = (key: string, text: string, onReopen: () => void) => (
        <div key={key} className="flex items-start justify-between gap-2 text-xs text-muted-foreground">
            <span className="line-through">{text}</span>
            <button type="button" title={t("offer.review.reopen")} onClick={onReopen} className="cursor-pointer hover:text-ink">
                <RotateCcw className="size-3.5" />
            </button>
        </div>
    );

    if (openCount === 0 && doneCount === 0) {
        return null;
    }

    return (
        <section className={cn(PANEL_CLASS_NAME, openCount > 0 ? "bg-bb-lachs-25" : "bg-bb-gruen-25")}>
            <PanelHeader title={t("offer.review.label")} className="border-black/10">
                {openCount > 0 && (
                    <span className="grid h-5 min-w-5 place-items-center rounded-full bg-bb-lachs px-1.5 text-[0.7rem] leading-none font-bold tabular-nums">{openCount}</span>
                )}
            </PanelHeader>
            {/* One point after the other, each set off by a line. */}
            <div className="flex flex-col gap-3 px-5 py-4 *:not-first:border-t *:not-first:border-black/10 *:not-first:pt-3">
                {openCount === 0 && <p className="text-sm leading-5">{t("offer.review.allDone")}</p>}
                {withoutPrice.map((position) => (
                    <div key={position.id} className="flex flex-col gap-1.5 text-sm leading-5">
                        <p>
                            <strong>{t("offer.review.withoutPriceTitle")}</strong>{" "}
                            {t("offer.review.withoutPrice", { description: position.description || position.product_reference })}
                        </p>
                        {doneButton(() => void workspace.updatePosition(position.id, { price_checked: true }))}
                    </div>
                ))}
                {marginOpen.map(({ position, number }) => (
                    <div key={position.id} className="flex flex-col gap-1.5 text-sm leading-5">
                        <p>
                            <strong className="text-bb-rot">{t("offer.review.marginTitle")}</strong> {t("offer.review.margin", { number, title: titleOf(position) })}
                        </p>
                        <button
                            type="button"
                            disabled={isSaving}
                            onClick={() => void workspace.updatePosition(position.id, { margin_confirmed: true })}
                            className={DONE_BUTTON_CLASS_NAME}
                        >
                            <Check aria-hidden="true" />
                            {t("offer.review.marginOk")}
                        </button>
                    </div>
                ))}
                {missingLines.map(({ position, number, missing }) => (
                    <div key={position.id} className="flex flex-col gap-1.5 text-sm leading-5">
                        <p>
                            <strong>{t("offer.review.missingLinesTitle")}</strong>{" "}
                            {t("offer.review.missingLines", { number, title: titleOf(position), lines: missing.map((label) => `«${label}:»`).join(", "), count: missing.length })}
                        </p>
                        <ul className="list-disc pl-5 text-xs text-muted-foreground">
                            {missing.map((label) => (
                                <li key={label}>
                                    {label}: {t(`offer.review.missingHint.${label}`)}
                                </li>
                            ))}
                        </ul>
                        {doneButton(() => void workspace.updatePosition(position.id, { text_checked: true }))}
                    </div>
                ))}
                {hintsOpen.map(({ position, number, hint }) => (
                    <div key={`${position.id}-${hint}`} className="flex flex-col gap-1.5 text-sm leading-5">
                        <p>
                            <strong>{t("offer.review.hintTitle", { number, title: titleOf(position) })}</strong> {hint}
                        </p>
                        {doneButton(() => setHintDone(position, hint, true))}
                    </div>
                ))}
                {open.map((item) => (
                    <ReviewEntry key={item.id} item={item} workspace={workspace} disabled={isSaving} />
                ))}
                {doneCount > 0 && (
                    <div className="flex flex-col gap-1.5">
                        <button type="button" onClick={() => setShowDone(!showDone)} className="cursor-pointer self-start text-xs text-muted-foreground hover:text-ink">
                            {showDone ? t("offer.review.hideDone") : t("offer.review.showDone", { count: doneCount })}
                        </button>
                        {showDone &&
                            textDone.map(({ position, number, missing }) =>
                                doneEntry(
                                    `text-${position.id}`,
                                    t("offer.review.missingLinesDone", { number, title: titleOf(position), lines: missing.map((label) => `«${label}:»`).join(", ") }),
                                    () => void workspace.updatePosition(position.id, { text_checked: false }),
                                ),
                            )}
                        {showDone &&
                            hintsDone.map(({ position, number, hint }) =>
                                doneEntry(`hint-${position.id}-${hint}`, `${t("offer.review.hintTitle", { number, title: titleOf(position) })} ${hint}`, () =>
                                    setHintDone(position, hint, false),
                                ),
                            )}
                        {showDone &&
                            priceDone.map((position) =>
                                doneEntry(
                                    `price-${position.id}`,
                                    t("offer.review.withoutPriceDone", { description: titleOf(position) || position.product_reference }),
                                    () => void workspace.updatePosition(position.id, { price_checked: false }),
                                ),
                            )}
                        {showDone &&
                            marginDone.map(({ position, number }) => (
                                <div key={position.id} className="flex items-start justify-between gap-2 text-xs text-muted-foreground">
                                    <span className="line-through">{t("offer.review.marginConfirmed", { number, title: titleOf(position) })}</span>
                                    <button
                                        type="button"
                                        title={t("offer.review.reopen")}
                                        onClick={() => void workspace.updatePosition(position.id, { margin_confirmed: false })}
                                        className="cursor-pointer hover:text-ink"
                                    >
                                        <RotateCcw className="size-3.5" />
                                    </button>
                                </div>
                            ))}
                        {showDone &&
                            done.map((item) => (
                                <div key={item.id} className="flex items-start justify-between gap-2 text-xs text-muted-foreground">
                                    <span className="line-through">{item.text}</span>
                                    <button
                                        type="button"
                                        title={t("offer.review.reopen")}
                                        onClick={() => void workspace.setReviewItemResolved(item.id, false)}
                                        className="cursor-pointer hover:text-ink"
                                    >
                                        <RotateCcw className="size-3.5" />
                                    </button>
                                </div>
                            ))}
                    </div>
                )}
            </div>
        </section>
    );
};

const DONE_BUTTON_CLASS_NAME =
    "inline-flex cursor-pointer items-center gap-1 self-start text-xs leading-4 font-medium text-bb-grau-dunkel underline-offset-2 hover:text-ink hover:underline disabled:cursor-wait [&_svg]:size-3.5";

const ReviewEntry: FunctionComponent<{ item: ReviewItem; workspace: QuoteWorkspace; disabled: boolean }> = ({ item, workspace, disabled }) => {
    const { t } = useTranslation();
    return (
        <div className="flex flex-col gap-1.5 text-sm leading-5">
            <p>
                {item.kind === ReviewKinds.MISSING_PRODUCT ? (
                    <strong>{item.text}</strong>
                ) : (
                    <>
                        <strong>{t(`offer.review.kinds.${item.kind}`)}</strong> {item.text}
                    </>
                )}
                {item.kind === ReviewKinds.MISSING_PRODUCT && item.quantity > 0 && ` · ${formatQuantity(item.quantity)} Stk`}
            </p>
            {item.suggestions.length > 0 && (
                <div className="flex flex-col gap-1">
                    <span className="text-xs text-muted-foreground">{t("offer.review.suggestions")}</span>
                    {item.suggestions.map((suggestion) => (
                        <button
                            key={suggestion.product_reference}
                            type="button"
                            disabled={disabled}
                            title={suggestion.reason}
                            onClick={() =>
                                void workspace.addPosition({
                                    source: PositionSources.SHOP,
                                    product_reference: suggestion.product_reference,
                                    quantity: item.quantity > 0 ? item.quantity : (suggestion.min_quantity ?? 1),
                                    review_item_id: item.id,
                                })
                            }
                            className="group flex cursor-pointer items-start gap-2 rounded-md bg-white px-2.5 py-2 text-left hover:ring-1 hover:ring-ink disabled:cursor-wait"
                        >
                            <Plus className="mt-0.5 size-3.5 shrink-0" />
                            <span className="min-w-0 flex-1">
                                <span className="block text-xs font-medium">{suggestion.name}</span>
                                <span className="block text-[0.7rem] text-muted-foreground">
                                    {suggestion.product_reference}
                                    {suggestion.price !== null && ` · ${t("offer.review.shopPrice", { price: formatChf(suggestion.price) })}`}
                                    {suggestion.min_quantity !== null && ` · ${t("offer.review.minQuantity", { quantity: formatQuantity(suggestion.min_quantity) })}`}
                                </span>
                            </span>
                        </button>
                    ))}
                </div>
            )}
            <button type="button" disabled={disabled} onClick={() => void workspace.setReviewItemResolved(item.id, true)} className={DONE_BUTTON_CLASS_NAME}>
                <Check aria-hidden="true" />
                {t("offer.review.markDone")}
            </button>
        </div>
    );
};
