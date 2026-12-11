import { useState } from "react";
import type { FunctionComponent } from "react";
import { PlusIcon, SaveIcon, Trash2Icon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useQuoteConfiguration } from "@/hooks/useQuoteConfiguration";
import { parsePercentage, toConfigurationInput } from "@/lib/quote-configuration";
import type { MarginStep, QuoteConfiguration } from "@/services/quote-configuration";

const MAX_PERCENTAGE = 100;
const PERCENTAGE_STEP = 0.1;
const VALUE_STEP = 100;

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
        <div className="flex max-w-xl flex-col gap-2">
            <Label>{t("admin.quoteConfiguration.pricing.marginSteps.label")}</Label>
            {texts.map((text, index) => (
                <div key={index} className="flex flex-wrap items-center gap-2 text-sm">
                    <span>{t("admin.quoteConfiguration.pricing.marginSteps.upTo")}</span>
                    <Input
                        aria-label={t("admin.quoteConfiguration.pricing.marginSteps.upTo")}
                        className="w-32"
                        type="number"
                        inputMode="decimal"
                        min={0}
                        step={VALUE_STEP}
                        value={text.upTo}
                        onChange={(e) => changeText(index, { upTo: e.target.value })}
                    />
                    <span>{t("admin.quoteConfiguration.pricing.marginSteps.limit")}</span>
                    <Input
                        aria-label={t("admin.quoteConfiguration.pricing.marginSteps.limit")}
                        className="w-24"
                        type="number"
                        inputMode="decimal"
                        min={0}
                        max={MAX_PERCENTAGE}
                        step={PERCENTAGE_STEP}
                        value={text.percentage}
                        onChange={(e) => changeText(index, { percentage: e.target.value })}
                    />
                    <span>%</span>
                    <Button
                        variant="ghost"
                        size="icon-sm"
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
            {isInvalid && <span className="text-[0.8rem] text-destructive">{t("admin.quoteConfiguration.pricing.marginSteps.invalid")}</span>}
            <span className="text-[0.8rem] text-muted-foreground">{t("admin.quoteConfiguration.pricing.marginSteps.help")}</span>
        </div>
    );
};
