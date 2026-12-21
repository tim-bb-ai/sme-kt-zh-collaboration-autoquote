import { ApiClient } from "@/services/api";
import type { DownloadedFile } from "@/services/api";
import type {
    CalculationComponent,
    ComponentGroup,
    Extraction,
    LineCalculation,
    QuoteCalculation,
    QuoteLanguage,
    QuoteLineType,
    ReplyLanguage,
    SalesAnswer,
} from "@/services/extraction";

// The one-screen view (Ein-Screen-Ansicht): a run started from a customer mail, its editable quote draft and the shop search.

export const AttachmentCategories = {
    REQUEST: "request",
    PRODUCT: "product",
    LOGO: "logo",
    IRRELEVANT: "irrelevant",
} as const;

export type AttachmentCategory = (typeof AttachmentCategories)[keyof typeof AttachmentCategories];

// One sample as the sample store's template has the columns.
export interface SampleRow {
    supplier: string;
    quantity: string;
    link: string;
    colour: string;
    staff: string;
    reference: string;
    collector: string;
    immediate: string;
    express: string;
}

// How the sample store sends: collected with other samples, at once, or by express.
export const SampleShippings = ["collector", "immediate", "express"] as const;
export type SampleShipping = (typeof SampleShippings)[number];

// The order as it stands in the dialog, every field of the samples may be changed there (Tim, 21.12.2026).
export interface SampleOrderInput {
    filled: boolean;
    shipping: SampleShipping;
    rows: SampleRow[];
}

export interface SampleRequest {
    requested: boolean;
    reason: string;
    shipping: SampleShipping;
    shipping_reason: string;
    rows: SampleRow[];
    template_found: boolean;
}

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
    // Sizes of a textile in the usual order (XS, S, M, ...); empty for articles without sizes.
    sizes: string[];
    min_quantity: number | null;
    finishings: ShopFinishing[];
}

export interface ShopVariantInfo {
    sku: string;
    colour: string;
    supplier_article: string;
    order_number: string;
    customs_tariff: string;
    fixed_sales_price: boolean;
    discount_group: string;
}

export interface SupplierPriceTier {
    from_quantity: number;
    price: number;
}

export interface SupplierCost {
    label: string;
    price: number;
    // true: per piece (print price); false: once for the order (setup, cliché), spread over the quantity.
    per_piece: boolean;
    from_quantity: number;
    // Per carton: the number of cartons follows from the article's pieces_per_carton.
    per_carton: boolean;
    // false when the offer excludes the cost from its reseller discount (e.g. freight).
    discountable: boolean;
    // The offer names the cost as an option, an alternative or a charge by the hour.
    optional: boolean;
    // Whether the cost goes into the price (options only when the customer asked for them).
    counted: boolean;
    // A one-off cost for all articles of the offer together: counted with the first of them only.
    shared: boolean;
}

// An article read by the model from a supplier's page and screenshots or from a supplier's offer. Its prices are purchase prices (EK):
// shown only on the salesperson's screen, never in the PDF or the reply mail.
export interface Supplier {
    number: string;
    name: string;
    currency: string | null;
    currency_code: number | null;
}

export interface SupplierArticleData {
    supplier_name: string;
    supplier_number: string;
    article_number: string;
    name: string;
    description_lines: string[];
    colours: string[];
    // «Veredelung: …» in bb's form, empty without a print (older reads do not have it).
    finishing_text?: string;
    url: string;
    currency: string;
    price_tiers: SupplierPriceTier[];
    costs: SupplierCost[];
    min_quantity: number | null;
    // A price calculator's quantity and total (older reads do not have them).
    calculator_quantity?: number | null;
    calculator_total?: number | null;
    // Reseller discount of the offer on its prices (e.g. 29), the prices stay as shown.
    discount_percent: number;
    pieces_per_carton: number | null;
    // Shipping carton as the offer gives it (cm, kg) and the weight of one piece.
    carton_length_cm?: number | null;
    carton_width_cm?: number | null;
    carton_height_cm?: number | null;
    carton_weight_kg?: number | null;
    piece_weight_kg?: number | null;
    delivery_time: string;
    // Food: the P-Konfig then gets the customs row.
    food: boolean;
    customs_tariff: string;
    notes: string;
    source_files: string[];
}

// The prices as the supplier's document shows them, to compare with it (the handling above all).
export interface SourceCheckRow {
    label: string;
    // null for a one-off cost.
    price_per_piece: number | null;
    amount: number;
    handling: boolean;
}

export interface SourceCheck {
    currency: string;
    // The quantity of the amounts: the calculator's, else the position's.
    quantity: number;
    rows: SourceCheckRow[];
    total: number;
    // null when the document shows no total.
    document_total: number | null;
    matches: boolean | null;
    other_quantity: boolean;
    url: string;
    files: string[];
}

export interface SupplierArticleReadResult {
    articles: SupplierArticleData[];
    warnings: string[];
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
    // The article's page in the shop.
    shop_url: string;
}

// Values the P-Konfig tries out without saving.
export interface PositionConfigurationRequest {
    color?: string;
    size?: string;
    quantity?: number;
    finishing?: string;
    finishing_sides?: number;
    // The addition as it stands in the open P-Konfig; the finishing line is written into it.
    details?: string;
    // Rows changed or added in the open P-Konfig, not saved yet.
    component_edits?: CalculationComponent[];
}

// A cost article the P-Konfig offers to add as a row (transport, customs, other costs ...); "{article}" stands for the article number.
export interface PkonfigArticle {
    reference: string;
    label: string;
    group: ComponentGroup;
    flat: boolean;
    currency: string;
    purchase_price: number;
    factors: Record<string, number>;
    // Takes the LF of the position's article row instead of factors.LF.
    article_lf: boolean;
    // A factor of its own with the sales rate, as calculated handling rows have it.
    fixed_factor: boolean;
    note: string;
}

// The P-Konfig of a position; holds purchase prices, shown only on the salesperson's screen.
export interface PositionConfiguration {
    position: DraftPosition;
    calculation: LineCalculation | null;
    article: ShopArticleInfo | null;
    suggested_description: string;
    suggested_details: string;
    // The details after a change of the finishing, shown at once.
    finishing_details: string;
    // The supplier list's notes on the position's suppliers (Incoterms, delivery, ordering hints).
    supplier_notes: SupplierNote[];
    // null for articles without a supplier's document.
    source_check: SourceCheck | null;
}

export interface SupplierNote {
    number: string;
    name: string;
    memo: string;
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
    company_2: string;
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
    // Sizes of a textile, e.g. «20× M, 30× L»; the first one picks the shop variant.
    size: string;
    finishing: string;
    finishing_sides: number;
    formula_price: number | null;
    manual_price: number | null;
    image: string;
    note: string;
    // What the shop would not sell like this, e.g. below the minimum quantity of a print technique; shown as a warning.
    warning: string;
    closing: boolean;
    unit_price: number;
    total: number;
    // Set for the sources «URL + Screenshot» and «Lieferantenofferte».
    supplier_article: SupplierArticleData | null;
    // Rows of the P-Konfig changed or added by the salesperson.
    component_edits: CalculationComponent[];
    // «Nebenkosten ausweisen»: the article's one-off costs are left out of its P-Konfig and shown in a position of their own below it.
    ancillary_shown: boolean;
    // Set on that position of its own: the id of the article position whose one-off costs it shows.
    ancillary_for: string;
    // The EK the position of the one-off costs took from its article; while its row has it, it follows the article.
    ancillary_purchase: number | null;
    // The salesperson confirmed that a DB of 0 or below is meant; a new price or article asks again.
    margin_confirmed: boolean;
    // Marked done under «Zu prüfen»: the article text lacks mandatory lines, the position has no price.
    text_checked: boolean;
    price_checked: boolean;
    checked_hints: string[];
    // Ordered in several colours together: the price tier of the total counts. tier_quantity is that total, 0 while the position's own
    // quantity counts. Missing in drafts of a backend that does not know them yet.
    colours_together?: boolean;
    tier_quantity?: number;
}

// The header fields of the enventa offer (Kopfdaten): Liefertext 1 and 2, Zahlung, VK (Vertreter), ABW (Zuständig), Status and Lieferung.
export interface DraftHeader {
    delivery_text_1: string;
    delivery_text_2: string;
    payment_terms: string;
    sales_rep: string;
    handler: string;
    status: string;
    delivery_terms: string;
    // Liefertext 1 as the tool picked it from the shop's delivery time, and why; the pick follows the positions until one is chosen.
    delivery_text_auto: boolean;
    delivery_text_note: string;
}

// The choices of the header fields; bb's lists live only in the local data/kopfdaten.json.
export interface ErpHeaderOptions {
    delivery_texts_1: string[];
    delivery_texts_2: string[];
    payment_terms: string[];
    // Fallback names while the staff list has nobody in bb's areas Sales and Order Processing.
    staff: string[];
    // The choices of VK (Sales) and ABW (Order Processing) from bb's staff list.
    sales_reps: string[];
    // Everyone in the staff list; the VK has to be one of them. Empty without a list, no check then.
    people: string[];
    handlers: string[];
    // enventa's short signs of the people (Sachbearbeiter) to their names.
    staff_codes: Record<string, string>;
    // enventa's choices for the status of the offer and for Lieferung.
    statuses: string[];
    delivery_terms: string[];
}

// A shop article offered instead (ShopAlert): shop price for the customer's quantity, minimum quantity, stock text and shop link.
export interface ShopAlternative {
    product_reference: string;
    name: string;
    price: number | null;
    min_quantity: number | null;
    stock: string;
    link: string;
    reason: string;
}

// A shop article the customer cannot get as asked (below the minimum quantity, not enough in stock), shown once as a pop-up.
export interface ShopAlert {
    product_reference: string;
    title: string;
    quantity: number;
    reason: string;
    alternatives: ShopAlternative[];
}

export interface QuoteDraft {
    number: string;
    customer: DraftCustomer;
    customer_name: string;
    title: string;
    header: DraftHeader;
    scope_of_work: string;
    terms: string;
    language: QuoteLanguage;
    // Currency of the PDF; the draft calculates in CHF, EUR and GBP are converted with bb's quote rates for the PDF.
    currency: QuoteCurrency;
    positions: DraftPosition[];
    // Texts of the customer documents translated by the model, per language: German text to translated text.
    translations: Partial<Record<QuoteLanguage, Record<string, string>>>;
    review_items: ReviewItem[];
    // Missing in drafts of a backend that does not know the pop-up yet.
    shop_alerts?: ShopAlert[];
    // Handovers to enventa, oldest first.
    erp_handovers: HandoverRecord[];
    outdated: boolean;
    total: number;
    positions_without_price: string[];
}

// The texts of a quote in English, French or Italian: German text of the draft and its translation (checked and corrected by sales).
export interface TranslatedText {
    source: string;
    text: string;
}

export interface QuoteTranslation {
    language: QuoteLanguage;
    texts: TranslatedText[];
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
    // DB margin of the whole quote, as the total bar shows it; the minimum applies to it, not to single positions.
    total_margin_percent: number | null;
    low_margin: boolean;
    unknown_margin: HandoverPositionCheck[];
    // Positions without a price; the salesperson confirms them, they go over with price 0.
    without_price: HandoverPositionCheck[];
    min_margin_percent: number | null;
}

// What the salesperson saw in the handover check and confirms.
export interface HandoverConfirmation {
    confirm_low_margin: boolean;
    confirm_without_price: boolean;
}

export interface QuoteDraftUpdate {
    customer?: Partial<DraftCustomer>;
    header?: Partial<DraftHeader>;
    title?: string;
    scope_of_work?: string;
    terms?: string;
    language?: QuoteLanguage;
    currency?: QuoteCurrency;
}

export const QuoteCurrencies = ["CHF", "EUR", "GBP", "USD"] as const;
export type QuoteCurrency = (typeof QuoteCurrencies)[number];

export interface DraftPositionInput {
    source?: PositionSource;
    product_reference?: string | null;
    description?: string;
    details?: string;
    quantity?: number;
    unit?: string;
    color?: string;
    size?: string;
    finishing?: string;
    finishing_sides?: number;
    manual_price?: number | null;
    supplier_article?: SupplierArticleData | null;
    index?: number | null;
    review_item_id?: string | null;
}

export interface DraftPositionUpdate {
    // Another source with its article: shop or price list with product_reference, «URL + Screenshot» or «Lieferantenofferte» with
    // supplier_article.
    source?: PositionSource;
    supplier_article?: SupplierArticleData;
    size?: string;
    product_reference?: string | null;
    description?: string;
    details?: string;
    quantity?: number;
    unit?: string;
    color?: string;
    finishing?: string;
    finishing_sides?: number;
    component_edits?: CalculationComponent[];
    manual_price?: number;
    clear_manual_price?: boolean;
    margin_confirmed?: boolean;
    text_checked?: boolean;
    price_checked?: boolean;
    checked_hints?: string[];
    // Holds for every position of the same shop article.
    colours_together?: boolean;
}

// «Anweisung an das Tool»: what the instruction did. The draft is saved already; changes lists what changed, rejected what the tool does
// not do because it does not concern the positions.
export interface InstructionResult {
    draft: QuoteDraft;
    changes: string[];
    questions: string[];
    rejected: string[];
}

const EXTRACTIONS_PATH = "/extractions";
const SHOP_PATH = "/onlineshop";
const PRICE_LISTS_PATH = "/price-lists";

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

    // Missing details answered by the salesperson; the run goes on as with an answer of the customer.
    answerMissing(extractionId: string, answers: SalesAnswer[]): Promise<Extraction> {
        return this.post<Extraction>(`${EXTRACTIONS_PATH}/${extractionId}/sales-answers`, { answers });
    }

    updateAttachment(extractionId: string, attachmentId: string, category: AttachmentCategory): Promise<Extraction> {
        return this.patch<Extraction>(`${EXTRACTIONS_PATH}/${extractionId}/attachments/${attachmentId}`, { category });
    }

    attachmentUrl(extractionId: string, attachmentId: string): string {
        return `/api/v1${EXTRACTIONS_PATH}/${extractionId}/attachments/${attachmentId}`;
    }

    // The screenshot or offer a supplier article was read from.
    supplierFileUrl(extractionId: string, fileName: string): string {
        return `/api/v1${EXTRACTIONS_PATH}/${extractionId}/supplier-articles/files/${encodeURIComponent(fileName)}`;
    }

    getFollowUpEml(extractionId: string): Promise<DownloadedFile> {
        return this.getFile(`${EXTRACTIONS_PATH}/${extractionId}/follow-up.eml`);
    }

    // The project for layout proposals as a JSON file: the instruction to the AI assistant and the fields of the CRM (Tim, 15.12.2026).
    getLayoutProject(extractionId: string): Promise<DownloadedFile> {
        return this.getFile(`${EXTRACTIONS_PATH}/${extractionId}/layout-project.json`);
    }

    // Whether the customer asks for samples, with the rows the sample order would get (Tim, 14.12.2026).
    getSampleRequest(extractionId: string): Promise<SampleRequest> {
        return this.get<SampleRequest>(`${EXTRACTIONS_PATH}/${extractionId}/sample-request`);
    }

    // The sample order to the sample store as an Outlook draft: filled with the quote's articles, or the empty template.
    createSampleOrderEml(extractionId: string, order: SampleOrderInput): Promise<DownloadedFile> {
        return this.postForFile(`${EXTRACTIONS_PATH}/${extractionId}/sample-order.eml`, order);
    }

    // The same order as a mailto link that opens a new mail; "" when there are too many samples for a link.
    createSampleOrderLink(extractionId: string, order: SampleOrderInput): Promise<{ url: string }> {
        return this.post<{ url: string }>(`${EXTRACTIONS_PATH}/${extractionId}/sample-order-link`, order);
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

    // Translates what is still missing (model call), so it can take a few seconds.
    getTranslation(extractionId: string): Promise<QuoteTranslation> {
        return this.get<QuoteTranslation>(`${draftPath(extractionId)}/translation`);
    }

    setTranslation(extractionId: string, text: TranslatedText): Promise<QuoteTranslation> {
        return this.put<QuoteTranslation>(`${draftPath(extractionId)}/translation`, text);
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

    showAncillary(extractionId: string, positionId: string): Promise<QuoteDraft> {
        return this.post<QuoteDraft>(`${draftPath(extractionId)}/positions/${positionId}/ancillary`);
    }

    deletePosition(extractionId: string, positionId: string): Promise<QuoteDraft> {
        return this.delete<QuoteDraft>(`${draftPath(extractionId)}/positions/${positionId}`);
    }

    // Reads the instruction with the model and does it at once, so it can take a few seconds.
    runInstruction(extractionId: string, text: string): Promise<InstructionResult> {
        return this.post<InstructionResult>(`${draftPath(extractionId)}/instruction`, { text });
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

    searchPriceLists(query: string, quantity: number, limit = 10): Promise<ShopSearchResult[]> {
        const params = new URLSearchParams({ q: query, quantity: String(quantity), limit: String(limit) });
        return this.get<ShopSearchResult[]>(`${PRICE_LISTS_PATH}/search?${params.toString()}`);
    }

    // A supplier from bb's supplier list (name, currency bb buys in); null when the number is not in the list.
    async getSupplier(supplierNumber: string): Promise<Supplier | null> {
        try {
            return await this.get<Supplier>(`/suppliers/${encodeURIComponent(supplierNumber)}`);
        } catch {
            return null;
        }
    }

    readSupplierFromUrl(extractionId: string, url: string, supplierNumber: string, files: File[]): Promise<SupplierArticleReadResult> {
        const formData = new FormData();
        formData.append("url", url);
        formData.append("supplier_number", supplierNumber);
        files.forEach((file) => formData.append("files", file));
        return this.postForm<SupplierArticleReadResult>(`${EXTRACTIONS_PATH}/${extractionId}/supplier-articles/from-url`, formData);
    }

    // An attachment of the run's mails or an uploaded file.
    readSupplierFromOffer(extractionId: string, supplierNumber: string, source: { attachmentId: string } | { file: File }): Promise<SupplierArticleReadResult> {
        const formData = new FormData();
        formData.append("supplier_number", supplierNumber);
        if ("file" in source) {
            formData.append("file", source.file);
        } else {
            formData.append("attachment_id", source.attachmentId);
        }
        return this.postForm<SupplierArticleReadResult>(`${EXTRACTIONS_PATH}/${extractionId}/supplier-articles/from-offer`, formData);
    }

    configurePosition(extractionId: string, positionId: string, request: PositionConfigurationRequest): Promise<PositionConfiguration> {
        return this.post<PositionConfiguration>(`${draftPath(extractionId)}/positions/${positionId}/configuration`, request);
    }

    checkHandover(extractionId: string): Promise<HandoverCheck> {
        return this.get<HandoverCheck>(`${draftPath(extractionId)}/erp-handover/check`);
    }

    handOver(extractionId: string, confirm: HandoverConfirmation): Promise<QuoteDraft> {
        return this.post<QuoteDraft>(`${draftPath(extractionId)}/erp-handover`, confirm);
    }

    getHeaderOptions(): Promise<ErpHeaderOptions> {
        return this.get<ErpHeaderOptions>("/quote-header-options");
    }

    getPkonfigArticles(): Promise<PkonfigArticle[]> {
        return this.get<{ articles: PkonfigArticle[] }>("/pkonfig-articles").then((result) => result.articles);
    }

    getArticleOptions(productReference: string): Promise<ShopArticleOptions> {
        return this.get<ShopArticleOptions>(`${SHOP_PATH}/articles/${encodeURIComponent(productReference)}/options`);
    }
}

export const quoteDraftService = new QuoteDraftService();
