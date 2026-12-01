import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import type { FunctionComponent, KeyboardEvent, ReactNode, RefObject, TextareaHTMLAttributes } from "react";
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

// Margin on the sales price in percent: (price - cost) / price.
export const marginPercent = (price: number | null, cost: number | null): number | null =>
    price === null || cost === null || price === 0 ? null : Math.round(((price - cost) / price) * 1000) / 10;

// The unit price that gives the margin on the cost price, to the Rappen; null for a margin of 100 % or more.
export const priceForMargin = (cost: number, percent: number): number | null => (percent >= 100 ? null : Math.round((cost / (1 - percent / 100)) * 100) / 100);

// A margin to type in: shows the current margin in its colour band and gives the typed one back (Tim, 01.12.2026: the margin can be
// set wherever it is shown).
export const MarginField: FunctionComponent<{
    percent: number | null;
    onCommit: (percent: number) => void;
    label?: string;
    placeholder?: string;
    isDisabled?: boolean;
    className?: string;
    inputClassName?: string;
}> = ({ percent, onCommit, label, placeholder, isDisabled = false, className, inputClassName }) => {
    const shown = (value: number | null) => (value === null ? "" : value.toFixed(1));
    const [text, setText] = useState(shown(percent));

    useEffect(() => setText(shown(percent)), [percent]);

    const commit = () => {
        const value = Number(text.replace("%", "").replace(",", ".").trim());
        if (text.trim() === "" || !Number.isFinite(value) || value >= 100 || value.toFixed(1) === shown(percent)) {
            setText(shown(percent));
            return;
        }
        onCommit(value);
    };

    return (
        <label className={cn("flex flex-col gap-1", className)}>
            {label !== undefined && <span className="text-xs text-muted-foreground">{label}</span>}
            <span className={cn("flex items-center rounded-md border border-input focus-within:border-ink", marginClassName(percent))}>
                <input
                    value={text}
                    inputMode="decimal"
                    placeholder={placeholder}
                    disabled={isDisabled}
                    onChange={(event) => setText(event.target.value)}
                    onBlur={commit}
                    onKeyDown={(event) => {
                        if (event.key === "Enter") {
                            event.currentTarget.blur();
                        } else if (event.key === "Escape") {
                            setText(shown(percent));
                        }
                    }}
                    className={cn("w-full min-w-0 bg-transparent py-1.5 pl-2 text-right text-sm font-semibold text-ink tabular-nums outline-none", inputClassName)}
                />
                <span className="pr-2 pl-1 text-sm font-semibold text-ink">%</span>
            </span>
        </label>
    );
};

export const PanelLabel: FunctionComponent<{ children: ReactNode; className?: string }> = ({ children, className }) => (
    <div className={cn("text-[0.7rem] font-semibold tracking-[0.08em] text-bb-grau-dunkel uppercase", className)}>{children}</div>
);

export const Panel: FunctionComponent<{ children: ReactNode; className?: string }> = ({ children, className }) => (
    <section className={cn("rounded-lg border border-border bg-white p-4", className)}>{children}</section>
);

const FIELD_CLASS_NAME =
    "w-full rounded-md border border-input bg-white px-2.5 py-1.5 text-sm text-foreground outline-none transition-colors hover:border-bb-grau-hell focus:border-ink focus:ring-2 focus:ring-ink/10 disabled:opacity-60";

// Grows a text area with its text, so a field always shows the whole text (Tim, 30.11.2026: rather scroll longer than cut text).
// It measures again when the text changes and when the field gets wider or narrower.
export const useAutoHeight = (ref: RefObject<HTMLTextAreaElement | null>, text: string) => {
    useLayoutEffect(() => {
        const element = ref.current;
        if (element === null) {
            return;
        }
        const resize = () => {
            element.style.height = "auto";
            const borders = element.offsetHeight - element.clientHeight;
            element.style.height = `${element.scrollHeight + borders}px`;
        };
        resize();
        let width = element.offsetWidth;
        const observer = new ResizeObserver(() => {
            if (element.offsetWidth !== width) {
                width = element.offsetWidth;
                resize();
            }
        });
        observer.observe(element);
        return () => observer.disconnect();
    }, [ref, text]);
};

const LINE_BREAKS = /[\r\n]+/g;

// Two text areas shown as one field (the description and its addition): the box draws the border, the areas inside have none.
export const JOINED_BOX_CLASS_NAME =
    "rounded-md border border-input bg-white transition-colors focus-within:border-ink focus-within:ring-2 focus-within:ring-ink/10 hover:border-bb-grau-hell";
export const JOINED_FIELD_CLASS_NAME = "rounded-none border-0 bg-transparent focus:ring-0";

// A text area that is always as high as its text.
export const AutoTextarea: FunctionComponent<TextareaHTMLAttributes<HTMLTextAreaElement> & { value: string }> = ({ className, rows = 1, ...props }) => {
    const ref = useRef<HTMLTextAreaElement>(null);
    useAutoHeight(ref, props.value);
    return <textarea ref={ref} rows={rows} {...props} className={cn(FIELD_CLASS_NAME, "resize-none overflow-hidden leading-snug", className)} />;
};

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
    // Called on every keystroke, e.g. to show suggestions; saving still happens on leaving the field.
    onTextChange?: (text: string) => void;
}

// Keeps what is typed locally and saves once, on leaving the field or on Enter (single line); Escape restores the saved value.
// Every field wraps and grows with its text; a single-line field keeps its text on one line of data (no line breaks).
export const TextField: FunctionComponent<TextFieldProps> = (props) => {
    const { value, onCommit, label, placeholder, multiline = false, rows, className, inputClassName, disabled, onTextChange } = props;
    const [text, setText] = useState(value);

    useEffect(() => setText(value), [value]);

    const commit = () => {
        if (text !== value) {
            onCommit(text);
        }
    };
    const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
        if (event.key === "Escape") {
            setText(value);
        } else if (event.key === "Enter" && !multiline) {
            event.preventDefault();
            event.currentTarget.blur();
        }
    };

    return (
        <label className={cn("flex min-w-0 flex-col gap-1", className)}>
            {label !== undefined && <span className="text-xs text-muted-foreground">{label}</span>}
            <AutoTextarea
                value={text}
                rows={rows ?? (multiline ? 2 : 1)}
                placeholder={placeholder}
                disabled={disabled}
                onChange={(event) => {
                    const typed = multiline ? event.target.value : event.target.value.replace(LINE_BREAKS, " ");
                    setText(typed);
                    onTextChange?.(typed);
                }}
                onBlur={commit}
                onKeyDown={onKeyDown}
                className={inputClassName}
            />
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

// A field picked from a list or typed in by hand, as the enventa header fields (Liefertext, Zahlung, VK): the arrow opens the whole
// list, a typed text is kept as it is. Saves on picking, on leaving the field and on Enter; Escape restores the saved value.
export const ComboField: FunctionComponent<{
    value: string;
    options: string[];
    onCommit: (value: string) => void;
    label?: string;
    chooseLabel: string;
    className?: string;
    inputClassName?: string;
}> = ({ value, options, onCommit, label, chooseLabel, className, inputClassName }) => {
    const [text, setText] = useState(value);
    const [isOpen, setIsOpen] = useState(false);

    useEffect(() => setText(value), [value]);

    const commit = (next: string) => {
        setText(next);
        if (next !== value) {
            onCommit(next);
        }
    };

    return (
        <div className={cn("relative flex min-w-0 flex-col gap-1", className)}>
            {label !== undefined && <span className="text-xs text-muted-foreground">{label}</span>}
            <div className="flex">
                <AutoTextarea
                    value={text}
                    rows={1}
                    aria-label={label}
                    onChange={(event) => setText(event.target.value.replace(LINE_BREAKS, " "))}
                    onBlur={() => {
                        setIsOpen(false);
                        commit(text);
                    }}
                    onKeyDown={(event) => {
                        if (event.key === "Enter") {
                            event.preventDefault();
                            event.currentTarget.blur();
                        } else if (event.key === "Escape") {
                            setText(value);
                            setIsOpen(false);
                        }
                    }}
                    className={cn("rounded-r-none", inputClassName)}
                />
                <button
                    type="button"
                    title={chooseLabel}
                    aria-label={chooseLabel}
                    disabled={options.length === 0}
                    // Keeps the focus in the text, so opening the list does not save it half typed.
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => setIsOpen((open) => !open)}
                    className="flex w-8 shrink-0 cursor-pointer items-center justify-center rounded-r-md border border-l-0 border-input bg-white text-ink hover:bg-surface disabled:cursor-default disabled:opacity-40 [&_svg]:size-4"
                >
                    <ChevronDown />
                </button>
            </div>
            {isOpen && (
                <ul className="absolute top-full right-0 left-0 z-20 mt-1 max-h-72 overflow-y-auto rounded-md border border-border bg-white py-1 text-sm shadow-lg">
                    {options.map((option) => (
                        <li key={option}>
                            <button
                                type="button"
                                onMouseDown={(event) => event.preventDefault()}
                                onClick={() => {
                                    setIsOpen(false);
                                    commit(option);
                                }}
                                className={cn("w-full cursor-pointer px-2.5 py-1.5 text-left hover:bg-surface", option === text && "font-semibold")}
                            >
                                {option}
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
};
