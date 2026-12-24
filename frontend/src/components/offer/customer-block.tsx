import { useEffect, useRef, useState } from "react";
import type { FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { ComboField, PanelLabel, TextField } from "@/components/offer/fields";
import { customersService } from "@/services/customers";
import type { Customer } from "@/services/customers";
import { QuoteLanguages } from "@/services/extraction";
import type { QuoteLanguage } from "@/services/extraction";
import { QuoteCurrencies, quoteDraftService } from "@/services/quote-draft";
import type { DraftCustomer, DraftHeader, ErpHeaderOptions } from "@/services/quote-draft";
import { useUserProfile } from "@/hooks/useUserProfile";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The customer of the quote as its own block (Tim, 30.11.2026: not small as in the mockup). The fields come from the mail and can be
// changed. Typing into a field suggests customers of bb's customer list; picking one, or typing a known customer number, fills in
// what the list knows (address, phone, e-mail, payment terms, VK, ABW; Tim, 01.12.2026). A customer with English, French or Italian in the
// list gets the quote in that language right away, and the PDF currency follows the customer's currency (Tim, 02.12.2026).

// Fields whose text is looked up in the customer list (contact and salutation are not in it).
const SEARCHED: (keyof DraftCustomer)[] = ["number", "company", "email", "phone", "street", "postal_city"];
const MIN_SEARCH_LENGTH = 2;
const SEARCH_DELAY_MS = 250;

// Ordered so that the long fields (company, salutation, street) get two of the four columns.
const FIELDS: { key: keyof DraftCustomer; wide?: boolean }[] = [
    { key: "company", wide: true },
    { key: "company_2", wide: true },
    { key: "contact" },
    { key: "salutation", wide: true },
    { key: "email" },
    { key: "phone" },
    { key: "street", wide: true },
    { key: "postal_city", wide: true },
];

// The header fields of the enventa offer and the list each is picked from (Tim, 01.12.2026; bb's Anleitung Angebote, Kopfdaten).
// VK and ABW offer only the people of bb's areas Sales and Order Processing, found also by their short sign (Tim, 02.12.2026).
// Lieferung takes only enventa's choices (Tim, 07.12.2026). The status of the offer is not shown: it is set by itself (the default of
// the header options) and changes later in enventa (Tim, 08.12.2026).
type HeaderTextField = Exclude<keyof DraftHeader, "delivery_text_auto" | "delivery_text_note">;

const HEADER_FIELDS: {
    key: HeaderTextField;
    options: (options: ErpHeaderOptions) => string[];
    wide?: boolean;
    staff?: boolean;
    fixed?: boolean;
}[] = [
    { key: "delivery_text_1", options: (options) => options.delivery_texts_1, wide: true },
    { key: "delivery_text_2", options: (options) => options.delivery_texts_2, wide: true },
    { key: "payment_terms", options: (options) => options.payment_terms, wide: true },
    { key: "sales_rep", options: (options) => options.sales_reps, staff: true },
    { key: "handler", options: (options) => options.handlers, staff: true },
    { key: "delivery_terms", options: (options) => options.delivery_terms, fixed: true },
];

const NO_OPTIONS: ErpHeaderOptions = {
    delivery_texts_1: [],
    delivery_texts_2: [],
    payment_terms: [],
    staff: [],
    sales_reps: [],
    handlers: [],
    people: [],
    staff_codes: {},
    statuses: [],
    delivery_terms: [],
};

// The short signs of each person, to find a name by its sign.
const codesByName = (codes: Record<string, string>): Record<string, string> => {
    const byName: Record<string, string> = {};
    Object.entries(codes).forEach(([code, name]) => {
        byName[name] = name in byName ? `${byName[name]}, ${code}` : code;
    });
    return byName;
};

const LANGUAGES: QuoteLanguage[] = Object.values(QuoteLanguages);

// Only what the list knows overwrites a field; an empty value in the list keeps what came from the mail.
const filled = <T extends object>(values: T): Partial<T> =>
    Object.fromEntries(Object.entries(values).filter(([, value]) => typeof value === "string" && value.trim() !== "")) as Partial<T>;

export const CustomerBlock: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { draft } = workspace;
    const userProfile = useUserProfile();
    const [headerOptions, setHeaderOptions] = useState<ErpHeaderOptions>(NO_OPTIONS);
    // The field whose suggestions are shown, and the customers found for its text.
    const [suggestFor, setSuggestFor] = useState<keyof DraftCustomer | null>(null);
    const [suggestions, setSuggestions] = useState<Customer[]>([]);
    const searchTimer = useRef<number | undefined>(undefined);
    const latestSearch = useRef(0);

    useEffect(() => {
        quoteDraftService
            .getHeaderOptions()
            .then(setHeaderOptions)
            .catch(() => setHeaderOptions(NO_OPTIONS));
    }, []);

    if (draft === null) {
        return null;
    }
    const customer = draft.customer;
    const staffAliases = codesByName(headerOptions.staff_codes);
    // The VK is mandatory and has to be a person: the customer list also has house accounts there (Tim, 15.12.2026). The PDF and the
    // handover to enventa are refused without one (StaffDirectory.lacks_sales_rep).
    const isPerson = (name: string) => headerOptions.people.length === 0 || headerOptions.people.some((person) => person.toLocaleLowerCase() === name.trim().toLocaleLowerCase());
    const isSalesRepMissing = !isPerson(draft.header.sales_rep);
    const save = (key: keyof DraftCustomer) => (value: string) => void workspace.updateDraft({ customer: { [key]: value } });
    const saveHeader = (key: HeaderTextField) => (value: string) => void workspace.updateDraft({ header: { [key]: value } });

    const suggest = (key: keyof DraftCustomer) => (text: string) => {
        window.clearTimeout(searchTimer.current);
        setSuggestFor(key);
        const request = ++latestSearch.current;
        if (text.trim().length < MIN_SEARCH_LENGTH) {
            setSuggestions([]);
            return;
        }
        searchTimer.current = window.setTimeout(() => {
            customersService
                .search(text)
                .then((found) => request === latestSearch.current && setSuggestions(found))
                .catch(() => setSuggestions([]));
        }, SEARCH_DELAY_MS);
    };
    const closeSuggestions = () => {
        latestSearch.current++;
        setSuggestFor(null);
        setSuggestions([]);
    };
    const fill = async (found: Customer) => {
        closeSuggestions();
        // The VK is the person who uses the tool, with their ABW (Tim, 15.12.2026); only without one they come from the customer list.
        const isUserSet = userProfile !== null && userProfile.name !== "";
        const listSalesRep = isPerson(found.sales_rep) ? found.sales_rep : "";
        const userSalesRep = isSalesRepMissing ? (userProfile?.name ?? "") : "";
        // Signs without a person (enventa's own, e.g. for web orders) are left out (Tim, 02.12.2026).
        const listHandler = headerOptions.staff_codes[found.handler] ?? "";
        const hasUserHandler = isUserSet && userProfile.handler !== "" && draft.header.handler !== "";
        const currency = QuoteCurrencies.find((known) => known === found.currency);
        await workspace.updateDraft({
            ...(currency !== undefined && currency !== draft.currency ? { currency } : {}),
            customer: filled({
                number: found.number,
                company: found.company,
                company_2: found.company_2,
                street: found.street,
                postal_city: [found.postal_code, found.city].filter((part) => part !== "").join(" "),
                phone: found.phone || found.mobile,
                email: found.email,
            }),
            header: filled({
                payment_terms: found.payment_terms,
                sales_rep: isUserSet ? userSalesRep : listSalesRep,
                handler: hasUserHandler ? "" : listHandler,
            }),
        });
        const language = LANGUAGES.find((known) => known === found.language);
        if (language !== undefined && language !== draft.language) {
            await workspace.setLanguage(language);
        }
    };
    // A typed customer number fills in the customer when the list knows it; otherwise only the number is saved.
    const saveNumber = (number: string) => {
        closeSuggestions();
        customersService
            .find(number)
            .then(fill)
            .catch(() => save("number")(number));
    };
    const withSuggestions = (key: keyof DraftCustomer, field: ReactNode, className?: string) => (
        <div key={key} className={cn("relative", className)} onBlur={closeSuggestions}>
            {field}
            {suggestFor === key && suggestions.length > 0 && (
                <ul className="absolute top-full right-0 left-0 z-20 mt-1 max-h-80 min-w-[18rem] overflow-y-auto rounded-md border border-border bg-white py-1 text-sm shadow-lg">
                    {suggestions.map((found) => (
                        <li key={found.number}>
                            <button
                                type="button"
                                onMouseDown={(event) => event.preventDefault()}
                                onClick={() => void fill(found)}
                                className="flex w-full cursor-pointer flex-col px-2.5 py-1.5 text-left hover:bg-surface"
                            >
                                <span className="font-semibold">
                                    {found.number} · {found.company}
                                </span>
                                <span className="text-xs text-muted-foreground">
                                    {[found.street, [found.postal_code, found.city].filter((part) => part !== "").join(" ")].filter((part) => part !== "").join(", ")}
                                </span>
                            </button>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );

    return (
        <section className="rounded-xl border border-border bg-white shadow-panel">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-2.5">
                <PanelLabel>{t("offer.customer.label")}</PanelLabel>
                {customer.number.trim() === "" && <span className="rounded bg-bb-gelb-50 px-2 py-0.5 text-xs">{t("offer.customer.numberMissing")}</span>}
            </div>
            <div className="grid gap-x-4 gap-y-3 px-5 py-4 sm:grid-cols-2 lg:grid-cols-4">
                {withSuggestions(
                    "number",
                    <TextField
                        label={t("offer.customer.fields.number")}
                        value={customer.number}
                        placeholder={t("offer.customer.numberPlaceholder")}
                        onCommit={saveNumber}
                        onTextChange={suggest("number")}
                        inputClassName={cn("font-semibold", customer.number.trim() === "" && "border-bb-gelb bg-bb-gelb-25")}
                    />,
                )}
                {FIELDS.map((field) => {
                    const isSearched = SEARCHED.includes(field.key);
                    const textField = (
                        <TextField
                            key={field.key}
                            label={t(`offer.customer.fields.${field.key}`)}
                            value={customer[field.key]}
                            onCommit={save(field.key)}
                            onTextChange={isSearched ? suggest(field.key) : undefined}
                            className={field.wide === true && !isSearched ? "sm:col-span-2" : undefined}
                            inputClassName={field.key === "company" ? "font-semibold" : undefined}
                        />
                    );
                    return isSearched ? withSuggestions(field.key, textField, field.wide === true ? "sm:col-span-2" : undefined) : textField;
                })}
            </div>
            <div className="border-t border-border px-5 pt-3 pb-4">
                <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                    <PanelLabel>{t("offer.customer.header")}</PanelLabel>
                    {isSalesRepMissing && <span className="rounded bg-bb-gelb-50 px-2 py-0.5 text-xs">{t("offer.customer.salesRepMissing")}</span>}
                </div>
                <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2 lg:grid-cols-4">
                    <TextField
                        label={t("offer.customer.headerFields.title")}
                        value={draft.title}
                        onCommit={(title) => void workspace.updateDraft({ title })}
                        className="sm:col-span-2 lg:col-span-4"
                        inputClassName="font-semibold"
                    />
                    {HEADER_FIELDS.map((field) => {
                        const combo = (
                            <ComboField
                                key={field.key}
                                label={t(`offer.customer.headerFields.${field.key}`)}
                                value={draft.header[field.key]}
                                options={field.options(headerOptions)}
                                onCommit={saveHeader(field.key)}
                                chooseLabel={t("offer.customer.chooseOption")}
                                aliases={field.staff === true ? staffAliases : undefined}
                                onlyOptions={field.staff === true || field.fixed === true}
                                className={field.wide === true ? "sm:col-span-2" : undefined}
                                inputClassName={field.key === "sales_rep" && isSalesRepMissing ? "border-bb-gelb bg-bb-gelb-25" : undefined}
                            />
                        );
                        // Liefertext 1 with the reason of the tool's pick (Tim, 14.12.2026: the salesperson only confirms it).
                        if (field.key !== "delivery_text_1" || draft.header.delivery_text_note === "") {
                            return combo;
                        }
                        return (
                            <div key={field.key} className="flex flex-col gap-1 sm:col-span-2">
                                <ComboField
                                    label={t(`offer.customer.headerFields.${field.key}`)}
                                    value={draft.header.delivery_text_1}
                                    options={field.options(headerOptions)}
                                    onCommit={saveHeader(field.key)}
                                    chooseLabel={t("offer.customer.chooseOption")}
                                />
                                <p className="text-xs text-muted-foreground">
                                    {draft.header.delivery_text_auto ? t("offer.customer.deliveryPicked") : ""}
                                    {draft.header.delivery_text_note}
                                </p>
                            </div>
                        );
                    })}
                </div>
            </div>
        </section>
    );
};
