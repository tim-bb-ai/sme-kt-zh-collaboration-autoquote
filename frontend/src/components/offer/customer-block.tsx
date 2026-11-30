import type { FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { PanelLabel, TextField } from "@/components/offer/fields";
import type { DraftCustomer } from "@/services/quote-draft";
import type { QuoteWorkspace } from "@/hooks/useQuoteWorkspace";

// The customer of the quote as its own block (Tim, 30.11.2026: not small as in the mockup). The customer number is typed in by hand,
// everything else comes from the mail and can be changed.

// Ordered so that the long fields (company, salutation, street) get two of the four columns.
const FIELDS: { key: keyof DraftCustomer; wide?: boolean }[] = [
    { key: "company", wide: true },
    { key: "contact" },
    { key: "salutation", wide: true },
    { key: "email" },
    { key: "phone" },
    { key: "street", wide: true },
    { key: "postal_city", wide: true },
];

export const CustomerBlock: FunctionComponent<{ workspace: QuoteWorkspace }> = ({ workspace }) => {
    const { t } = useTranslation();
    const { draft } = workspace;
    if (draft === null) {
        return null;
    }
    const customer = draft.customer;
    const save = (key: keyof DraftCustomer) => (value: string) => void workspace.updateDraft({ customer: { [key]: value } });

    return (
        <section className="rounded-lg border border-border bg-white">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-2.5">
                <PanelLabel>{t("offer.customer.label")}</PanelLabel>
                {customer.number.trim() === "" && <span className="rounded bg-bb-gelb-50 px-2 py-0.5 text-xs">{t("offer.customer.numberMissing")}</span>}
            </div>
            <div className="grid gap-x-4 gap-y-3 px-5 py-4 sm:grid-cols-2 lg:grid-cols-4">
                <TextField
                    label={t("offer.customer.fields.number")}
                    value={customer.number}
                    placeholder={t("offer.customer.numberPlaceholder")}
                    onCommit={save("number")}
                    inputClassName={cn("font-semibold", customer.number.trim() === "" && "border-bb-gelb bg-bb-gelb-25")}
                />
                {FIELDS.map((field) => (
                    <TextField
                        key={field.key}
                        label={t(`offer.customer.fields.${field.key}`)}
                        value={customer[field.key]}
                        onCommit={save(field.key)}
                        className={field.wide === true ? "sm:col-span-2" : undefined}
                        inputClassName={field.key === "company" ? "font-semibold" : undefined}
                    />
                ))}
            </div>
        </section>
    );
};
