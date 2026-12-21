import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, ClipboardEvent, DragEvent, FormEvent, FunctionComponent } from "react";
import { useTranslation } from "react-i18next";
import { FileText, ImagePlus, LoaderCircle, Search, X } from "lucide-react";
import { cn } from "cn";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ActionButton, formatChf, formatQuantity } from "@/components/offer/fields";
import { PositionSources, quoteDraftService } from "@/services/quote-draft";
import type { ReceivedMail, ShopSearchResult, Supplier, SupplierArticleData, SupplierArticleReadResult } from "@/services/quote-draft";

const RESULT_LIMIT = 12;
const MAX_SCREENSHOTS = 8;
// Purchase prices often have more than two decimals (e.g. 0.345 per piece).
const PURCHASE_FORMAT = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 4 });
const formatPurchase = (price: number): string => PURCHASE_FORMAT.format(price);

// The three parts a position can take its article from (Tim, 01.12.2026): an online shop article, an article from a supplier price
// list, or a new article read from a supplier's page with screenshots or from a supplier's offer (or, when adding, a free position).
export const SourceTabKeys = { SHOP: "shop", CATALOGUE: "catalogue", NEW: "new" } as const;
export type SourceTab = (typeof SourceTabKeys)[keyof typeof SourceTabKeys];
// The price lists are no source for now (Tim, 21.12.2026); an older position may still come from one.
const SOURCE_TABS: SourceTab[] = [SourceTabKeys.SHOP, SourceTabKeys.NEW];
const NewModes = { URL: PositionSources.URL, OFFER: PositionSources.SUPPLIER_OFFER, FREE: "free" } as const;
type NewMode = (typeof NewModes)[keyof typeof NewModes];
type SearchSource = typeof PositionSources.SHOP | typeof PositionSources.CATALOGUE;
type SupplierSource = typeof PositionSources.URL | typeof PositionSources.SUPPLIER_OFFER;

// The tab of a position's source; a free position (manual) has none.
export const tabOfSource = (source: string): SourceTab | null => {
    if (source === PositionSources.SHOP) {
        return SourceTabKeys.SHOP;
    }
    if (source === PositionSources.CATALOGUE) {
        return SourceTabKeys.CATALOGUE;
    }
    return source === PositionSources.URL || source === PositionSources.SUPPLIER_OFFER ? SourceTabKeys.NEW : null;
};

interface Props {
    title: string;
    extractionId: string;
    mails: ReceivedMail[];
    initialTab: SourceTab;
    // The position's own source, to open «Artikel neu erfassen» on the way the article was read (URL or offer).
    currentSource?: string;
    initialQuery?: string;
    initialQuantity: number;
    // A free position without an article; left out where only an article fits (e.g. changing the article of a position).
    onPickFree?: () => void;
    onPickArticle: (source: SearchSource, result: ShopSearchResult, quantity: number) => void;
    onPickSupplierArticle: (source: SupplierSource, article: SupplierArticleData) => void;
    onClose: () => void;
}

// Where a position takes its article from. Each tab can be opened at any time; the chosen article replaces the one of the position.
export const SourceDialog: FunctionComponent<Props> = (props) => {
    const { t } = useTranslation();
    const [tab, setTab] = useState<SourceTab>(props.initialTab);
    const [newMode, setNewMode] = useState<NewMode>(props.currentSource === PositionSources.SUPPLIER_OFFER ? NewModes.OFFER : NewModes.URL);
    const [query, setQuery] = useState(props.initialQuery ?? "");
    const [quantity, setQuantity] = useState(String(props.initialQuantity));
    const [supplierNumber, setSupplierNumber] = useState("");
    const newModes: NewMode[] = props.onPickFree !== undefined ? [NewModes.URL, NewModes.OFFER, NewModes.FREE] : [NewModes.URL, NewModes.OFFER];

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && props.onClose()}>
            <DialogContent className="flex max-h-[88vh] flex-col gap-4 sm:max-w-[780px]">
                <DialogTitle>{props.title}</DialogTitle>
                <SourceTabs active={tab} onSelect={setTab} />
                {(tab === SourceTabKeys.SHOP || tab === SourceTabKeys.CATALOGUE) && (
                    <SearchPane
                        key={tab}
                        source={tab}
                        query={query}
                        onQueryChange={setQuery}
                        quantity={quantity}
                        onQuantityChange={setQuantity}
                        onPick={(result, pickedQuantity) => props.onPickArticle(tab, result, pickedQuantity)}
                    />
                )}
                {tab === SourceTabKeys.NEW && (
                    <>
                        <div className="flex flex-col gap-1.5">
                            <span className="text-xs text-muted-foreground">{t("offer.source.newHow")}</span>
                            <div className="flex flex-wrap gap-1.5" role="group" aria-label={t("offer.source.newHow")}>
                                {newModes.map((mode) => (
                                    <button
                                        key={mode}
                                        type="button"
                                        aria-pressed={mode === newMode}
                                        onClick={() => setNewMode(mode)}
                                        className={cn(
                                            "cursor-pointer rounded-md border px-3 py-1 text-sm",
                                            mode === newMode ? "border-ink font-semibold text-ink" : "border-border text-muted-foreground hover:border-ink hover:text-ink",
                                        )}
                                    >
                                        {t(`offer.source.newModes.${mode}`)}
                                    </button>
                                ))}
                            </div>
                        </div>
                        {newMode === NewModes.URL && (
                            <UrlPane
                                extractionId={props.extractionId}
                                supplierNumber={supplierNumber}
                                onSupplierNumberChange={setSupplierNumber}
                                onPick={(article) => props.onPickSupplierArticle(PositionSources.URL, article)}
                            />
                        )}
                        {newMode === NewModes.OFFER && (
                            <OfferPane
                                extractionId={props.extractionId}
                                mails={props.mails}
                                supplierNumber={supplierNumber}
                                onSupplierNumberChange={setSupplierNumber}
                                onPick={(article) => props.onPickSupplierArticle(PositionSources.SUPPLIER_OFFER, article)}
                            />
                        )}
                        {newMode === NewModes.FREE && props.onPickFree !== undefined && (
                            <div className="flex flex-wrap items-center justify-between gap-3">
                                <DialogDescription>{t("offer.search.freeHint")}</DialogDescription>
                                <ActionButton variant="primary" onClick={props.onPickFree}>
                                    {t("offer.search.free")}
                                </ActionButton>
                            </div>
                        )}
                    </>
                )}
            </DialogContent>
        </Dialog>
    );
};

// The segmented switch of the three parts; also used on the position card.
export const SourceTabs: FunctionComponent<{ active: SourceTab | null; onSelect: (tab: SourceTab) => void; compact?: boolean }> = ({ active, onSelect, compact }) => {
    const { t } = useTranslation();
    return (
        <div
            role="group"
            aria-label={t("offer.positions.sourceLabel")}
            className={cn("flex flex-wrap rounded-md border border-input bg-white p-0.5", compact ? "text-xs" : "text-sm")}
        >
            {SOURCE_TABS.map((tab) => {
                const isActive = tab === active;
                return (
                    <button
                        key={tab}
                        type="button"
                        aria-pressed={isActive}
                        title={t("offer.positions.sourceSwitch", { source: t(`offer.source.tabs.${tab}`) })}
                        onClick={() => onSelect(tab)}
                        className={cn(
                            "cursor-pointer rounded whitespace-nowrap",
                            compact ? "px-2 py-0.5" : "px-3 py-1",
                            isActive ? "bg-ink font-semibold text-white" : "text-muted-foreground hover:bg-surface hover:text-ink",
                        )}
                    >
                        {t(`offer.source.tabs.${tab}`)}
                    </button>
                );
            })}
        </div>
    );
};

const errorText = (error: unknown): string => (error instanceof Error ? error.message : String(error));

const parseQuantity = (value: string): number => Math.max(Number(value.replace(",", ".")) || 0, 0);

interface SearchPaneProps {
    source: SearchSource;
    query: string;
    onQueryChange: (query: string) => void;
    quantity: string;
    onQuantityChange: (quantity: string) => void;
    onPick: (result: ShopSearchResult, quantity: number) => void;
}

// Search in the online shop or the price lists by words or article number, with the price for the quantity (without finishing).
const SearchPane: FunctionComponent<SearchPaneProps> = ({ source, query, onQueryChange, quantity, onQuantityChange, onPick }) => {
    const { t } = useTranslation();
    const [results, setResults] = useState<ShopSearchResult[] | null>(null);
    const [isSearching, setIsSearching] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const quantityNumber = parseQuantity(quantity);
    const isShop = source === PositionSources.SHOP;

    const search = async () => {
        if (query.trim() === "") {
            return;
        }
        setIsSearching(true);
        setError(null);
        try {
            const find = isShop ? quoteDraftService.searchShop.bind(quoteDraftService) : quoteDraftService.searchPriceLists.bind(quoteDraftService);
            setResults(await find(query.trim(), quantityNumber, RESULT_LIMIT));
        } catch (searchError) {
            setError(errorText(searchError));
        } finally {
            setIsSearching(false);
        }
    };

    useEffect(() => {
        void search();
        // Searches once when the tab opens with a text; later searches run from the form.
    }, []);

    const onSubmit = (event: FormEvent) => {
        event.preventDefault();
        void search();
    };

    return (
        <>
            <DialogDescription>{isShop ? t("offer.search.description") : t("offer.source.catalogueDescription")}</DialogDescription>
            <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-2">
                <label className="flex min-w-[14rem] flex-1 flex-col gap-1">
                    <span className="text-xs text-muted-foreground">{t("offer.search.query")}</span>
                    <input
                        autoFocus
                        value={query}
                        onChange={(event) => onQueryChange(event.target.value)}
                        placeholder={isShop ? t("offer.search.queryPlaceholder") : t("offer.source.catalogueQueryPlaceholder")}
                        className="rounded-md border border-input px-2.5 py-1.5 text-sm outline-none focus:border-ink"
                    />
                </label>
                <label className="flex w-24 flex-col gap-1">
                    <span className="text-xs text-muted-foreground">{t("offer.search.quantity")}</span>
                    <input
                        inputMode="decimal"
                        value={quantity}
                        onChange={(event) => onQuantityChange(event.target.value)}
                        className="rounded-md border border-input px-2.5 py-1.5 text-right text-sm outline-none focus:border-ink"
                    />
                </label>
                <ActionButton type="submit" variant="primary" disabled={isSearching || query.trim() === ""}>
                    {isSearching ? <LoaderCircle className="animate-spin" /> : <Search />}
                    {t("offer.search.search")}
                </ActionButton>
            </form>
            {error !== null && <p className="text-sm text-destructive">{error}</p>}
            <div className="-mx-1 flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto px-1">
                {results !== null && results.length === 0 && (
                    <p className="text-sm text-muted-foreground">{isShop ? t("offer.search.noResults") : t("offer.source.catalogueNoResults")}</p>
                )}
                {results?.map((result) => {
                    const belowMinimum = result.min_quantity !== null && quantityNumber > 0 && quantityNumber < result.min_quantity;
                    return (
                        <button
                            key={result.product_reference}
                            type="button"
                            onClick={() => onPick(result, quantityNumber > 0 ? quantityNumber : (result.min_quantity ?? 1))}
                            className="flex cursor-pointer items-start gap-3 rounded-md border border-border px-3 py-2 text-left hover:border-ink"
                        >
                            <span className="min-w-0 flex-1">
                                <span className="block text-sm font-medium">{result.name}</span>
                                <span className="block text-xs text-muted-foreground">
                                    {result.product_reference}
                                    {result.categories.length > 0 && ` · ${result.categories.slice(0, 2).join(", ")}`}
                                    {result.colours.length > 0 && ` · ${t("offer.search.colours", { count: result.colours.length })}`}
                                    {` · ${result.reason}`}
                                </span>
                                {belowMinimum && (
                                    <span className="mt-1 inline-block rounded bg-bb-gelb-50 px-1.5 text-xs">
                                        {t("offer.search.belowMinimum", { quantity: formatQuantity(result.min_quantity ?? 0) })}
                                    </span>
                                )}
                            </span>
                            <span className="shrink-0 text-right">
                                <span className="block text-sm font-semibold tabular-nums">{result.price !== null ? formatChf(result.price) : "–"}</span>
                                <span className="block text-[0.7rem] text-muted-foreground">{t("offer.search.perUnit")}</span>
                            </span>
                        </button>
                    );
                })}
            </div>
        </>
    );
};

interface SupplierPaneProps {
    extractionId: string;
    supplierNumber: string;
    onSupplierNumberChange: (supplierNumber: string) => void;
    onPick: (article: SupplierArticleData) => void;
}

const SUPPLIER_LOOKUP_DELAY_MS = 400;

// The supplier number with the supplier's name and the currency bb buys in, from bb's supplier list.
const SupplierNumberField: FunctionComponent<{ value: string; onChange: (value: string) => void }> = ({ value, onChange }) => {
    const { t } = useTranslation();
    const [found, setFound] = useState<{ number: string; supplier: Supplier | null } | null>(null);
    const number = value.trim();

    useEffect(() => {
        if (number === "") {
            return;
        }
        let isCurrent = true;
        const timer = setTimeout(() => {
            void quoteDraftService.getSupplier(number).then((supplier) => {
                if (isCurrent) {
                    setFound({ number, supplier });
                }
            });
        }, SUPPLIER_LOOKUP_DELAY_MS);
        return () => {
            isCurrent = false;
            clearTimeout(timer);
        };
    }, [number]);

    const shown = found !== null && found.number === number ? found.supplier : undefined;
    return (
        <div className="flex flex-col gap-1">
            <label className="flex w-48 flex-col gap-1">
                <span className="text-xs text-muted-foreground">{t("offer.source.supplierNumber")}</span>
                <input
                    value={value}
                    onChange={(event) => onChange(event.target.value)}
                    placeholder={t("offer.source.supplierNumberPlaceholder")}
                    className="rounded-md border border-input px-2.5 py-1.5 text-sm outline-none focus:border-ink"
                />
            </label>
            {number !== "" && shown !== undefined && (
                <span role="status" className={shown === null || shown.currency === null ? "w-fit rounded bg-bb-rot-25 px-1.5 text-xs" : "text-xs text-muted-foreground"}>
                    {shown === null
                        ? t("offer.source.supplierUnknown")
                        : shown.currency !== null
                          ? t("offer.source.supplierFound", { name: shown.name, currency: shown.currency })
                          : t("offer.source.supplierNoCurrency", { name: shown.name, code: shown.currency_code })}
                </span>
            )}
        </div>
    );
};

const isImage = (file: File): boolean => file.type.startsWith("image/");

// Source «URL + Screenshot»: the supplier's product page gives the article, the screenshots its prices (they need the supplier login).
const UrlPane: FunctionComponent<SupplierPaneProps> = ({ extractionId, supplierNumber, onSupplierNumberChange, onPick }) => {
    const { t } = useTranslation();
    const [url, setUrl] = useState("");
    const [files, setFiles] = useState<File[]>([]);
    const [isDragging, setIsDragging] = useState(false);
    const fileInput = useRef<HTMLInputElement>(null);
    const reading = useReading();

    const addFiles = (added: File[]) => setFiles((current) => [...current, ...added.filter(isImage)].slice(0, MAX_SCREENSHOTS));

    const onPaste = (event: ClipboardEvent<HTMLDivElement>) => {
        const pasted = Array.from(event.clipboardData.files).filter(isImage);
        if (pasted.length > 0) {
            event.preventDefault();
            addFiles(pasted);
        }
    };

    const onDrop = (event: DragEvent<HTMLDivElement>) => {
        event.preventDefault();
        setIsDragging(false);
        addFiles(Array.from(event.dataTransfer.files));
    };

    const onChoose = (event: ChangeEvent<HTMLInputElement>) => {
        addFiles(Array.from(event.target.files ?? []));
        event.target.value = "";
    };

    const canRead = (url.trim() !== "" || files.length > 0) && !reading.isReading;

    return (
        <div className="flex min-h-0 flex-1 flex-col gap-3" onPaste={onPaste}>
            <DialogDescription>{t("offer.source.urlDescription")}</DialogDescription>
            <div className="flex flex-wrap items-end gap-2">
                <label className="flex min-w-[16rem] flex-1 flex-col gap-1">
                    <span className="text-xs text-muted-foreground">{t("offer.source.url")}</span>
                    <input
                        autoFocus
                        type="url"
                        value={url}
                        onChange={(event) => setUrl(event.target.value)}
                        placeholder={t("offer.source.urlPlaceholder")}
                        className="rounded-md border border-input px-2.5 py-1.5 text-sm outline-none focus:border-ink"
                    />
                </label>
                <SupplierNumberField value={supplierNumber} onChange={onSupplierNumberChange} />
            </div>
            <div
                onDragOver={(event) => {
                    event.preventDefault();
                    setIsDragging(true);
                }}
                onDragLeave={() => setIsDragging(false)}
                onDrop={onDrop}
                className={cn("flex flex-col gap-2 rounded-md border border-dashed px-3 py-3", isDragging ? "border-ink bg-surface" : "border-input")}
            >
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs text-muted-foreground">
                        <span className="font-medium text-ink">{t("offer.source.screenshots")}</span> · {t("offer.source.screenshotsHint")}
                    </span>
                    <ActionButton onClick={() => fileInput.current?.click()} disabled={files.length >= MAX_SCREENSHOTS}>
                        <ImagePlus />
                        {t("offer.source.chooseFiles")}
                    </ActionButton>
                    <input ref={fileInput} type="file" accept="image/*" multiple hidden onChange={onChoose} />
                </div>
                {files.length > 0 && (
                    <ul className="flex flex-wrap gap-2">
                        {files.map((file, index) => (
                            <Thumbnail key={`${file.name}-${index}`} file={file} onRemove={() => setFiles((current) => current.filter((_, i) => i !== index))} />
                        ))}
                    </ul>
                )}
            </div>
            <div className="flex justify-end">
                <ActionButton
                    variant="primary"
                    disabled={!canRead}
                    onClick={() => void reading.run(() => quoteDraftService.readSupplierFromUrl(extractionId, url.trim(), supplierNumber.trim(), files))}
                >
                    {reading.isReading ? <LoaderCircle className="animate-spin" /> : <Search />}
                    {reading.isReading ? t("offer.source.reading") : t("offer.source.read")}
                </ActionButton>
            </div>
            <ReadResult reading={reading} onPick={onPick} />
        </div>
    );
};

const Thumbnail: FunctionComponent<{ file: File; onRemove: () => void }> = ({ file, onRemove }) => {
    const { t } = useTranslation();
    const [url, setUrl] = useState<string | null>(null);
    useEffect(() => {
        const objectUrl = URL.createObjectURL(file);
        setUrl(objectUrl);
        return () => URL.revokeObjectURL(objectUrl);
    }, [file]);
    return (
        <li className="relative">
            {url !== null && <img src={url} alt={file.name} className="h-20 w-28 rounded border border-border object-cover" />}
            <button
                type="button"
                title={t("offer.source.removeFile", { name: file.name })}
                aria-label={t("offer.source.removeFile", { name: file.name })}
                onClick={onRemove}
                className="absolute -top-2 -right-2 flex size-5 cursor-pointer items-center justify-center rounded-full bg-ink text-white [&_svg]:size-3"
            >
                <X />
            </button>
        </li>
    );
};

interface OfferPaneProps extends SupplierPaneProps {
    mails: ReceivedMail[];
}

// Source «Lieferantenofferte»: an attachment of the run's mails or another file (PDF, Excel, Word, a picture or the supplier's mail).
const OfferPane: FunctionComponent<OfferPaneProps> = ({ extractionId, mails, supplierNumber, onSupplierNumberChange, onPick }) => {
    const { t } = useTranslation();
    const attachments = mails.flatMap((mail) => mail.attachments.filter((attachment) => !attachment.inline));
    const [attachmentId, setAttachmentId] = useState<string | null>(null);
    const [file, setFile] = useState<File | null>(null);
    const fileInput = useRef<HTMLInputElement>(null);
    const reading = useReading();

    const read = () => {
        const chosen = file !== null ? { file } : attachmentId !== null ? { attachmentId } : null;
        if (chosen !== null) {
            void reading.run(() => quoteDraftService.readSupplierFromOffer(extractionId, supplierNumber.trim(), chosen));
        }
    };

    return (
        <div className="flex min-h-0 flex-1 flex-col gap-3">
            <DialogDescription>{t("offer.source.offerDescription")}</DialogDescription>
            <div className="flex flex-col gap-1.5">
                <span className="text-xs text-muted-foreground">{t("offer.source.attachments")}</span>
                {attachments.length === 0 && <p className="text-sm text-muted-foreground">{t("offer.source.noAttachments")}</p>}
                <div className="flex flex-wrap gap-1.5">
                    {attachments.map((attachment) => (
                        <FileChoice
                            key={attachment.id}
                            name={attachment.file_name}
                            isActive={file === null && attachmentId === attachment.id}
                            onClick={() => {
                                setFile(null);
                                setAttachmentId(attachment.id);
                            }}
                        />
                    ))}
                    {file !== null && <FileChoice name={file.name} isActive onClick={() => undefined} />}
                    <ActionButton onClick={() => fileInput.current?.click()}>{t("offer.source.otherFile")}</ActionButton>
                    <input
                        ref={fileInput}
                        type="file"
                        accept=".pdf,.xlsx,.xls,.csv,.docx,.txt,.msg,.eml,image/*"
                        hidden
                        onChange={(event) => {
                            const chosen = event.target.files?.[0];
                            if (chosen !== undefined) {
                                setFile(chosen);
                                setAttachmentId(null);
                            }
                            event.target.value = "";
                        }}
                    />
                </div>
            </div>
            <div className="flex flex-wrap items-end justify-between gap-2">
                <SupplierNumberField value={supplierNumber} onChange={onSupplierNumberChange} />
                <ActionButton variant="primary" disabled={(file === null && attachmentId === null) || reading.isReading} onClick={read}>
                    {reading.isReading ? <LoaderCircle className="animate-spin" /> : <Search />}
                    {reading.isReading ? t("offer.source.reading") : t("offer.source.read")}
                </ActionButton>
            </div>
            <ReadResult reading={reading} onPick={onPick} />
        </div>
    );
};

const FileChoice: FunctionComponent<{ name: string; isActive: boolean; onClick: () => void }> = ({ name, isActive, onClick }) => (
    <button
        type="button"
        aria-pressed={isActive}
        onClick={onClick}
        className={cn(
            "flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-left text-sm break-all [&_svg]:size-4 [&_svg]:shrink-0",
            isActive ? "border-ink bg-ink text-white" : "border-border hover:border-ink",
        )}
    >
        <FileText />
        {name}
    </button>
);

interface Reading {
    isReading: boolean;
    result: SupplierArticleReadResult | null;
    error: string | null;
    run: (read: () => Promise<SupplierArticleReadResult>) => Promise<void>;
}

const useReading = (): Reading => {
    const [isReading, setIsReading] = useState(false);
    const [result, setResult] = useState<SupplierArticleReadResult | null>(null);
    const [error, setError] = useState<string | null>(null);
    const run = async (read: () => Promise<SupplierArticleReadResult>) => {
        setIsReading(true);
        setError(null);
        setResult(null);
        try {
            setResult(await read());
        } catch (readError) {
            setError(errorText(readError));
        } finally {
            setIsReading(false);
        }
    };
    return { isReading, result, error, run };
};

// The articles the model read, with their purchase prices, to choose one.
const ReadResult: FunctionComponent<{ reading: Reading; onPick: (article: SupplierArticleData) => void }> = ({ reading, onPick }) => {
    const { t } = useTranslation();
    const { result, error } = reading;
    if (error !== null) {
        return <p className="text-sm text-destructive">{error}</p>;
    }
    if (result === null) {
        return null;
    }
    return (
        <div className="-mx-1 flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-1">
            {result.warnings.map((warning) => (
                <p key={warning} className="rounded bg-bb-gelb-50 px-2 py-1 text-xs">
                    {warning}
                </p>
            ))}
            {result.articles.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("offer.source.noArticles")}</p>
            ) : (
                <>
                    <p className="text-xs text-muted-foreground">
                        {t("offer.source.found", { count: result.articles.length })} {t("offer.source.purchaseOnly")}
                    </p>
                    {result.articles.map((article, index) => (
                        <SupplierArticleCard key={`${article.article_number}-${index}`} article={article} onPick={() => onPick(article)} />
                    ))}
                </>
            )}
        </div>
    );
};

// As the backend's SupplierArticleData.reference: supplier number, «_N» and the first four digits in a row of the article number.
const referenceOf = (article: SupplierArticleData): string => {
    const supplier = article.supplier_number.trim();
    const number = article.article_number.trim();
    if (supplier === "" || number === "") return number || supplier;
    const digits = /\d{4}/.exec(number);
    return digits !== null ? `${supplier}_N${digits[0]}` : `${supplier}_${number}`;
};

// Piece weights are often a few grams: three decimals of a kg.
const WEIGHT_FORMAT = new Intl.NumberFormat("de-CH", { maximumFractionDigits: 3 });

// Outer size of the shipping carton, «60 × 40 × 30», when the offer gives all three.
const cartonSize = (article: SupplierArticleData): string => {
    const sides = [article.carton_length_cm, article.carton_width_cm, article.carton_height_cm];
    if (!sides.every((side): side is number => side != null)) return "";
    return sides.map((side) => formatQuantity(side)).join(" × ");
};

const SupplierArticleCard: FunctionComponent<{ article: SupplierArticleData; onPick: () => void }> = ({ article, onPick }) => {
    const { t } = useTranslation();
    const reference = referenceOf(article);
    const tiers = [...article.price_tiers].sort((a, b) => a.from_quantity - b.from_quantity);
    return (
        <div className="flex flex-col gap-2 rounded-md border border-border px-3 py-2.5">
            <div className="flex flex-wrap items-start gap-3">
                <div className="min-w-0 flex-1">
                    <div className="text-sm font-semibold">{article.name}</div>
                    <div className="text-xs text-muted-foreground">
                        {[article.supplier_name, article.article_number, reference !== "" ? t("offer.source.newReference", { reference }) : ""]
                            .filter((part) => part !== "")
                            .join(" · ")}
                    </div>
                </div>
                <ActionButton variant="primary" onClick={onPick}>
                    {t("offer.source.take")}
                </ActionButton>
            </div>
            {(article.description_lines.length > 0 || (article.finishing_text ?? "") !== "") && (
                <ul className="text-xs whitespace-pre-wrap">
                    {article.description_lines.map((line, index) => (
                        <li key={index}>{line}</li>
                    ))}
                    {(article.finishing_text ?? "") !== "" && <li>{article.finishing_text}</li>}
                </ul>
            )}
            {tiers.length > 0 && (
                <div className="flex flex-col gap-1">
                    <span className="text-[0.65rem] tracking-[0.06em] text-muted-foreground uppercase">{t("offer.source.tiers", { currency: article.currency })}</span>
                    <div className="flex flex-wrap gap-1.5">
                        {tiers.map((tier) => (
                            <span key={tier.from_quantity} className="rounded bg-surface px-1.5 py-0.5 text-xs tabular-nums">
                                {t("offer.source.fromQuantity", { quantity: formatQuantity(tier.from_quantity) })}: {formatPurchase(tier.price)}
                            </span>
                        ))}
                        {article.discount_percent > 0 && (
                            <span className="rounded bg-bb-gelb-50 px-1.5 py-0.5 text-xs tabular-nums">{t("offer.source.discount", { percent: article.discount_percent })}</span>
                        )}
                    </div>
                </div>
            )}
            {article.costs.length > 0 && (
                <div className="flex flex-col gap-1">
                    <span className="text-[0.65rem] tracking-[0.06em] text-muted-foreground uppercase">{t("offer.source.costs")}</span>
                    <ul className="flex flex-col gap-0.5 text-xs">
                        {article.costs.map((cost, index) => (
                            <li key={index} className={cn("tabular-nums", !cost.counted && "text-muted-foreground")}>
                                {cost.label}: {formatPurchase(cost.price)}{" "}
                                {cost.per_carton ? t("offer.source.perCarton") : cost.per_piece ? t("offer.source.perPiece") : t("offer.source.once")}
                                {cost.from_quantity > 0 && ` (${t("offer.source.fromQuantity", { quantity: formatQuantity(cost.from_quantity) })})`}
                                {article.discount_percent > 0 && !cost.discountable && ` · ${t("offer.source.noDiscount")}`}
                                {cost.optional && ` · ${t(cost.counted ? "offer.source.optionCounted" : "offer.source.optionNotCounted")}`}
                                {cost.shared && ` · ${t(cost.counted ? "offer.source.sharedOnce" : "offer.source.sharedNotCounted")}`}
                            </li>
                        ))}
                    </ul>
                </div>
            )}
            {(article.min_quantity !== null ||
                article.pieces_per_carton !== null ||
                cartonSize(article) !== "" ||
                (article.carton_weight_kg ?? null) !== null ||
                (article.piece_weight_kg ?? null) !== null ||
                article.delivery_time !== "" ||
                article.colours.length > 0 ||
                article.food ||
                article.customs_tariff !== "") && (
                <div className="text-xs text-muted-foreground">
                    {[
                        article.colours.join(", "),
                        article.min_quantity !== null ? t("offer.source.minQuantity", { quantity: formatQuantity(article.min_quantity) }) : "",
                        article.pieces_per_carton !== null ? t("offer.source.piecesPerCarton", { quantity: formatQuantity(article.pieces_per_carton) }) : "",
                        cartonSize(article) !== "" ? t("offer.source.carton", { size: cartonSize(article) }) : "",
                        article.carton_weight_kg != null ? t("offer.source.cartonWeight", { weight: WEIGHT_FORMAT.format(article.carton_weight_kg) }) : "",
                        article.piece_weight_kg != null ? t("offer.source.pieceWeight", { weight: WEIGHT_FORMAT.format(article.piece_weight_kg) }) : "",
                        article.delivery_time !== "" ? t("offer.source.delivery", { time: article.delivery_time }) : "",
                        article.food ? t("offer.source.food") : "",
                        article.customs_tariff !== "" ? t("offer.source.customsTariff", { tariff: article.customs_tariff }) : "",
                    ]
                        .filter((part) => part !== "")
                        .join(" · ")}
                </div>
            )}
            {article.notes !== "" && <p className="rounded bg-bb-gelb-50 px-2 py-1 text-xs">{article.notes}</p>}
        </div>
    );
};
