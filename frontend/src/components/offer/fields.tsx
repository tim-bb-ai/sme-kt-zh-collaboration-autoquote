import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronDown, TriangleAlert } from "lucide-react";
import type { FunctionComponent, KeyboardEvent, ReactNode, RefObject, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";
import { cn } from "cn";
import { marginBands } from "@/hooks/useDemoMode";

// Small building blocks of the one-screen quote view: amounts, labels and fields that save when they lose focus.

const CHF_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const QUANTITY_FORMAT = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 2 });

export const formatChf = (amount: number): string => CHF_FORMAT.format(amount);
export const formatQuantity = (quantity: number): string => QUANTITY_FORMAT.format(quantity);

// Margin bands from the local settings (see marginBands): from the good margin fine, from the minimum watch, below too low (warning
// before the ERP transfer). Without bands the margin shows without a colour.

// A loss (price below cost) is red also where the margin has no percent, e.g. at price 0 (Tim, 08.12.2026).
export const marginClassName = (percent: number | null, isLoss = false): string => {
    if (percent === null) {
        return isLoss ? "bg-bb-rot" : "bg-bb-grau-hell/40";
    }
    const { good, min } = marginBands();
    if (good === null && min === null) {
        return "bg-bb-grau-hell/40";
    }
    if (good !== null && percent >= good) {
        return "bg-bb-gruen";
    }
    return min === null || percent >= min ? "bg-bb-lachs" : "bg-bb-rot";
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
    // The price is below the cost: red, also when there is no percent (price 0).
    isLoss?: boolean;
    className?: string;
    boxClassName?: string;
    inputClassName?: string;
}> = ({ percent, onCommit, label, placeholder, isDisabled = false, isLoss = false, className, boxClassName, inputClassName }) => {
    const shown = (value: number | null) => (value === null ? "" : value.toFixed(1));
    const [text, setText] = useState(shown(percent));

    useEffect(() => setText(shown(percent)), [percent]);

    const commit = () => {
        const value = Number(text.replace("%", "").replace(",", ".").trim());
        if (text.trim() === "" || !Number.isFinite(value) || value >= 100 || value.toFixed(1) === shown(percent)) {
            setText(shown(percent));
            return;
        }
        setText(shown(value));
        onCommit(value);
    };

    return (
        <label className={cn("flex min-w-0 flex-col gap-1.5", className)}>
            {label !== undefined && <FieldLabel>{label}</FieldLabel>}
            <span className={cn("flex min-h-9 items-center rounded-md border border-input focus-within:border-ink", marginClassName(percent, isLoss), boxClassName)}>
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
                    className={cn("w-full min-w-0 bg-transparent pl-2 text-right text-sm leading-5 font-semibold text-ink tabular-nums outline-none", inputClassName)}
                />
                <span className="pr-1.5 pl-1 text-sm leading-5 font-semibold text-ink">%</span>
            </span>
        </label>
    );
};

// The title of a panel or of a part of the page.
export const PanelLabel: FunctionComponent<{ children: ReactNode; className?: string }> = ({ children, className }) => (
    <h2 className={cn("font-sans text-[0.9375rem] leading-6 font-bold tracking-normal text-ink", className)}>{children}</h2>
);

// The title row of a panel: the same height and the same left edge in every panel, so neighbouring panels line up (Tim, 28.12.2026).
export const PanelHeader: FunctionComponent<{ title: ReactNode; children?: ReactNode; className?: string }> = ({ title, children, className }) => (
    <div className={cn("flex min-h-12 flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-border px-5 py-1.5", className)}>
        <PanelLabel>{title}</PanelLabel>
        {children}
    </div>
);

export const PANEL_CLASS_NAME = "rounded-xl border border-border bg-white shadow-panel";

// A white panel. With a title it gets the title row, and its content starts at the same edge as the title.
export const Panel: FunctionComponent<{ children: ReactNode; title?: ReactNode; actions?: ReactNode; className?: string; bodyClassName?: string }> = ({
    children,
    title,
    actions,
    className,
    bodyClassName,
}) => (
    <section className={cn(PANEL_CLASS_NAME, className)}>
        {title !== undefined && <PanelHeader title={title}>{actions}</PanelHeader>}
        <div className={cn("flex flex-col gap-3 px-5 py-4", bodyClassName)}>{children}</div>
    </section>
);

// The label above a field.
export const FieldLabel: FunctionComponent<{ children: ReactNode; className?: string }> = ({ children, className }) => (
    <span className={cn("text-xs leading-4 text-muted-foreground", className)}>{children}</span>
);

// Every control of one line (text, number, list, button, switch) is 36 px high and has its text at the same edge, so fields next to and
// below each other line up (Tim, 28.12.2026).
export const FIELD_CLASS_NAME =
    "block min-h-9 w-full rounded-md border border-input bg-white px-3 py-[7px] text-sm leading-5 text-foreground outline-none transition-colors placeholder:text-bb-grau-dunkel/70 hover:border-bb-grau-dunkel/50 focus:border-ink focus:ring-2 focus:ring-ink/10 disabled:opacity-60";

// The columns of the quote: customer, positions and total share them, so their fields stand below each other.
export const QUOTE_GRID_CLASS_NAME = "grid items-start gap-x-4 gap-y-3 sm:grid-cols-2 xl:grid-cols-4";

// A switch of a few choices next to each other, as high as a field.
export const SEGMENTS_CLASS_NAME = "inline-flex h-9 items-stretch gap-0.5 rounded-md border border-input bg-white p-[3px] text-sm";
export const segmentClassName = (isActive: boolean): string =>
    cn(
        "inline-flex cursor-pointer items-center justify-center rounded-[5px] px-2.5 whitespace-nowrap transition-colors disabled:cursor-default",
        isActive ? "bg-ink font-semibold text-white" : "text-muted-foreground hover:bg-surface hover:text-ink",
    );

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
        // The brand font arrives after the first drawing and breaks the lines differently.
        document.fonts.addEventListener("loadingdone", resize);
        return () => {
            observer.disconnect();
            document.fonts.removeEventListener("loadingdone", resize);
        };
    }, [ref, text]);
};

const LINE_BREAKS = /[\r\n]+/g;

// Two text areas shown as one field (the description and its addition): the box draws the border, the areas inside have none.
export const JOINED_BOX_CLASS_NAME =
    "rounded-md border border-input bg-white transition-colors focus-within:border-ink focus-within:ring-2 focus-within:ring-ink/10 hover:border-bb-grau-dunkel/50";
export const JOINED_FIELD_CLASS_NAME = "rounded-none border-0 bg-transparent focus:ring-0";

// A text area that is always as high as its text.
export const AutoTextarea: FunctionComponent<TextareaHTMLAttributes<HTMLTextAreaElement> & { value: string }> = ({ className, rows = 1, ...props }) => {
    const ref = useRef<HTMLTextAreaElement>(null);
    useAutoHeight(ref, props.value);
    return <textarea ref={ref} rows={rows} {...props} className={cn(FIELD_CLASS_NAME, "resize-none overflow-hidden", className)} />;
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
        <label className={cn("flex min-w-0 flex-col gap-1.5", className)}>
            {label !== undefined && <FieldLabel>{label}</FieldLabel>}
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
        // A typed value takes the field's format at once, also when it does not change the value (Tim, 08.12.2026).
        setText(shown(number));
        if (number !== value) {
            onCommit(number);
        }
    };

    return (
        <label className={cn("flex min-w-0 flex-col gap-1.5", className)}>
            {label !== undefined && <FieldLabel>{label}</FieldLabel>}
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

// A list to choose from. It draws its own arrow: the browser's one moves the text away from the edge the other fields have.
export const SelectBox: FunctionComponent<SelectHTMLAttributes<HTMLSelectElement> & { options: { value: string; label: string }[]; boxClassName?: string }> = ({
    options,
    className,
    boxClassName,
    ...props
}) => (
    <span className={cn("relative flex min-w-0", boxClassName)}>
        <select {...props} className={cn(FIELD_CLASS_NAME, "cursor-pointer appearance-none pr-9 text-ellipsis disabled:cursor-default", className)}>
            {options.map((option) => (
                <option key={option.value} value={option.value}>
                    {option.label}
                </option>
            ))}
        </select>
        <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2" />
    </span>
);

interface SelectFieldProps {
    value: string;
    options: { value: string; label: string }[];
    onChange: (value: string) => void;
    label?: string;
    className?: string;
    disabled?: boolean;
}

export const SelectField: FunctionComponent<SelectFieldProps> = ({ value, options, onChange, label, className, disabled }) => (
    <label className={cn("flex min-w-0 flex-col gap-1.5", className)}>
        {label !== undefined && <FieldLabel>{label}</FieldLabel>}
        <SelectBox
            value={value}
            options={options}
            disabled={disabled}
            title={options.find((option) => option.value === value)?.label}
            onChange={(event) => onChange(event.target.value)}
        />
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
            "inline-flex h-9 shrink-0 cursor-pointer items-center justify-center gap-2 rounded-md px-3.5 text-sm font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-45 [&_svg]:size-4 [&_svg]:shrink-0",
            variant === "primary" && "bg-ink text-white hover:bg-ink/85",
            variant === "outline" && "border border-input bg-white text-ink hover:border-ink",
            variant === "ghost" && "text-ink hover:bg-surface",
            className,
        )}
    >
        {children}
    </button>
);

// A field picked from a list or typed in by hand, as the enventa header fields (Liefertext, Zahlung, VK, ABW): the arrow opens the
// whole list; typing shows the entries that contain every typed word, the closest first (Tim, 02.12.2026: «wie überall direkt das
// naheliegendste vorschlagen»). Arrow keys move through the list, Enter takes the marked entry. Saves on picking, on leaving the field
// and on Enter; Escape restores the saved value. With onlyOptions a typed text that is no entry becomes the closest entry on leaving
// the field, or the saved value when nothing matches.
export const ComboField: FunctionComponent<{
    value: string;
    options: string[];
    onCommit: (value: string) => void;
    label?: string;
    chooseLabel: string;
    // Further text an entry is found by, e.g. enventa's short sign of a person.
    aliases?: Record<string, string>;
    onlyOptions?: boolean;
    className?: string;
    inputClassName?: string;
}> = ({ value, options, onCommit, label, chooseLabel, aliases, onlyOptions = false, className, inputClassName }) => {
    const [text, setText] = useState(value);
    const [isOpen, setIsOpen] = useState(false);
    // The typed text the list is filtered by; null shows the whole list (opened by the arrow).
    const [filter, setFilter] = useState<string | null>(null);
    const [marked, setMarked] = useState(0);
    const listRef = useRef<HTMLUListElement>(null);
    // The latest text and the last saved value, also for the blur that follows Enter in the same event.
    const textRef = useRef(value);
    const savedRef = useRef(value);

    useEffect(() => {
        setText(value);
        textRef.current = value;
        savedRef.current = value;
    }, [value]);

    const shown = filter === null ? options : closestOptions(options, filter, aliases);

    useEffect(() => {
        listRef.current?.children[marked]?.scrollIntoView({ block: "nearest" });
    }, [marked, isOpen]);

    const commit = (next: string) => {
        setText(next);
        textRef.current = next;
        setIsOpen(false);
        setFilter(null);
        if (next !== savedRef.current) {
            savedRef.current = next;
            onCommit(next);
        }
    };
    // The text as it is saved when the field is left without picking.
    const settled = (typed: string): string => {
        const trimmed = typed.trim();
        if (!onlyOptions || trimmed === "") {
            return typed;
        }
        const exact = options.find((option) => option.toLocaleLowerCase() === trimmed.toLocaleLowerCase());
        return exact ?? closestOptions(options, trimmed, aliases).at(0) ?? value;
    };
    const open = (all: boolean) => {
        setFilter(all ? null : text);
        setMarked(all ? Math.max(0, options.indexOf(text)) : 0);
        setIsOpen(true);
    };

    return (
        <div className={cn("relative flex min-w-0 flex-col gap-1.5", className)}>
            {label !== undefined && <FieldLabel>{label}</FieldLabel>}
            <div className="relative">
                <AutoTextarea
                    value={text}
                    rows={1}
                    aria-label={label}
                    onChange={(event) => {
                        const typed = event.target.value.replace(LINE_BREAKS, " ");
                        setText(typed);
                        textRef.current = typed;
                        setFilter(typed);
                        setMarked(0);
                        setIsOpen(true);
                    }}
                    onBlur={() => commit(settled(textRef.current))}
                    onKeyDown={(event) => {
                        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
                            event.preventDefault();
                            if (!isOpen) {
                                open(text.trim() === "" || options.includes(text));
                                return;
                            }
                            const step = event.key === "ArrowDown" ? 1 : -1;
                            setMarked((index) => Math.min(Math.max(index + step, 0), Math.max(shown.length - 1, 0)));
                        } else if (event.key === "Enter") {
                            event.preventDefault();
                            const picked = shown.at(marked);
                            if (isOpen && picked !== undefined) {
                                commit(picked);
                            }
                            event.currentTarget.blur();
                        } else if (event.key === "Escape") {
                            setText(value);
                            textRef.current = value;
                            setIsOpen(false);
                            setFilter(null);
                        }
                    }}
                    className={cn("pr-9", inputClassName)}
                />
                <button
                    type="button"
                    title={chooseLabel}
                    aria-label={chooseLabel}
                    disabled={options.length === 0}
                    // Keeps the focus in the text, so opening the list does not save it half typed.
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => (isOpen && filter === null ? setIsOpen(false) : open(true))}
                    className="absolute top-px right-px flex h-[34px] w-[34px] cursor-pointer items-center justify-center rounded-r-[5px] text-ink hover:bg-surface disabled:cursor-default disabled:opacity-40 [&_svg]:size-4"
                >
                    <ChevronDown />
                </button>
            </div>
            {isOpen && shown.length > 0 && (
                <ul ref={listRef} className="absolute top-full right-0 left-0 z-20 mt-1 max-h-72 overflow-y-auto rounded-md border border-border bg-white py-1 text-sm shadow-lg">
                    {shown.map((option, index) => (
                        <li key={option}>
                            <button
                                type="button"
                                onMouseDown={(event) => event.preventDefault()}
                                onMouseEnter={() => setMarked(index)}
                                onClick={() => commit(option)}
                                className={cn("w-full cursor-pointer px-3 py-1.5 text-left", index === marked && "bg-surface", option === value && "font-semibold")}
                            >
                                {option}
                                {aliases?.[option] !== undefined && <span className="ml-1.5 text-xs text-muted-foreground">{aliases[option]}</span>}
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
};

const WORDS = /[\p{L}\p{N}]+/gu;

// The entries that contain every typed word (also in their alias), closest first: equal to the text, starting with it, a word
// starting with it, then the rest in list order. An empty text keeps the whole list.
const closestOptions = (options: string[], typed: string, aliases?: Record<string, string>): string[] => {
    const query = typed.trim().toLocaleLowerCase();
    const words: string[] = query.match(WORDS) ?? [];
    if (words.length === 0) {
        return options;
    }
    const rank = (option: string): number => {
        const name = option.toLocaleLowerCase();
        const alias = (aliases?.[option] ?? "").toLocaleLowerCase();
        if (name === query || alias === query) {
            return 0;
        }
        if (name.startsWith(query) || alias.startsWith(query)) {
            return 1;
        }
        return (name.match(WORDS) ?? []).some((word) => word.startsWith(words[0])) ? 2 : 3;
    };
    return options
        .filter((option) => {
            const haystack = `${option} ${aliases?.[option] ?? ""}`.toLocaleLowerCase();
            return words.every((word) => haystack.includes(word));
        })
        .map((option, index) => ({ option, index, rank: rank(option) }))
        .sort((a, b) => a.rank - b.rank || a.index - b.index)
        .map(({ option }) => option);
};

// Quantities the shop does not sell like this (minimum quantity of the article or a print technique), Tim 02.12.2026: warn.
export const ShopWarning: FunctionComponent<{ text: string }> = ({ text }) => (
    <span className="flex w-full items-start gap-2 rounded-md bg-bb-gelb-50 px-3 py-2 text-xs leading-4 [&_svg]:mt-px [&_svg]:size-3.5 [&_svg]:shrink-0">
        <TriangleAlert />
        <span>{text.split("; ").join(" · ")}</span>
    </span>
);
