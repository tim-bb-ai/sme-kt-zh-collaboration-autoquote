import { Plus } from "lucide-react";
import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { ActionButton, SelectField } from "@/components/offer/fields";
import { quoteDraftService } from "@/services/quote-draft";
import type { ShopArticleOptions } from "@/services/quote-draft";

// The finishing of a position as the position card and the P-Konfig show it: one dropdown per finishing position and their number.

export const MAX_FINISHINGS = 4;
const FINISHING_SEPARATOR = "+";
// A code starts with its supplier's number; a «+» elsewhere belongs to the code («<number>_a+_…»).
const CODE_BREAK = /\+(?=\s*\d+_)/;

// One code per finishing position: "a+b" are two positions with different techniques, one code with finishing_sides 2 is the same
// technique on two positions (see _technique_codes in the backend).
export const finishingCodesOf = (finishing: string, finishingSides: number): string[] => {
    const codes = finishing
        .split(CODE_BREAK)
        .map((code) => code.trim())
        .filter((code) => code !== "");
    return codes.length === 1 && finishingSides > 1 ? Array<string>(finishingSides).fill(codes[0]) : codes;
};

export const finishingValues = (codes: string[]): { finishing: string; finishing_sides: number } =>
    codes.length === 0
        ? { finishing: "", finishing_sides: 0 }
        : { finishing: codes.every((code) => code === codes[0]) ? codes[0] : codes.join(FINISHING_SEPARATOR), finishing_sides: codes.length };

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

// The options of a shop article; null while loading or for other sources (reference null).
export const useArticleOptions = (reference: string | null): ShopArticleOptions | null => {
    const [options, setOptions] = useState<ShopArticleOptions | null>(null);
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

interface Props {
    codes: string[];
    options: ShopArticleOptions | null;
    onChange: (codes: string[]) => void;
    // Grid columns of the first dropdown, of the button and of the further dropdowns, which stand under the first one.
    className?: string;
    buttonClassName?: string;
    extraClassName?: string;
}

// Rendered into the parent's grid: the first finishing, a «+» that adds a finishing position, and one dropdown per further position
// (Tim, 01.12.2026: a copy of the first that can be changed where the position differs). The «+» replaced the field with the number of
// positions (Tim, 08.12.2026); a further position goes with «Veredelung entfernen» in its dropdown.
export const FinishingFields: FunctionComponent<Props> = ({ codes, options, onChange, className, buttonClassName, extraClassName }) => {
    const { t } = useTranslation();
    const choices = [
        { value: "", label: t("offer.positions.noFinishing") },
        ...(options?.finishings.map((finishing) => ({
            value: finishing.code,
            label: finishing.places.length > 0 ? `${finishing.label} (${finishing.places.join(", ")})` : finishing.label,
        })) ?? []),
    ];
    codes.forEach((code) => {
        if (!choices.some((choice) => choice.value === code)) {
            choices.push({ value: code, label: code });
        }
    });
    return (
        <>
            <SelectField
                label={codes.length > 1 ? t("offer.positions.finishingNumber", { number: 1 }) : t("offer.positions.finishing")}
                value={codes[0] ?? ""}
                options={choices}
                disabled={options === null && codes.length === 0}
                onChange={(code) => onChange(code === "" ? [] : [code, ...codes.slice(1)])}
                className={className}
            />
            {/* As high as the dropdown and at its lower edge, so the two stand on one line. */}
            <ActionButton
                // A new finishing position starts as a copy of the first; the salesperson changes it where it differs.
                onClick={() => onChange([...codes, codes[0]])}
                disabled={codes.length === 0 || codes.length >= MAX_FINISHINGS}
                title={t("offer.positions.finishingAdd")}
                className={cn("self-end", buttonClassName)}
            >
                <Plus />
                {t("offer.positions.finishingAddShort")}
            </ActionButton>
            {codes.slice(1).map((code, offset) => (
                <SelectField
                    key={offset + 1}
                    label={t("offer.positions.finishingNumber", { number: offset + 2 })}
                    value={code}
                    options={[{ value: "", label: t("offer.positions.finishingRemove") }, ...choices.filter((choice) => choice.value !== "")]}
                    onChange={(changed) =>
                        onChange(changed === "" ? codes.filter((_, index) => index !== offset + 1) : codes.map((current, index) => (index === offset + 1 ? changed : current)))
                    }
                    className={extraClassName}
                />
            ))}
        </>
    );
};
