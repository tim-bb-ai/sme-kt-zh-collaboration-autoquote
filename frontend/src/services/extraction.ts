import { ApiClient } from "@/services/api";
import type { DownloadedFile } from "@/services/api";
import type { DocumentCategory } from "@/services/document-index";
import type { ExtractionField } from "@/services/extraction-configuration";
import type { QuoteDraft, ReceivedMail } from "@/services/quote-draft";

export const FieldStatuses = {
    FOUND: "FOUND",
    ASSUMED: "ASSUMED",
    PARTIAL: "PARTIAL",
    MISSING: "MISSING",
} as const;

export type FieldStatus = (typeof FieldStatuses)[keyof typeof FieldStatuses];

export const ReplyLanguages = {
    SAME_AS_MESSAGE: "same_as_message",
    ENGLISH: "en",
    FRENCH: "fr",
    GERMAN: "de",
    ITALIAN: "it",
} as const;

export type ReplyLanguage = (typeof ReplyLanguages)[keyof typeof ReplyLanguages];

export const FollowUpTypes = {
    MISSING_INFORMATION: "missing_information",
    QUOTE: "quote",
} as const;

export type FollowUpType = (typeof FollowUpTypes)[keyof typeof FollowUpTypes];

export interface ExtractionInput {
    message: string;
    reply_language: ReplyLanguage;
}

export interface ExtractedField {
    key: ExtractionField["key"];
    label: string;
    is_required: boolean;
    value: string | number | boolean | null;
    status: FieldStatus;
    evidence: string | null;
}

export interface FollowUp {
    type: FollowUpType;
    missing_field_keys: ExtractionField["key"][];
    email: string;
}

export const QuoteLineTypes = {
    PRODUCT: "product",
    EXTRA: "extra",
} as const;

export type QuoteLineType = (typeof QuoteLineTypes)[keyof typeof QuoteLineTypes];

export interface SimilarDocument {
    file_name: string;
    category: DocumentCategory;
    summary: string;
    similarity: number;
}

export interface QuoteLine {
    type: QuoteLineType;
    product_reference: string | null;
    description: string;
    quantity: number;
    unit: string;
    unit_price: number;
    total: number;
}

export const QuoteLanguages = {
    ENGLISH: "en",
    FRENCH: "fr",
    GERMAN: "de",
    ITALIAN: "it",
} as const;

export type QuoteLanguage = (typeof QuoteLanguages)[keyof typeof QuoteLanguages];

export interface Quote {
    customer: string;
    title: string;
    scope_of_work: string;
    terms: string;
    lines: QuoteLine[];
    total: number;
    language: QuoteLanguage;
}

export interface QuoteAdjustmentInput {
    feedback: string;
}

export interface QuoteAdjustment extends QuoteAdjustmentInput {
    quote: Quote;
    follow_up: FollowUp;
    create_timestamp: number;
}

export interface SalesAnswer {
    key: string;
    label: string;
    value: string;
}

// The top-level quote and follow-up are those of the first run; each adjustment keeps the ones it produced.
export interface Extraction extends ExtractionInput {
    id: string;
    fields: ExtractedField[];
    similar_documents: SimilarDocument[];
    quote: Quote | null;
    follow_up: FollowUp;
    adjustments: QuoteAdjustment[];
    // Started as an empty quote, without a request (Tim, 24.12.2026).
    started_empty?: boolean;
    // The customer mails of a run started from a mail (see services/quote-draft.ts); empty for pasted text.
    mails?: ReceivedMail[];
    // Missing details the salesperson answered himself (e.g. after a call to the customer).
    sales_answers?: SalesAnswer[];
    draft?: QuoteDraft | null;
    create_timestamp: number;
    update_timestamp: number;
}

export const ComponentGroups = {
    ARTICLE: "article",
    FINISHING: "finishing",
    ANCILLARY: "ancillary",
    CUSTOMS: "customs",
    TRANSPORT: "transport",
} as const;
export type ComponentGroup = (typeof ComponentGroups)[keyof typeof ComponentGroups];

// Bottom-up calculation of a quote line (purchase price, factors, discount, margin), as in the ERP product configurator. Amounts in CHF per unit.
export interface CalculationComponent {
    position: number;
    reference: string;
    label: string;
    group: ComponentGroup;
    supplier: string;
    supplier_name: string;
    list_price: number | null;
    supplier_discount_percent: number;
    flat: boolean;
    factors: Record<string, number>;
    discount_percent: number;
    purchase_price: number;
    // Given sales price (e.g. the shop's tier price) instead of purchase price × factors; per unit, or for the order when flat.
    sales_price: number | null;
    purchase_currency: string;
    purchase_price_in_currency: number | null;
    exchange_rate: number | null;
    // The rate of the sales price when it is not the purchase rate (quote rate); null: the purchase rate.
    sales_exchange_rate: number | null;
    source: string;
    note: string;
    // Pieces of the component per quoted piece (Menge, mostly 1).
    quantity: number;
    // «VK fix»: the sales price stays as given, the factors only show the calculation.
    fixed_price: boolean;
    // A factor of its own with the sales rate (handling rows): VP brutto = EK × sales_exchange_rate × LF, the cost price keeps the purchase rate.
    fixed_factor: boolean;
    // "<group>|<reference>" for calculated rows, an own id for rows added in the P-Konfig.
    key: string;
    // Changed or added in the P-Konfig.
    edited: boolean;
    manual: boolean;
    purchase_price_per_unit: number;
    // Purchase price per unit in CHF; the cost price (Einstand) is their sum.
    cost_price_per_unit: number;
    gross_price_per_unit: number;
    sales_price_per_unit: number;
}

export interface LineCalculation {
    product_reference: string | null;
    description: string;
    quantity: number;
    quoted_price: number;
    has_data: boolean;
    note: string;
    components: CalculationComponent[];
    cost_price: number | null;
    calculated_price: number | null;
    calculated_margin: number | null;
    calculated_margin_percent: number | null;
    quoted_margin: number | null;
    quoted_margin_percent: number | null;
    // The Memo field of the P-Konfig, filled live by the local extensions (e.g. the CO2 of the calculation).
    memo: string;
    // Points to check for this calculation (local extensions), shown under «Zu prüfen» until marked done.
    checks: string[];
    // Stock and delivery date of a shop article as the shop shows them today.
    shop_info: string;
}

export interface QuoteCalculation {
    lines: LineCalculation[];
}

const EXTRACTIONS_PATH = "/extractions";
class ExtractionService extends ApiClient {
    createExtraction(extractionInput: ExtractionInput): Promise<Extraction> {
        return this.post<Extraction>(EXTRACTIONS_PATH, extractionInput);
    }

    adjustQuote(extractionId: Extraction["id"], adjustmentInput: QuoteAdjustmentInput): Promise<Extraction> {
        return this.post<Extraction>(`${EXTRACTIONS_PATH}/${extractionId}/quote-adjustments`, adjustmentInput);
    }

    getQuotePdf(extractionId: Extraction["id"]): Promise<DownloadedFile> {
        return this.getFile(`${EXTRACTIONS_PATH}/${extractionId}/quote.pdf`);
    }

    getQuoteCalculation(extractionId: Extraction["id"]): Promise<QuoteCalculation> {
        return this.get<QuoteCalculation>(`${EXTRACTIONS_PATH}/${extractionId}/quote-calculation`);
    }
}

export const extractionService = new ExtractionService();
