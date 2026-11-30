import { ApiClient } from "@/services/api";
import type { DownloadedFile } from "@/services/api";
import type { Extraction, LineCalculation, QuoteCalculation, QuoteLanguage, QuoteLineType, ReplyLanguage } from "@/services/extraction";

// The one-screen view (Ein-Screen-Ansicht): a run started from a customer mail, its editable quote draft and the shop search.

export const AttachmentCategories = {
    REQUEST: "request",
    PRODUCT: "product",
    LOGO: "logo",
    IRRELEVANT: "irrelevant",
} as const;

export type AttachmentCategory = (typeof AttachmentCategories)[keyof typeof AttachmentCategories];

export interface ReceivedAttachment {
    id: string;
    file_name: string;
    content_type: string;
    size: number;
    inline: boolean;
    category: AttachmentCategory;
    category_source: "rule" | "model" | "salesperson";
    reason: string;
    has_text: boolean;
}

export interface ReceivedMail {
    id: string;
    file_name: string;
    subject: string;
    sender_name: string;
    sender_email: string;
    sent_at: string;
    body: string;
    attachments: ReceivedAttachment[];
    create_timestamp: number;
}

export const PositionSources = {
    SHOP: "shop",
    CATALOGUE: "catalogue",
    URL: "url",
    SUPPLIER_OFFER: "supplier_offer",
    MANUAL: "manual",
} as const;

export type PositionSource = (typeof PositionSources)[keyof typeof PositionSources];

export const ReviewKinds = {
    MISSING_PRODUCT: "missing_product",
    QUESTION_FOR_SALES: "question_for_sales",
    CUSTOMER_QUESTION: "customer_question",
    NEW_MAIL: "new_mail",
} as const;

export type ReviewKind = (typeof ReviewKinds)[keyof typeof ReviewKinds];

export interface ShopSearchResult {
    product_reference: string;
    name: string;
    categories: string[];
    colours: string[];
    min_quantity: number | null;
    price: number | null;
    reason: string;
}

export interface ShopFinishing {
    code: string;
    label: string;
    places: string[];
}

export interface ShopArticleOptions {
    product_reference: string;
    name: string;
    colours: string[];
    min_quantity: number | null;
    finishings: ShopFinishing[];
}

export interface ShopVariantInfo {
    sku: string;
    colour: string;
    supplier_article: string;
    order_number: string;
    customs_tariff: string;
}

// Master data of a shop article for the P-Konfig.
export interface ShopArticleInfo {
    product_reference: string;
    name: string;
    supplier: string;
    supplier_name: string;
    categories: string[];
    family: string;
    origin: string;
    customs_tariff: string;
    supplier_note: string;
    article_note: string;
    min_quantity: number | null;
    variants: ShopVariantInfo[];
    selected_variant: string;
}

// Values the P-Konfig tries out without saving.
export interface PositionConfigurationRequest {
    color?: string;
    quantity?: number;
    finishing?: string;
    finishing_sides?: number;
}

// The P-Konfig of a position; holds purchase prices, shown only on the salesperson's screen.
export interface PositionConfiguration {
    position: DraftPosition;
    calculation: LineCalculation | null;
    article: ShopArticleInfo | null;
    suggested_description: string;
    suggested_details: string;
}

export interface ReviewItem {
    id: string;
    kind: ReviewKind;
    text: string;
    quantity: number;
    suggestions: ShopSearchResult[];
    resolved: boolean;
}

export interface DraftCustomer {
    number: string;
    company: string;
    contact: string;
    salutation: string;
    street: string;
    postal_city: string;
    email: string;
    phone: string;
}

export interface DraftPosition {
    id: string;
    source: PositionSource;
    type: QuoteLineType;
    product_reference: string | null;
    description: string;
    details: string;
    quantity: number;
    unit: string;
    color: string;
    finishing: string;
    finishing_sides: number;
    formula_price: number | null;
    manual_price: number | null;
    image: string;
    note: string;
    closing: boolean;
    unit_price: number;
    total: number;
}

export interface QuoteDraft {
    number: string;
    customer: DraftCustomer;
    customer_name: string;
    title: string;
    scope_of_work: string;
    terms: string;
    language: QuoteLanguage;
    positions: DraftPosition[];
    // Texts of the customer documents translated by the model, per language: German text to translated text.
    translations: Partial<Record<QuoteLanguage, Record<string, string>>>;
    review_items: ReviewItem[];
    // Handovers to enventa, oldest first.
    erp_handovers: HandoverRecord[];
    outdated: boolean;
    total: number;
    positions_without_price: string[];
}

export interface HandoverRecord {
    created_at: string;
    folder: string;
    quote_number: string;
    total: number;
    low_margin_confirmed: string[];
}

export interface HandoverPositionCheck {
    position_id: string;
    line_number: number;
    product_reference: string | null;
    title: string;
    unit_price: number;
    margin_percent: number | null;
}

// What "Ins enventa übernehmen" checks first: blocking reasons (in German), positions below the minimum margin, unknown margins.
export interface HandoverCheck {
    blocking: string[];
    low_margin: HandoverPositionCheck[];
    unknown_margin: HandoverPositionCheck[];
    min_margin_percent: number;
}

export interface QuoteDraftUpdate {
    customer?: Partial<DraftCustomer>;
    title?: string;
    scope_of_work?: string;
    terms?: string;
    language?: QuoteLanguage;
}

export interface DraftPositionInput {
    source?: PositionSource;
    product_reference?: string | null;
    description?: string;
    details?: string;
    quantity?: number;
    unit?: string;
    color?: string;
    finishing?: string;
    finishing_sides?: number;
    manual_price?: number | null;
    index?: number | null;
    review_item_id?: string | null;
}

export interface DraftPositionUpdate {
    product_reference?: string | null;
    description?: string;
    details?: string;
    quantity?: number;
    unit?: string;
    color?: string;
    finishing?: string;
    finishing_sides?: number;
    manual_price?: number;
    clear_manual_price?: boolean;
}

const EXTRACTIONS_PATH = "/extractions";
const SHOP_PATH = "/onlineshop";

const draftPath = (extractionId: string): string => `${EXTRACTIONS_PATH}/${extractionId}/draft`;

class QuoteDraftService extends ApiClient {
    getExtraction(extractionId: string): Promise<Extraction> {
        return this.get<Extraction>(`${EXTRACTIONS_PATH}/${extractionId}`);
    }

    createFromMail(file: File, replyLanguage: ReplyLanguage): Promise<Extraction> {
        const formData = new FormData();
        formData.append("file", file);
        formData.append("reply_language", replyLanguage);
        return this.postForm<Extraction>(`${EXTRACTIONS_PATH}/from-mail`, formData);
    }

    addMail(extractionId: string, file: File): Promise<Extraction> {
        const formData = new FormData();
        formData.append("file", file);
        return this.postForm<Extraction>(`${EXTRACTIONS_PATH}/${extractionId}/mails`, formData);
    }

    reextract(extractionId: string): Promise<Extraction> {
        return this.post<Extraction>(`${EXTRACTIONS_PATH}/${extractionId}/reextract`);
    }

    updateAttachment(extractionId: string, attachmentId: string, category: AttachmentCategory): Promise<Extraction> {
        return this.patch<Extraction>(`${EXTRACTIONS_PATH}/${extractionId}/attachments/${attachmentId}`, { category });
    }

    attachmentUrl(extractionId: string, attachmentId: string): string {
        return `/api/v1${EXTRACTIONS_PATH}/${extractionId}/attachments/${attachmentId}`;
    }

    getFollowUpEml(extractionId: string): Promise<DownloadedFile> {
        return this.getFile(`${EXTRACTIONS_PATH}/${extractionId}/follow-up.eml`);
    }

    getQuotePdf(extractionId: string): Promise<DownloadedFile> {
        return this.getFile(`${EXTRACTIONS_PATH}/${extractionId}/quote.pdf`);
    }

    getCalculation(extractionId: string): Promise<QuoteCalculation> {
        return this.get<QuoteCalculation>(`${EXTRACTIONS_PATH}/${extractionId}/quote-calculation`);
    }

    getDraft(extractionId: string): Promise<QuoteDraft> {
        return this.get<QuoteDraft>(draftPath(extractionId));
    }

    updateDraft(extractionId: string, update: QuoteDraftUpdate): Promise<QuoteDraft> {
        return this.patch<QuoteDraft>(draftPath(extractionId), update);
    }

    resetDraft(extractionId: string): Promise<QuoteDraft> {
        return this.post<QuoteDraft>(`${draftPath(extractionId)}/reset`);
    }

    addPosition(extractionId: string, input: DraftPositionInput): Promise<QuoteDraft> {
        return this.post<QuoteDraft>(`${draftPath(extractionId)}/positions`, input);
    }

    updatePosition(extractionId: string, positionId: string, update: DraftPositionUpdate): Promise<QuoteDraft> {
        return this.patch<QuoteDraft>(`${draftPath(extractionId)}/positions/${positionId}`, update);
    }

    deletePosition(extractionId: string, positionId: string): Promise<QuoteDraft> {
        return this.delete<QuoteDraft>(`${draftPath(extractionId)}/positions/${positionId}`);
    }

    orderPositions(extractionId: string, positionIds: string[]): Promise<QuoteDraft> {
        return this.put<QuoteDraft>(`${draftPath(extractionId)}/positions/order`, { position_ids: positionIds });
    }

    updateReviewItem(extractionId: string, itemId: string, resolved: boolean): Promise<QuoteDraft> {
        return this.patch<QuoteDraft>(`${draftPath(extractionId)}/review-items/${itemId}`, { resolved });
    }

    searchShop(query: string, quantity: number, limit = 10): Promise<ShopSearchResult[]> {
        const params = new URLSearchParams({ q: query, quantity: String(quantity), limit: String(limit) });
        return this.get<ShopSearchResult[]>(`${SHOP_PATH}/search?${params.toString()}`);
    }

    configurePosition(extractionId: string, positionId: string, request: PositionConfigurationRequest): Promise<PositionConfiguration> {
        return this.post<PositionConfiguration>(`${draftPath(extractionId)}/positions/${positionId}/configuration`, request);
    }

    checkHandover(extractionId: string): Promise<HandoverCheck> {
        return this.get<HandoverCheck>(`${draftPath(extractionId)}/erp-handover/check`);
    }

    handOver(extractionId: string, confirmLowMargin: boolean): Promise<QuoteDraft> {
        return this.post<QuoteDraft>(`${draftPath(extractionId)}/erp-handover`, { confirm_low_margin: confirmLowMargin });
    }

    getArticleOptions(productReference: string): Promise<ShopArticleOptions> {
        return this.get<ShopArticleOptions>(`${SHOP_PATH}/articles/${encodeURIComponent(productReference)}/options`);
    }
}

export const quoteDraftService = new QuoteDraftService();
