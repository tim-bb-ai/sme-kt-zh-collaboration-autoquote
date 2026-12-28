import { useState } from "react";
import type { FunctionComponent } from "react";
import { PlusIcon, SaveIcon, Trash2Icon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useQuoteConfiguration } from "@/hooks/useQuoteConfiguration";
import { cn } from "@/lib/utils";
import { parsePercentage, toConfigurationInput } from "@/lib/quote-configuration";
import type { MarginStep, QuoteConfiguration } from "@/services/quote-configuration";

const MAX_PERCENTAGE = 100;
const PERCENTAGE_STEP = 0.1;
const VALUE_STEP = 100;

const STEP_CLASS_NAME = "grid grid-cols-[9rem_9rem_2.25rem] items-center gap-x-3";

interface StepText {
    upTo: string;
    percentage: string;
}

interface Props {
    quoteConfiguration: QuoteConfiguration;
}

const toTexts = (steps: MarginStep[]): StepText[] =>
    [...steps].sort((a, b) => a.up_to - b.up_to).map((step) => ({ upTo: String(step.up_to), percentage: String(step.percentage) }));

// The steps the texts describe, sorted by value; null when one is not valid (value above 0, percentage above 0 and below 100).
const toSteps = (texts: StepText[]): MarginStep[] | null => {
    const steps: MarginStep[] = [];
    for (const text of texts) {
        const upTo = parsePercentage(text.upTo);
        const percentage = parsePercentage(text.percentage);
        if (upTo === null || upTo <= 0 || percentage === null || percentage <= 0 || percentage >= MAX_PERCENTAGE) {
            return null;
        }
        steps.push({ up_to: upTo, percentage });
    }
    return steps.sort((a, b) => a.up_to - b.up_to);
};

// Margen-Obergrenze by position value (Tim, 11.12.2026): each step holds up to which position value in CHF its limit applies; above
// the last step its limit still applies. Without steps the single Margen-Obergrenze applies.
export const MarginStepsEditor: FunctionComponent<Props> = (props: Props) => {
    const { quoteConfiguration } = props;
    const { t } = useTranslation();
    const { updateConfiguration } = useQuoteConfiguration();
    const [texts, setTexts] = useState<StepText[]>(toTexts(quoteConfiguration.max_margin_steps));
    const [isInvalid, setIsInvalid] = useState(false);

    const changeText = (index: number, change: Partial<StepText>) => {
        setIsInvalid(false);
        setTexts((current) => current.map((text, position) => (position === index ? { ...text, ...change } : text)));
    };

    const handleSave = () => {
        const steps = toSteps(texts);
        if (steps === null) {
            setIsInvalid(true);
            return;
        }
        setTexts(toTexts(steps));
        void updateConfiguration({ ...toConfigurationInput(quoteConfiguration), max_margin_steps: steps });
    };

    return (
        <div className="flex flex-col gap-3 border-t border-border pt-5">
            <div className="flex flex-col gap-1">
                <Label>{t("admin.quoteConfiguration.pricing.marginSteps.label")}</Label>
                <span className="max-w-3xl text-xs leading-4 text-muted-foreground">{t("admin.quoteConfiguration.pricing.marginSteps.help")}</span>
            </div>
            {texts.length > 0 && (
                <div aria-hidden="true" className={cn(STEP_CLASS_NAME, "-mb-1.5 text-xs leading-4 text-muted-foreground")}>
                    <span>{t("admin.quoteConfiguration.pricing.marginSteps.upTo")}</span>
                    <span>{t("admin.quoteConfiguration.pricing.marginSteps.limit")}</span>
                </div>
            )}
            {texts.map((text, index) => (
                <div key={index} className={STEP_CLASS_NAME}>
                    <Input
                        aria-label={t("admin.quoteConfiguration.pricing.marginSteps.upTo")}
                        className="text-right tabular-nums"
                        type="number"
                        inputMode="decimal"
                        min={0}
                        step={VALUE_STEP}
                        value={text.upTo}
                        onChange={(e) => changeText(index, { upTo: e.target.value })}
                    />
                    <Input
                        aria-label={t("admin.quoteConfiguration.pricing.marginSteps.limit")}
                        className="text-right tabular-nums"
                        type="number"
                        inputMode="decimal"
                        min={0}
                        max={MAX_PERCENTAGE}
                        step={PERCENTAGE_STEP}
                        value={text.percentage}
                        onChange={(e) => changeText(index, { percentage: e.target.value })}
                    />
                    <Button
                        variant="ghost"
                        size="icon"
                        aria-label={t("admin.quoteConfiguration.pricing.marginSteps.remove")}
                        onClick={() => setTexts((current) => current.filter((_, position) => position !== index))}
                    >
                        <Trash2Icon />
                    </Button>
                </div>
            ))}
            <div className="flex flex-wrap gap-2">
                <Button variant="outline" size="sm" onClick={() => setTexts((current) => [...current, { upTo: "", percentage: "" }])}>
                    <PlusIcon />
                    {t("admin.quoteConfiguration.pricing.marginSteps.add")}
                </Button>
                <Button size="sm" onClick={handleSave}>
                    <SaveIcon />
                    {t("admin.quoteConfiguration.pricing.marginSteps.save")}
                </Button>
            </div>
            {isInvalid && <span className="text-xs leading-4 text-destructive">{t("admin.quoteConfiguration.pricing.marginSteps.invalid")}</span>}
        </div>
    );
};
