import { useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { Plus, RotateCcw } from "lucide-react";
import { cn } from "cn";
import { PanelLabel, formatChf, formatQuantity } from "@/components/offer/fields";
import { PositionSources, ReviewKinds } from "@/services/quote-draft";
import type { ReviewItem } from "@/services/quote-draft";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The "Zu prüfen" list: what the model could not settle (missing products with shop suggestions, questions for the salesperson,
// questions of the customer, a further mail) and positions that have no price yet.

export const openReviewItems = (items: ReviewItem[]): ReviewItem[] => items.filter((item) => !item.resolved);

export const ReviewPanel: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const [showDone, setShowDone] = useState(false);
    const { draft, isSaving } = workspace;
    if (draft === null) {
        return null;
    }
    const open = openReviewItems(draft.review_items);
    const done = draft.review_items.filter((item) => item.resolved);
    const withoutPrice = draft.positions.filter((position) => draft.positions_without_price.includes(position.id));

    if (open.length === 0 && withoutPrice.length === 0 && done.length === 0) {
        return null;
    }

    return (
        <section className={cn("flex flex-col gap-3 rounded-lg p-4", open.length + withoutPrice.length > 0 ? "bg-bb-lachs-25" : "bg-bb-gruen-25")}>
            <PanelLabel className="text-ink">{t("offer.review.label")}</PanelLabel>
            {open.length + withoutPrice.length === 0 && <p className="text-sm">{t("offer.review.allDone")}</p>}
            {withoutPrice.map((position) => (
                <p key={position.id} className="text-sm">
                    <strong>{t("offer.review.withoutPriceTitle")}</strong> {t("offer.review.withoutPrice", { description: position.description || position.product_reference })}
                </p>
            ))}
            {open.map((item) => (
                <ReviewEntry key={item.id} item={item} workspace={workspace} disabled={isSaving} />
            ))}
            {done.length > 0 && (
                <div className="flex flex-col gap-1.5 border-t border-black/10 pt-2">
                    <button type="button" onClick={() => setShowDone(!showDone)} className="cursor-pointer self-start text-xs text-muted-foreground hover:text-ink">
                        {showDone ? t("offer.review.hideDone") : t("offer.review.showDone", { count: done.length })}
                    </button>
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
        </section>
    );
};

const ReviewEntry: FunctionComponent<{ item: ReviewItem; workspace: QuoteWorkspace; disabled: boolean }> = ({ item, workspace, disabled }) => {
    const { t } = useTranslation();
    return (
        <div className="flex flex-col gap-1.5 text-sm">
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
                            className="group flex cursor-pointer items-start gap-2 rounded-md bg-white px-2 py-1.5 text-left hover:ring-1 hover:ring-ink disabled:cursor-wait"
                        >
                            <Plus className="mt-0.5 size-3.5 shrink-0" />
                            <span className="min-w-0 flex-1">
                                <span className="block truncate text-xs font-medium">{suggestion.name}</span>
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
            <button
                type="button"
                disabled={disabled}
                onClick={() => void workspace.setReviewItemResolved(item.id, true)}
                className="cursor-pointer self-start text-xs underline underline-offset-2 hover:text-ink disabled:cursor-wait"
            >
                {t("offer.review.markDone")}
            </button>
        </div>
    );
};
