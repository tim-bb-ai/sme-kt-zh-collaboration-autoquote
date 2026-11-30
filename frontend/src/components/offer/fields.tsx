import { useEffect, useState } from "react";
import type { FunctionComponent, KeyboardEvent, ReactNode } from "react";
import { cn } from "cn";

// Small building blocks of the one-screen quote view: amounts, labels and fields that save when they lose focus.

const CHF_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const QUANTITY_FORMAT = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 2 });

export const formatChf = (amount: number): string => CHF_FORMAT.format(amount);
export const formatQuantity = (quantity: number): string => QUANTITY_FORMAT.format(quantity);

// Margin bands of the P-Konfig mockup: from 38 % fine, 30 to 38 % watch, below 30 % too low (warning before the ERP transfer).
export const MARGIN_GOOD_PERCENT = 38;
export const MARGIN_LOW_PERCENT = 30;

export const marginClassName = (percent: number | null): string => {
    if (percent === null) {
        return "bg-bb-grau-hell/40";
    }
    if (percent >= MARGIN_GOOD_PERCENT) {
        return "bg-bb-gruen";
    }
    return percent >= MARGIN_LOW_PERCENT ? "bg-bb-lachs" : "bg-bb-rot";
};

export const PanelLabel: FunctionComponent<{ children: ReactNode; className?: string }> = ({ children, className }) => (
    <div className={cn("text-[0.7rem] font-medium tracking-[0.08em] text-muted-foreground uppercase", className)}>{children}</div>
);

export const Panel: FunctionComponent<{ children: ReactNode; className?: string }> = ({ children, className }) => (
    <section className={cn("rounded-lg border border-border bg-white p-4", className)}>{children}</section>
);

const FIELD_CLASS_NAME =
    "w-full rounded-md border border-input bg-white px-2.5 py-1.5 text-sm text-foreground outline-none transition-colors focus:border-ink focus:ring-2 focus:ring-ink/10 disabled:opacity-60";

interface TextFieldProps {
    value: string;
    onCommit: (value: string) => void;
    label?: string;
    placeholder?: string;
    multiline?: boolean;
    rows?: number;
    className?: string;
    inputClassName?: string;
    disabled?: boolean;
}

// Keeps what is typed locally and saves once, on leaving the field or on Enter (single line); Escape restores the saved value.
export const TextField: FunctionComponent<TextFieldProps> = (props) => {
    const { value, onCommit, label, placeholder, multiline = false, rows = 2, className, inputClassName, disabled } = props;
    const [text, setText] = useState(value);

    useEffect(() => setText(value), [value]);

    const commit = () => {
        if (text !== value) {
            onCommit(text);
        }
    };
    const onKeyDown = (event: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        if (event.key === "Escape") {
            setText(value);
        } else if (event.key === "Enter" && !multiline) {
            event.currentTarget.blur();
        }
    };

    return (
        <label className={cn("flex min-w-0 flex-col gap-1", className)}>
            {label !== undefined && <span className="text-xs text-muted-foreground">{label}</span>}
            {multiline ? (
                <textarea
                    value={text}
                    rows={rows}
                    placeholder={placeholder}
                    disabled={disabled}
                    onChange={(event) => setText(event.target.value)}
                    onBlur={commit}
                    onKeyDown={onKeyDown}
                    className={cn(FIELD_CLASS_NAME, "resize-y leading-snug", inputClassName)}
                />
            ) : (
                <input
                    value={text}
                    placeholder={placeholder}
                    disabled={disabled}
                    onChange={(event) => setText(event.target.value)}
                    onBlur={commit}
                    onKeyDown={onKeyDown}
                    className={cn(FIELD_CLASS_NAME, inputClassName)}
                />
            )}
        </label>
    );
};

interface NumberFieldProps {
    value: number | null;
    onCommit: (value: number | null) => void;
    label?: string;
    placeholder?: string;
    min?: number;
    allowEmpty?: boolean;
    decimals?: number;
    className?: string;
    inputClassName?: string;
    disabled?: boolean;
}

const parseNumber = (text: string): number | null => {
    const cleaned = text.replace(/['’\s]/g, "").replace(",", ".");
    if (cleaned === "") {
        return null;
    }
    const number = Number(cleaned);
    return Number.isFinite(number) ? number : Number.NaN;
};

// A number typed the Swiss way (1'000.50 or 1000,50); an empty field gives null when allowed, a wrong entry goes back to the saved value.
export const NumberField: FunctionComponent<NumberFieldProps> = (props) => {
    const { value, onCommit, label, placeholder, min = 0, allowEmpty = false, decimals, className, inputClassName, disabled } = props;
    const shown = (number: number | null) => (number === null ? "" : decimals === undefined ? String(number) : number.toFixed(decimals));
    const [text, setText] = useState(shown(value));

    useEffect(() => setText(shown(value)), [value]);

    const commit = () => {
        const number = parseNumber(text);
        if (number === null && allowEmpty) {
            if (value !== null) {
                onCommit(null);
            }
            return;
        }
        if (number === null || Number.isNaN(number) || number < min) {
            setText(shown(value));
            return;
        }
        if (number !== value) {
            onCommit(number);
        }
    };

    return (
        <label className={cn("flex min-w-0 flex-col gap-1", className)}>
            {label !== undefined && <span className="text-xs text-muted-foreground">{label}</span>}
            <input
                inputMode="decimal"
                value={text}
                placeholder={placeholder}
                disabled={disabled}
                onChange={(event) => setText(event.target.value)}
                onBlur={commit}
                onKeyDown={(event) => {
                    if (event.key === "Enter") {
                        event.currentTarget.blur();
                    } else if (event.key === "Escape") {
                        setText(shown(value));
                    }
                }}
                className={cn(FIELD_CLASS_NAME, "text-right tabular-nums", inputClassName)}
            />
        </label>
    );
};

interface SelectFieldProps {
    value: string;
    options: { value: string; label: string }[];
    onChange: (value: string) => void;
    label?: string;
    className?: string;
    disabled?: boolean;
}

export const SelectField: FunctionComponent<SelectFieldProps> = ({ value, options, onChange, label, className, disabled }) => (
    <label className={cn("flex min-w-0 flex-col gap-1", className)}>
        {label !== undefined && <span className="text-xs text-muted-foreground">{label}</span>}
        <select value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)} className={cn(FIELD_CLASS_NAME, "pr-7")}>
            {options.map((option) => (
                <option key={option.value} value={option.value}>
                    {option.label}
                </option>
            ))}
        </select>
    </label>
);

export const ActionButton: FunctionComponent<{
    children: ReactNode;
    onClick?: () => void;
    variant?: "primary" | "outline" | "ghost";
    disabled?: boolean;
    title?: string;
    className?: string;
    type?: "button" | "submit";
}> = ({ children, onClick, variant = "outline", disabled, title, className, type = "button" }) => (
    <button
        type={type}
        onClick={onClick}
        disabled={disabled}
        title={title}
        className={cn(
            "inline-flex h-9 cursor-pointer items-center justify-center gap-1.5 rounded-md px-3.5 text-sm font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-45 [&_svg]:size-4 [&_svg]:shrink-0",
            variant === "primary" && "bg-ink text-white hover:bg-ink/85",
            variant === "outline" && "border border-input bg-white text-ink hover:border-ink",
            variant === "ghost" && "text-ink hover:bg-surface",
            className,
        )}
    >
        {children}
    </button>
);
