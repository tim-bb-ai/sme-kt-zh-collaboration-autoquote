import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { NumberField, PanelLabel, TextField, formatChf, formatQuantity } from "@/components/offer/fields";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The closing lines (ancillary costs, postage) as short rows, and the texts of the quote below the positions.
export const ClosingSection: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { draft } = workspace;
    if (draft === null) {
        return null;
    }
    const closing = draft.positions.filter((position) => position.closing);

    return (
        <section className="flex flex-col rounded-lg border border-border bg-white">
            <div className="border-b border-border px-5 py-2.5">
                <PanelLabel>{t("offer.texts.label")}</PanelLabel>
            </div>
            <div className="flex flex-col px-5 py-1">
                {closing.map((position) => (
                    <div key={position.id} className="grid grid-cols-[8rem_minmax(0,1fr)_3rem_6.5rem] items-center gap-3 border-b border-border py-2 text-sm">
                        <span className="text-muted-foreground tabular-nums">{position.product_reference}</span>
                        <span>{position.description}</span>
                        <span className="text-right tabular-nums">{formatQuantity(position.quantity)}</span>
                        <NumberField
                            value={position.manual_price}
                            allowEmpty
                            decimals={2}
                            placeholder={formatChf(position.formula_price ?? 0)}
                            onCommit={(price) => void workspace.updatePosition(position.id, price === null ? { clear_manual_price: true } : { manual_price: price })}
                            inputClassName="py-1"
                        />
                    </div>
                ))}
                <div className="grid gap-3 py-3 sm:grid-cols-[8rem_minmax(0,1fr)]">
                    <span className="pt-1.5 text-sm text-muted-foreground">{t("offer.texts.title")}</span>
                    <TextField value={draft.title} onCommit={(title) => void workspace.updateDraft({ title })} />
                    <span className="pt-1.5 text-sm text-muted-foreground">{t("offer.texts.scope")}</span>
                    <TextField value={draft.scope_of_work} multiline rows={2} onCommit={(scope_of_work) => void workspace.updateDraft({ scope_of_work })} />
                    <span className="pt-1.5 text-sm text-muted-foreground">{t("offer.texts.terms")}</span>
                    <TextField value={draft.terms} multiline rows={2} onCommit={(terms) => void workspace.updateDraft({ terms })} />
                </div>
            </div>
        </section>
    );
};
