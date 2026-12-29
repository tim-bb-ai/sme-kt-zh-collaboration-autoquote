import os
from pathlib import Path

from dotenv import load_dotenv

from auto_quote.auth.session_cookie import SessionCookieProvider
from auto_quote.controllers.app_settings import AppSettingsController
from auto_quote.controllers.customer_directory import CustomerDirectory
from auto_quote.controllers.document_index import DocumentIndexController
from auto_quote.controllers.document_slots import DocumentSlotController
from auto_quote.controllers.erp_handover import ErpHandoverController
from auto_quote.controllers.extraction import ExtractionController
from auto_quote.controllers.extraction_configuration import DEFAULT_EXTRACTION_CONFIGURATION, ExtractionConfigurationController
from auto_quote.controllers.follow_up_configuration import DEFAULT_FOLLOW_UP_CONFIGURATION, FollowUpConfigurationController
from auto_quote.controllers.mail_request import MailRequestController
from auto_quote.controllers.onlineshop import OnlineshopController
from auto_quote.controllers.price_list import PriceListController
from auto_quote.controllers.product import ProductController
from auto_quote.controllers.quote import QuoteController
from auto_quote.controllers.quote_calculation import QuoteCalculationController
from auto_quote.controllers.quote_configuration import DEFAULT_QUOTE_CONFIGURATION, QuoteConfigurationController
from auto_quote.controllers.quote_draft import QuoteDraftController
from auto_quote.controllers.quote_template import QuoteTemplateController
from auto_quote.controllers.retrieval import RetrievalController
from auto_quote.controllers.staff_directory import StaffDirectory
from auto_quote.controllers.supplier_article import SupplierArticleController
from auto_quote.controllers.supplier_directory import SupplierDirectory
from auto_quote.controllers.supplier_discounts import SupplierDiscounts
from auto_quote.controllers.translation import TranslationController
from auto_quote.controllers.usage import UsageTracker
from auto_quote.controllers.user_profile import UserProfileController
from auto_quote.documents.reader.document_reader import DocumentType
from auto_quote.documents.reader.isolated import IsolatedDocumentReader
from auto_quote.documents.reader.txt import TXTDocumentReader
from auto_quote.documents.renderer.quote_renderer import QuoteRenderer
from auto_quote.documents.renderer.reportlab import ReportLabQuoteRenderer
from auto_quote.documents.renderer.template_reportlab import TemplateQuoteRenderer
from auto_quote.embeddings.openai import OpenAIEmbeddingModel
from auto_quote.extensions import Extensions, ExtensionServices, load_extensions
from auto_quote.llm.openai import OpenAILLM
from auto_quote.models.branding import Branding
from auto_quote.models.chroma.document_vector import ChromaDocumentVectorStore
from auto_quote.models.erp_handover import DiversArticles
from auto_quote.models.file_system.document_file import FileSystemDocumentFileStorage
from auto_quote.models.json_file.extraction import JSONFileExtractionDatabase
from auto_quote.models.json_file.extraction_configuration import JSONFileExtractionConfigurationDatabase
from auto_quote.models.json_file.follow_up_configuration import JSONFileFollowUpConfigurationDatabase
from auto_quote.models.json_file.indexed_document import JSONFileIndexedDocumentDatabase
from auto_quote.models.json_file.product import JSONFileProductDatabase
from auto_quote.models.json_file.quote_configuration import JSONFileQuoteConfigurationDatabase
from auto_quote.models.quote_template import QuoteTemplate
from auto_quote.routes.app_settings import create_app_settings_router
from auto_quote.routes.customers import create_customers_router
from auto_quote.routes.erp_handover import create_erp_handover_router
from auto_quote.routes.extensions import create_extensions_router
from auto_quote.routes.mail_request import create_mail_request_router
from auto_quote.routes.onlineshop import create_onlineshop_router
from auto_quote.routes.price_list import create_price_list_router
from auto_quote.routes.quote_calculation import create_quote_calculation_router
from auto_quote.routes.quote_draft import create_quote_draft_router
from auto_quote.routes.staff import create_staff_router
from auto_quote.routes.supplier_article import create_supplier_article_router
from auto_quote.routes.translation import create_translation_router
from auto_quote.routes.usage import UsageScopeMiddleware, create_usage_router
from auto_quote.routes.user_profile import create_user_profile_router
from auto_quote.server import create_app
from auto_quote.utils.request_guard import RequestGuardMiddleware


BACKEND_FOLDER = Path(__file__).resolve().parents[2]
ROOT_FOLDER = BACKEND_FOLDER.parent
DATA_FOLDER = BACKEND_FOLDER / "data"
BRANDING_FOLDER = ROOT_FOLDER / "branding"
QUOTE_TEMPLATE_FOLDER = DATA_FOLDER / "quote_template"
# bb's «Divers» articles for new supplier articles in the ERP (internal, see DiversArticles).
DIVERS_ARTICLES_FILE = DATA_FOLDER / "divers_artikel.json"
QUOTE_CALCULATION_FILE = DATA_FOLDER / "quote_calculation" / "calculation.json"
PRICE_LIST_DATA_FILE = DATA_FOLDER / "price_lists" / "price_lists.json"
ONLINESHOP_DATA_FOLDER = DATA_FOLDER / "onlineshop"
OPENAI_BASE_URL = "https://api.openai.com/v1"
ENV = os.getenv("ENV", "local")
# Local extensions (data/erweiterungen, git-ignored, see auto_quote.extensions): loaded at the end, once every part they may use exists.
EXTENSIONS_FOLDER = DATA_FOLDER / "erweiterungen"
extensions = Extensions()

load_dotenv(ROOT_FOLDER / f".env.{ENV}")

is_session_cookie_secure = os.getenv("SESSION_COOKIE_SECURE", "true").lower() == "true"
auth_provider = SessionCookieProvider(is_secure=is_session_cookie_secure)

extraction_configuration_database = JSONFileExtractionConfigurationDatabase(
    json_file_path=DATA_FOLDER / "extraction_configurations.json", default_configuration=DEFAULT_EXTRACTION_CONFIGURATION
)
extraction_configuration_controller = ExtractionConfigurationController(extraction_configuration_database=extraction_configuration_database)

follow_up_configuration_database = JSONFileFollowUpConfigurationDatabase(
    json_file_path=DATA_FOLDER / "follow_up_configurations.json", default_configuration=DEFAULT_FOLLOW_UP_CONFIGURATION
)
follow_up_configuration_controller = FollowUpConfigurationController(follow_up_configuration_database=follow_up_configuration_database)

quote_configuration_database = JSONFileQuoteConfigurationDatabase(
    json_file_path=DATA_FOLDER / "quote_configurations.json", default_configuration=DEFAULT_QUOTE_CONFIGURATION
)
quote_configuration_controller = QuoteConfigurationController(quote_configuration_database=quote_configuration_database)

product_database = JSONFileProductDatabase(json_file_path=DATA_FOLDER / "products.json")
product_controller = ProductController(product_database=product_database)
# bb's Grundrabatt per supplier (enventa export, local): replace the file with a new export, it is read again by itself.
supplier_discounts = SupplierDiscounts(
    Path(os.getenv("SUPPLIER_DISCOUNT_FILE") or DATA_FOLDER / "lieferanten" / "Grundrabatt_Offerttool.xlsx")
)
# Supplier price lists, one folder per supplier; outside the repository because they hold purchase prices.
price_list_controller = PriceListController(
    product_database=product_database,
    source_folder=Path(os.getenv("PRICE_LISTS_FOLDER") or DATA_FOLDER / "price_lists" / "Lieferanten"),
    data_file=PRICE_LIST_DATA_FILE,
    # The online shop controller is made below; the rates are read when a price is calculated.
    exchange_rates=lambda: onlineshop_controller.get_config().exchange_rates,
    supplier_discounts=supplier_discounts,
)
# The online shop export (articles, variants, print techniques with prices); outside the repository because it holds purchase prices.
onlineshop_export_folder = os.getenv("ONLINESHOP_EXPORT_FOLDER")
onlineshop_controller = OnlineshopController(
    product_database=product_database,
    source_folder=Path(onlineshop_export_folder) if onlineshop_export_folder else None,
    data_file=ONLINESHOP_DATA_FOLDER / "onlineshop_index.json",
    config_file=ONLINESHOP_DATA_FOLDER / "konfiguration.json",
)

branding = Branding.model_validate_json((BRANDING_FOLDER / "branding.json").read_text(encoding="utf-8"))
branding_logo = (BRANDING_FOLDER / "logo.png").read_bytes()
# Licensed font files are git-ignored, so a checkout may lack them; the quote PDF then falls back to Helvetica.
branding_font_files = (
    {weight: BRANDING_FOLDER / file for weight, file in branding.font.files.items() if (BRANDING_FOLDER / file).is_file()}
    if branding.font
    else {}
)

# Named here, so an OPENAI_BASE_URL set on the machine the tool runs on cannot send the key and the requests to another server.
llm_base_url = os.getenv("LLM_BASE_URL") or OPENAI_BASE_URL
llm_api_key = os.environ["LLM_API_KEY"]
# Tokens of every model call per quote run, priced with the list prices set in the admin; both files stay in the local data folder.
usage_tracker = UsageTracker(
    usage_file=DATA_FOLDER / "api_kosten.jsonl",
    prices_file=DATA_FOLDER / "api_preise.json",
    usd_rate=lambda: onlineshop_controller.get_config().exchange_rates.get("USD"),
)
llm = OpenAILLM(base_url=llm_base_url, api_key=llm_api_key, model=os.environ["LLM_MODEL"], usage_tracker=usage_tracker)
embedding_model = OpenAIEmbeddingModel(
    base_url=llm_base_url, api_key=llm_api_key, model=os.environ["EMBEDDING_MODEL"], usage_tracker=usage_tracker
)

# One reader per supported document type; files of any other type are ignored.
document_readers = {
    DocumentType.PDF: IsolatedDocumentReader(DocumentType.PDF),
    DocumentType.DOCX: IsolatedDocumentReader(DocumentType.DOCX),
    DocumentType.TXT: TXTDocumentReader(),
}
document_file_storage = FileSystemDocumentFileStorage(folder=DATA_FOLDER / "documents")
indexed_document_database = JSONFileIndexedDocumentDatabase(json_file_path=DATA_FOLDER / "indexed_documents.json")
document_vector_store = ChromaDocumentVectorStore(db_path=DATA_FOLDER / "chroma")
document_index_controller = DocumentIndexController(
    document_file_storage=document_file_storage,
    indexed_document_database=indexed_document_database,
    product_database=product_database,
    document_vector_store=document_vector_store,
    document_readers=document_readers,
    llm=llm,
)

retrieval_controller = RetrievalController(
    indexed_document_database=indexed_document_database, document_vector_store=document_vector_store, embedding_model=embedding_model
)
# A company's own quote layout, if there is one (see QuoteTemplate); otherwise the default layout with the branding.
quote_template_file = QUOTE_TEMPLATE_FOLDER / "template.json"
quote_renderer: QuoteRenderer
if quote_template_file.is_file():
    quote_template = QuoteTemplate.model_validate_json(quote_template_file.read_text(encoding="utf-8"))
    quote_renderer = TemplateQuoteRenderer(template=quote_template, template_folder=QUOTE_TEMPLATE_FOLDER)
    quote_template_controller = QuoteTemplateController(template=quote_template, template_folder=QUOTE_TEMPLATE_FOLDER)
    quote_completer = quote_template_controller.complete_quote
    closing_line_prefixes = quote_template.closing_line_prefixes
    onlineshop_controller.service_line_prefixes = [*quote_template.closing_line_prefixes, *quote_template.article_cost_prefixes]
    number_provider = quote_template_controller.next_number
    own_mail_domains = quote_template.own_mail_domains
else:
    quote_renderer = ReportLabQuoteRenderer(branding=branding, logo=branding_logo, font_files=branding_font_files)
    quote_completer = None
    closing_line_prefixes = []
    number_provider = None
    own_mail_domains = []
quote_controller = QuoteController(
    quote_configuration_database=quote_configuration_database,
    product_database=product_database,
    document_file_storage=document_file_storage,
    document_readers=document_readers,
    quote_renderer=quote_renderer,
    llm=llm,
    quote_completer=quote_completer,
    price_list_controller=price_list_controller,
    onlineshop_controller=onlineshop_controller,
)
extraction_database = JSONFileExtractionDatabase(json_file_path=DATA_FOLDER / "extractions.json")
staff_directory = StaffDirectory(Path(os.getenv("STAFF_LIST_FOLDER") or DATA_FOLDER / "mitarbeitende"))
# The customer documents in another language than German (PDF and reply mail); the texts the salespeople work with stay German.
translation_controller = TranslationController(llm=llm, extraction_database=extraction_database, staff_directory=staff_directory)
# bb's customer list, local only: suggestions in the customer fields and the data of a customer number.
customer_directory = CustomerDirectory(Path(os.getenv("CUSTOMER_LIST_FOLDER") or DATA_FOLDER / "kunden"), own_mail_domains=own_mail_domains)
customer_directory.warm_up()
extraction_controller = ExtractionController(
    extraction_database=extraction_database,
    extraction_configuration_database=extraction_configuration_database,
    follow_up_configuration_database=follow_up_configuration_database,
    retrieval_controller=retrieval_controller,
    quote_controller=quote_controller,
    llm=llm,
    translation_controller=translation_controller,
    exchange_rate=onlineshop_controller.quote_exchange_rate,
    staff_directory=staff_directory,
    extensions=extensions,
    customer_directory=customer_directory,
)

app = create_app(
    extraction_configuration_controller=extraction_configuration_controller,
    follow_up_configuration_controller=follow_up_configuration_controller,
    quote_configuration_controller=quote_configuration_controller,
    extraction_controller=extraction_controller,
    document_index_controller=document_index_controller,
    product_controller=product_controller,
    auth_provider=auth_provider,
)
app.add_middleware(UsageScopeMiddleware, usage_tracker=usage_tracker)
app.include_router(create_usage_router(usage_tracker=usage_tracker, auth_provider=auth_provider))
# Articles that are neither in the shop nor in a price list: read by the model from a supplier's page and screenshots or from a
# supplier's offer. The files and the supplier factors (LF) stay in the data folder, outside the repository; see SupplierArticleController.
supplier_article_controller = SupplierArticleController(
    llm=llm,
    extraction_database=extraction_database,
    requests_folder=DATA_FOLDER / "requests",
    files_folder=DATA_FOLDER / "lieferantenartikel",
    factors_file=DATA_FOLDER / "lieferantenfaktoren.json",
    document_readers=document_readers,
    exchange_rates=lambda: onlineshop_controller.get_config().exchange_rates,
    # bb's supplier list (enventa export, local): replace the file with a new export, it is read again by itself.
    supplier_directory=SupplierDirectory(Path(os.getenv("SUPPLIER_LIST_FILE") or DATA_FOLDER / "lieferanten" / "bb_Lieferanten.xlsx")),
    supplier_discounts=supplier_discounts,
    handling_rule=lambda currency: onlineshop_controller.handling_rule(currency),
)
app.include_router(create_supplier_article_router(supplier_article_controller=supplier_article_controller, auth_provider=auth_provider))
# The bottom-up calculation of a quote (purchase prices, factors, margin), from a file next to the other data; see QuoteCalculationController.
quote_calculation_controller = QuoteCalculationController(
    extraction_database=extraction_database,
    data_file=QUOTE_CALCULATION_FILE,
    price_list_controller=price_list_controller,
    onlineshop_controller=onlineshop_controller,
    supplier_article_controller=supplier_article_controller,
    pkonfig_articles_file=DATA_FOLDER / "pkonfig_artikel.json",
    extensions=extensions,
    max_margin_percentage=lambda: quote_configuration_database.current_configuration().max_margin_percentage,
    max_margin_steps=lambda: quote_configuration_database.current_configuration().max_margin_steps,
    exchange_rate=onlineshop_controller.quote_exchange_rate,
    hides_margins=lambda: app_settings_controller.get_settings().demo_mode,
)
app.include_router(create_quote_calculation_router(quote_calculation_controller=quote_calculation_controller, auth_provider=auth_provider))
app.include_router(
    create_price_list_router(
        price_list_controller=price_list_controller,
        auth_provider=auth_provider,
        covered_by_shop=onlineshop_controller.covers_price_list_product,
    )
)
app.include_router(create_onlineshop_router(onlineshop_controller=onlineshop_controller, auth_provider=auth_provider))
# Settings of the whole tool (Vorzeigemodus, margin bands), kept in the local data folder.
app_settings_controller = AppSettingsController(DATA_FOLDER / "einstellungen.json")
app.include_router(create_app_settings_router(app_settings_controller=app_settings_controller, auth_provider=auth_provider))
# Who uses the tool in which browser; their new quotes start with them as VK.
user_profile_controller = UserProfileController(data_file=DATA_FOLDER / "benutzer.json", staff_directory=staff_directory)
app.include_router(create_staff_router(staff_directory=staff_directory, auth_provider=auth_provider))
app.include_router(create_user_profile_router(user_profile_controller=user_profile_controller, auth_provider=auth_provider))
# The quote draft the salesperson edits in the one-screen view (see QuoteDraftController).
quote_draft_controller = QuoteDraftController(
    extraction_database=extraction_database,
    quote_controller=quote_controller,
    closing_line_prefixes=closing_line_prefixes,
    number_provider=number_provider,
    own_mail_domains=own_mail_domains,
    shop_search=onlineshop_controller.search,
    calculation_controller=quote_calculation_controller,
    onlineshop_controller=onlineshop_controller,
    translation_controller=translation_controller,
    supplier_article_controller=supplier_article_controller,
    header_options_file=DATA_FOLDER / "kopfdaten.json",
    pkonfig_articles_file=DATA_FOLDER / "pkonfig_artikel.json",
    staff_directory=staff_directory,
    llm=llm,
    customer_directory=customer_directory,
)
app.include_router(create_quote_draft_router(quote_draft_controller=quote_draft_controller, auth_provider=auth_provider))
app.include_router(create_customers_router(customer_directory=customer_directory, auth_provider=auth_provider))
app.include_router(create_translation_router(translation_controller=translation_controller, auth_provider=auth_provider))
# "Ins enventa übernehmen": a folder per handover for the RPA robot; it holds purchase prices, so it lies outside the repository.
erp_handover_controller = ErpHandoverController(
    extraction_database=extraction_database,
    quote_draft_controller=quote_draft_controller,
    calculation_controller=quote_calculation_controller,
    extraction_controller=extraction_controller,
    handover_folder=Path(os.getenv("ENVENTA_HANDOVER_FOLDER") or DATA_FOLDER / "enventa_uebergabe"),
    onlineshop_controller=onlineshop_controller,
    supplier_files_folder=DATA_FOLDER / "lieferantenartikel",
    requests_folder=DATA_FOLDER / "requests",
    price_list_controller=price_list_controller,
    text_line=quote_template.notice if quote_template_file.is_file() else "",
    closing_prefixes=closing_line_prefixes,
    cost_prefixes=quote_template.article_cost_prefixes if quote_template_file.is_file() else [],
    other_cost_words=quote_template.other_cost_words if quote_template_file.is_file() else [],
    separator_text=quote_template.separator_text if quote_template_file.is_file() else "",
    divers_articles=DiversArticles.model_validate_json(DIVERS_ARTICLES_FILE.read_text(encoding="utf-8"))
    if DIVERS_ARTICLES_FILE.is_file()
    else None,
    extensions=extensions,
    min_margin_percent=lambda: app_settings_controller.get_settings().min_margin_percent,
)
app.include_router(create_erp_handover_router(erp_handover_controller=erp_handover_controller, auth_provider=auth_provider))
# Customer mails (.msg from Outlook or .eml) as input, and the reply as an Outlook draft; the mails and attachments are kept in the data
# folder, outside the repository (see MailRequestController).
mail_request_controller = MailRequestController(
    extraction_controller=extraction_controller,
    extraction_database=extraction_database,
    llm=llm,
    requests_folder=DATA_FOLDER / "requests",
    document_readers=document_readers,
    own_mail_domains=own_mail_domains,
    translation_controller=translation_controller,
    staff_directory=staff_directory,
    sample_order_template=DATA_FOLDER / "vorlagen" / "musterbestellung.eml",
    signatures_folder=DATA_FOLDER / "vorlagen" / "signaturen",
    layout_template=DATA_FOLDER / "vorlagen" / "layoutprojekt.json",
    onlineshop_controller=onlineshop_controller,
)
app.include_router(
    create_mail_request_router(
        mail_request_controller=mail_request_controller, user_profile_controller=user_profile_controller, auth_provider=auth_provider
    )
)

# The local extensions get the parts of the app by name; their routes come after all others.
extension_services = ExtensionServices(DATA_FOLDER)
extension_services.values.update(
    extraction_database=extraction_database,
    quote_draft_controller=quote_draft_controller,
    quote_calculation_controller=quote_calculation_controller,
    onlineshop_controller=onlineshop_controller,
    supplier_article_controller=supplier_article_controller,
    llm=llm,
    auth_provider=auth_provider,
    document_readers=document_readers,
)
extensions.items = load_extensions(EXTENSIONS_FOLDER, extension_services).items
for extension_router in extensions.routers():
    app.include_router(extension_router)
# Documents the admin area replaces (lists, tables), as the local data/dokumente.json names them.
document_slot_controller = DocumentSlotController(
    data_folder=DATA_FOLDER, config_file=DATA_FOLDER / "dokumente.json", archive_folder=DATA_FOLDER / "archiv", extensions=extensions
)
app.include_router(
    create_extensions_router(extensions=extensions, document_slot_controller=document_slot_controller, auth_provider=auth_provider)
)
# Added last, so it sees every request first.
app.add_middleware(RequestGuardMiddleware)
