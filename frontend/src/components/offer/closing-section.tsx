import { SlidersHorizontal } from "lucide-react";
import { useState } from "react";
import { cn } from "cn";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { ActionButton, NumberField, PANEL_CLASS_NAME, PanelHeader, QUOTE_GRID_CLASS_NAME, TextField, formatChf, formatQuantity } from "@/components/offer/fields";
import { PositionConfigurator } from "@/components/offer/position-configurator";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The closing lines (ancillary costs, postage) as short rows, and the texts of the quote below the positions. Each closing line is a
// position with a P-Konfig of its own (Tim, 03.12.2026).
export const ClosingSection: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { draft } = workspace;
    const [configuring, setConfiguring] = useState<string | null>(null);
    if (draft === null) {
        return null;
    }
    const closing = draft.positions.filter((position) => position.closing);
    const firstNumber = draft.positions.length - closing.length + 1;
    const configured = closing.find((position) => position.id === configuring);

    return (
        <section className={PANEL_CLASS_NAME}>
            <PanelHeader title={t("offer.texts.label")} />
            <div className="flex flex-col">
                {/* Number, text and amounts, button: the same columns as the positions above. */}
                {closing.map((position) => (
                    <div key={position.id} className={cn(QUOTE_GRID_CLASS_NAME, "items-center border-b border-border px-5 py-3 text-sm leading-5")}>
                        <span className="text-muted-foreground tabular-nums">{position.product_reference}</span>
                        <span>{position.description}</span>
                        <div className="flex items-center gap-4">
                            <span className="min-w-8 text-right whitespace-nowrap tabular-nums">{formatQuantity(position.quantity)} ×</span>
                            <NumberField
                                value={position.manual_price}
                                allowEmpty
                                decimals={2}
                                placeholder={formatChf(position.formula_price ?? 0)}
                                onCommit={(price) => void workspace.updatePosition(position.id, price === null ? { clear_manual_price: true } : { manual_price: price })}
                                className="flex-1"
                            />
                        </div>
                        <ActionButton onClick={() => setConfiguring(position.id)} title={t("offer.positions.configuratorHint")}>
                            <SlidersHorizontal />
                            {t("offer.positions.configurator")}
                        </ActionButton>
                    </div>
                ))}
                <div className="flex flex-col gap-3 px-5 pt-4 pb-5">
                    <TextField
                        label={t("offer.texts.scope")}
                        value={draft.scope_of_work}
                        multiline
                        rows={2}
                        onCommit={(scope_of_work) => void workspace.updateDraft({ scope_of_work })}
                    />
                    <TextField label={t("offer.texts.terms")} value={draft.terms} multiline rows={2} onCommit={(terms) => void workspace.updateDraft({ terms })} />
                </div>
            </div>
            {configured !== undefined && (
                <PositionConfigurator position={configured} number={firstNumber + closing.indexOf(configured)} workspace={workspace} onClose={() => setConfiguring(null)} />
            )}
        </section>
    );
};
