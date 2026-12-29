import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path

from loguru import logger

from auto_quote.controllers.customer_directory import LIST_EVIDENCE, Customer, CustomerDirectory, is_customer_address
from auto_quote.controllers.onlineshop import (
    FINISHING_SEPARATOR,
    FINISHING_TEXT_PREFIX,
    OnlineshopController,
    OrderDelivery,
    picture_variant_numbers,
    split_finishing_codes,
    variant_colour_text,
    without_link_variants,
)
from auto_quote.controllers.quote import ARTICLE_FIELD_KEYS, SIZE_FIELD_KEYS, QuoteController
from auto_quote.controllers.quote_calculation import (
    IMPORT_QUOTA_LABEL,
    IMPORT_QUOTA_SOURCES,
    OWN_ROW_KEY,
    AncillaryCharge,
    QuoteCalculationController,
    is_ancillary,
    line_calculation,
)
from auto_quote.controllers.staff_directory import StaffDirectory
from auto_quote.controllers.supplier_article import SOURCE_OFFER, SOURCE_URL, SupplierArticleController
from auto_quote.controllers.translation import TranslationController
from auto_quote.errors import ConflictError, NotFoundError
from auto_quote.llm.llm import LLM, LLMMessage, LLMRole
from auto_quote.mail.addresses import is_no_reply_address, is_own_address
from auto_quote.mail.attachments import is_image
from auto_quote.mail.logo_size import MIN_LOGO_SIDE, logos_unfit_for_print
from auto_quote.models.extraction import Extraction, ExtractionDatabase, PictureArticle
from auto_quote.models.product import Product
from auto_quote.models.quote import Quote, QuoteLine, QuoteLineType
from auto_quote.models.quote_calculation import CalculatedComponent, CalculationComponent, ComponentGroup, LineCalculation
from auto_quote.models.quote_draft import (
    DraftCustomer,
    DraftHeader,
    DraftInstruction,
    DraftPosition,
    DraftPositionInput,
    DraftPositionOrder,
    DraftPositionUpdate,
    ErpHeaderOptions,
    InstructionAction,
    InstructionActionKind,
    InstructionResult,
    PkonfigArticles,
    PositionConfiguration,
    PositionConfigurationRequest,
    PositionSource,
    QuoteDraft,
    QuoteDraftUpdate,
    ReviewItem,
    ReviewKind,
    SupplierNote,
    article_names,
)
from auto_quote.models.received_mail import AttachmentCategory
from auto_quote.models.supplier_article import SupplierArticleData
from auto_quote.onlineshop.models import ShopDeliveryTime, ShopIndex
from auto_quote.onlineshop.search import ShopArticleOptions, ShopSearchResult
from auto_quote.price_lists.calculation import apply_component_edits
from auto_quote.utils.finishing_text import finishing_key, finishing_lines, named_logo, with_finishing_lines
from auto_quote.utils.ids import generate_id
from auto_quote.utils.json_schema import build_strict_object
from auto_quote.utils.offer_text import FINISHING_LABEL, TEXTILE_SIZE_LABEL, capitalised_line, offer_text, tier_order
from auto_quote.utils.order_tiers import OrderedColour, OrderQuantities, order_quantities
from auto_quote.utils.quote_title import followed_title, same_kind
from auto_quote.utils.request_checks import (
    FINISHING_KINDS,
    PRINT_INCLUDED,
    earlier_order,
    is_other_finishing,
    late_wish,
    names_article,
    sizes_total,
    wish_date,
)


# The shop counts its delivery days on the calendar (it skips holidays, not weekends), so a week has 7 of them.
DAYS_PER_WEEK = 7
WORKING_DAYS_PER_WEEK = 5
PRODUCTION_WORD = "produktion"
DATE_PATTERN = re.compile(r"\b(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4})\b")
CALENDAR_WEEK_PATTERN = re.compile(r"\bKW\s*(\d{1,2})\b", re.IGNORECASE)
SPAN_PATTERN = re.compile(
    r"(\d{1,3})\s*(?:(?:-|–|bis)\s*(\d{1,3}))?\s*(arbeitstage?n?|werktage?n?|working days?|business days?|tage?n?|days?|wochen|woche|weeks?)\b",
    re.IGNORECASE,
)
NOTE_SHOP = "Onlineshop"
NOTE_PRICE_LIST = "Preisliste"
NOTE_CATALOGUE = "Katalog"
NOTE_UNKNOWN_ARTICLE = "Artikel nicht im Katalog, Preis bitte von Hand setzen"
NOTE_NO_PRICE = "Preis nicht berechenbar, bitte von Hand setzen"
NOTE_FROM_QUOTE = "Aus der Offerte des Modells"
NOTE_FREE_LINE = "Freie Zeile, Preis bitte von Hand setzen"
NOTE_PKONFIG = "P-Konfig angepasst"
# The price follows the P-Konfig because a local extension adds rows to it (see auto_quote.extensions).
NOTE_PKONFIG_PRICE = "Preis aus P-Konfig"
NOTE_ANCILLARY_SHOWN = "Nebenkosten separat ausgewiesen"
NOTE_ANCILLARY = "Nebenkosten der Position darüber"
ANCILLARY_SOURCE = "Nebenkosten ausgewiesen"
ANCILLARY_UNIT = "pauschal"
NOTE_INCLUDED = "Nebenkosten im Artikelpreis enthalten"
# Values of the request that prefill the customer block (keys of the extraction configuration).
COMPANY_FIELD_KEYS = ("firma", "company")
CONTACT_FIELD_KEYS = ("kontakt", "contact")
TITLE_FIELD_KEYS = ("anrede",)
QUANTITY_FIELD_KEYS = ("menge", "quantity")
# A supplier article when neither the request nor the supplier names a quantity.
DEFAULT_QUANTITY = 100
STREET_FIELD_KEYS = ("strasse", "street")
POSTAL_CITY_FIELD_KEYS = ("plz_ort", "postal_city")
EMAIL_FIELD_KEYS = ("email",)
PHONE_FIELD_KEYS = ("telefon", "phone")
# Questions of the customer (e.g. price tiers, delivery time) become a point to answer in the reply.
QUESTION_FIELD_KEYS = ("fragen", "questions")
FINISHING_FIELD_KEYS = ("veredelung_verfahren",)
WISH_DATE_FIELD_KEYS = ("wunschtermin",)
SAMPLE_FIELD_KEYS = ("muster_gewuenscht",)
MESSAGE_KIND_FIELD_KEYS = ("art_der_nachricht",)
MESSAGE_KIND_REQUEST = "Offertanfrage"
MESSAGE_KIND_ORDER = "Bestellung"
# A customer who wants nothing but a sample gets no quote, only the sample order (Tim, 28.12.2026).
MESSAGE_KIND_SAMPLE = "Musteranfrage"
# A complaint or advertising gets neither a quote nor a reply; sales reads why.
MESSAGE_KINDS_WITHOUT_QUOTE = ("Reklamation", "Werbung")
MAX_SUGGESTIONS = 3
MAX_PICTURE_SUGGESTIONS = 5
# What the tool sees by itself in the request (Tim, 28.12.2026: 50 test requests with missing or contradicting details).
REVIEW_ORDER = "Das ist eine Bestellung, keine Offertanfrage. Bitte prüfen, ob ein Auftrag statt einer Offerte nötig ist."
REVIEW_NO_REQUEST = (
    "Das ist keine Offertanfrage, sondern: {kind}. Darum gibt es hier keine Offerte und keine Antwortmail. Stimmt das nicht, "
    "die Positionen von Hand hinzufügen."
)
REVIEW_OTHER_MAIL = "Die Mail ist vermutlich keine Offertanfrage. Bitte lesen, was der Kunde möchte."
REVIEW_UNREADABLE = (
    "Anhang «{name}» ist nicht lesbar (z. B. mit Passwort geschützt oder eingescannt). Bitte öffnen und prüfen, was darin steht."
)
REVIEW_SMALL_LOGO = (
    "«{name}» genügt für die Offerte, ist für den Druck aber zu klein: {width} x {height} Pixel, die längere Seite braucht mindestens "
    "{least}. Die Antwortmail sagt, welche Daten es beim Auftrag braucht."
)
REVIEW_LIVE_FONTS = (
    "«{name}» genügt für die Offerte, für den Druck sind die Schriften aber nicht vektorisiert. Die Antwortmail sagt, welche Daten es "
    "beim Auftrag braucht."
)
REVIEW_PICTURE = "Anhang «{name}» ist ein Bild. Bitte anschauen, welcher Artikel gemeint ist."
REVIEW_PICTURE_ARTICLE = "Foto «{name}»: {description}"
REVIEW_PICTURE_NOTHING = ". Im Onlineshop ist nichts Ähnliches zu finden."
REVIEW_EARLIER_ORDER = "Der Kunde verweist auf eine frühere Bestellung. Bitte dort nachschauen, welcher Artikel gemeint ist."
REVIEW_EARLIER_NUMBER = (
    "Der Kunde verweist auf den früheren Auftrag {number}. Bitte dort nachschauen und den Artikel oben unter «Schon bekannt? Hier "
    "eintragen» erfassen, dann rechnet das Tool die Offerte. Eine Rückfrage an den Kunden gibt es nicht."
)
REVIEW_SAMPLE_ONLY = (
    "Der Kunde möchte nur ein Muster. Darum gibt es keine Offerte und keine Antwortmail. Die Mail ans Musterlager erstellt der Knopf "
    "«Muster bestellen» oben."
)
REVIEW_SAMPLE_ARTICLE = "Muster von «{article}»: Bitte den Artikel wählen, dann steht er in der Musterbestellung."
REVIEW_NO_SIZES = "{title}: Der Kunde nennt keine Grössen, die Antwortmail fragt danach.{prices}"
REVIEW_SIZE_PRICES = (
    " Achtung, die Grössen kosten nicht gleich viel: Offeriert ist der Preis von {sizes}. Im Shop kostet der Artikel ohne Veredelung "
    "CHF {price}, {others}."
)
REVIEW_UNKNOWN_NUMBER = "Artikelnummer {number} gibt es im Onlineshop nicht.{similar} Bitte prüfen, welcher Artikel gemeint ist."
REVIEW_COLOUR = "{title}: Die Farbe «{colour}» gibt es im Onlineshop nicht. Verfügbar: {colours}."
REVIEW_NO_FINISHING = "{title}: Der Kunde wünscht {wanted}, gerechnet ist ohne Veredelung. {options}"
REVIEW_OTHER_FINISHING = "{title}: Der Kunde wünscht {wanted}, gerechnet ist {technique}. {options}"
REVIEW_FINISHING_OPTIONS = "Im Onlineshop möglich: {options}."
REVIEW_FINISHING_NONE = "Im Onlineshop ist für diesen Artikel keine Veredelung hinterlegt."
REVIEW_SIZES = (
    "{title}: Die Grössen ergeben zusammen {total} Stk., offeriert sind {quantity} Stk. Bitte die Aufteilung beim Kunden nachfragen."
)
REVIEW_WISH_PAST = "Wunschtermin {wish} liegt in der Vergangenheit. Bitte beim Kunden nachfragen."
REVIEW_WISH_LATE = (
    "Wunschtermin {wish} reicht nicht: Gemäss Shop ist die Lieferung ca. {earliest} bis {latest} möglich, wenn der Kunde heute bestellt."
)
# DraftHeader.delivery_text_basis of a pick made while the shop could not be read.
UNREAD_BASIS = "export"
# Part of every DraftHeader.delivery_text_basis: a new number lets the tool pick again where it picked by an older rule.
DELIVERY_RULE = "ohne Zuschlag"
WISH_IN_MAIL = " Die Antwortmail nennt dem Kunden den {earliest}."
# Only a date the shop shows the customer too goes into the mail (Tim, 29.12.2026).
WISH_NOT_IN_MAIL = " Die Antwortmail nennt keinen Termin, weil der Shop nicht für alle Artikel einen zeigt. Bitte den Termin selbst klären."
REVIEW_WISH_OPEN = (
    "Wunschtermin des Kunden: «{wish}». Gemäss Shop ist die Lieferung ca. {earliest} bis {latest} möglich, wenn der Kunde heute bestellt. "
    "Bitte prüfen, ob das reicht."
)
REVIEW_SAMPLE = "Der Kunde wünscht ein Muster. Die Mail ans Musterlager erstellt der Knopf «Muster bestellen» oben."
SAMPLE_QUESTION = re.compile(r"muster|sample|échantillon|campion", re.IGNORECASE)
FINISHING_QUESTION = re.compile(r"veredel|technik", re.IGNORECASE)
# Colour wishes that name no single colour.
ANY_COLOUR = re.compile(r"divers|gemischt|assortiert|alle|verschieden|bunt|egal|mix", re.IGNORECASE)
MAX_SHOWN_COLOURS = 12
MAX_SIMILAR_NUMBERS = 3
REVIEW_MISSING_PRODUCT = "Kein Shopartikel gefunden für «{description}»"
REVIEW_SENDER = "Absender prüfen: {email} ist beim Kunden {company} ({number}) nicht hinterlegt, erkannt nur am Firmennamen"
REVIEW_CUSTOMER_DOMAIN = (
    "Kunde prüfen: {email} ist in der Kundenliste nicht hinterlegt. Erkannt nur an der Mail-Domain: {customer}. "
    "Es kann auch eine andere Firma mit derselben Domain sein."
)
REVIEW_CUSTOMER_CHOICE = "Kunde wählen: Zur Anfrage passen {count} Kunden der Kundenliste: {customers}. Bitte die Kundennummer eintragen."
REVIEW_CUSTOMER_POSSIBLE = "Kunde prüfen: Zur Mail-Domain passt nur {customer}, die Anfrage nennt aber «{company}». Darum nicht übernommen."
REVIEW_CUSTOMER_STATUS = "Kunde {customer} ist in der Kundenliste als «{status}» geführt. {note}"
MAX_SHOWN_CUSTOMERS = 4
REVIEW_CUSTOMER_QUESTION = "{question}"
REVIEW_EMPTY_LINE = "Leere Zeile «{description}» ohne Artikel und ohne Preis weggelassen; bitte prüfen, ob sie in die Offerte gehört"
REVIEW_GRAPHIC_LINE = (
    "Der Kunde wünscht Grafikvorschläge; sie sind kostenlos und stehen darum nicht als Position in der Offerte. "
    "Den Auftrag an die Grafik erstellt der Knopf «Layoutvorschlag» oben."
)
# A free line for graphic or layout proposals: bb makes them free of charge, so they are no position (Tim, 10.12.2026, R01).
_GRAPHIC_LINE = re.compile(r"grafik|graphic|layout|gestaltungsvorschl|visualisierung|druckvorschau|mockup|mock-up", re.IGNORECASE)
REFILL_LINE = re.compile(r"^\s*Minenfarbe:", re.MULTILINE)
REFILL_QUESTION = re.compile(r"minen?farbe|\bmine\b", re.IGNORECASE)
# Free lines the model sometimes makes from a rule or a word of the request instead of an article: an article number alone
# (e.g. «123_ABC_000») or customs, which the calculation adds itself.
_REFERENCE_ONLY = re.compile(r"^\d{3,}_\w+$")
CUSTOMS_WORDS = ("zoll", "verzollung", "einfuhr")
# Short is a name, not a described service («Zoll und Einfuhrabgaben», «Verzollung»).
MAX_EMPTY_LINE_CHARS = 40
# A word is a kind of article when at least this many shop titles have it, a tenth of them or more not as their first word (brands
# always stand first; see _article_kinds).
MIN_KIND_TITLES = 20
MIN_KIND_CHARS = 4
KIND_LATER_SHARE = 0.1
SALUTATION_FORMAT = "Guten Tag {title} {last_name}"
# The letter addresses the contact with Frau or Herr (Tim, 10.12.2026); a salutation without asks sales to add it.
SALUTATION_TITLE = re.compile(r"\b(Frau|Herr|Herrn)\b")
REVIEW_SALUTATION = "Anrede ohne Frau oder Herr: Bitte unter «Kunde» die Briefanrede ergänzen, z. B. «Guten Tag Frau Muster»."
# Several articles in the title: «A & B», «A, B & C» (Tim, 10.12.2026, as in the ERP offers).
TITLE_SEPARATOR = re.compile(r"\s+/\s+")
# Changing one of these prices the position again.
HINT_SETUPS = (
    "Die Veredelung ist nicht bei allen Farben gleich beschrieben (z. B. andere Druckfarbe). Die Einrichtekosten sind darum "
    "{count}-mal gerechnet, das Handling einmal; bitte prüfen."
)
PRICE_FIELDS = {
    "product_reference",
    "quantity",
    "finishing",
    "finishing_sides",
    "details",
    "color",
    "size",
    "supplier_article",
    "source",
    "component_edits",
}
FINISHING_FIELDS = {"finishing", "finishing_sides"}
# A new article takes its finishing away, but the finishing the customer asked for stays in the text.
ARTICLE_FIELDS = {"product_reference", "supplier_article", "source"}
# Changing one of these asks again whether a DB of 0 or below is meant (DraftPosition.margin_confirmed).
MARGIN_FIELDS = {
    "manual_price",
    "product_reference",
    "quantity",
    "finishing",
    "finishing_sides",
    "supplier_article",
    "source",
    "component_edits",
}
# Sources whose article is a supplier article read by the model (see SupplierArticleController), not a catalogue product.
SUPPLIER_SOURCES = {PositionSource.URL: SOURCE_URL, PositionSource.SUPPLIER_OFFER: SOURCE_OFFER}
# Value of the request that gives the sizes of a textile (key of the extraction configuration).
# Values of the request that give the colour of the article (keys of the extraction configuration).
COLOUR_FIELD_KEYS = ("artikelfarbe", "farbe", "colour")
ARTICLE_NUMBER_FIELD_KEYS = ("artikelnummer", "article_number")
# The colour line; once one colour is chosen the quote names only that colour (Tim, 01.12.2026), with the label the guide uses for one
# colour too («Farben: Weiss»). Drafts made before 08.12.2026 may still have «Farbe:».
COLOUR_LINE_PREFIX = "Farben:"
OLD_CHOSEN_COLOUR_LINE_PREFIX = "Farbe:"
# «Anweisung an das Tool» (see run_instruction): a line of the article text the instruction sets, «Label: value».
_TEXT_LINE = re.compile(r"^[^\W\d][^:]{0,40}:\s*\S")
QUESTION_UNKNOWN_POSITION = "Pos. {number} gibt es nicht; welche Position ist gemeint?"
QUESTION_COPY_ANCILLARY = "Pos. {number} sind Nebenkosten einer anderen Position und werden nicht kopiert."
NEW_POSITION_PREFIX = "new:"
QUESTION_MOVE_WHERE = "Wohin soll Pos. {number}?"
QUESTION_ADD_WHAT = "Welcher Artikel soll als neue Position dazukommen?"
NOTE_UNKNOWN_FINISHING = "Veredelung «{codes}» nicht gesetzt, die gibt es für diesen Artikel nicht"
INSTRUCTION_SYSTEM_PROMPT = (
    "You help a salesperson of bb trading werbeartikel ag, a Swiss supplier of promotional products, change the positions of a quote "
    "draft. The input is the salesperson's instruction (German, free text) and the positions as JSON: number as shown in the view, "
    "article number, text (title, then one «Label: value» line per attribute), details, quantity, unit, colour, size, the finishing "
    "codes it has, and ancillary true for a line of one-off costs. Online shop articles also list their colours, sizes and "
    "finishing_options (code and label). Carry out every part of the instruction that concerns the positions; the tool does the "
    "actions in the order given and saves them at once. Never price anything: the tool prices every position itself.\n"
    "Actions:\n"
    "- add: a new position. article_number when the instruction or a listed position names one, else search with a short German "
    "search text for the online shop (e.g. «Kaffeetasse Keramik»), else title for a free line. after_position: the number of the "
    "position it goes below, 0 for the top, null for the end. Set the other values the instruction gives.\n"
    "- copy: a new position made from position with the values given changed; the tool puts it right below the position. Use it when "
    "the instruction wants the article once more, e.g. in another quantity («Pos. 2 zusätzlich in 500 Stück»), colour or size.\n"
    "- update: position itself with the values given changed. article_number changes the article (the text of the new article "
    "follows).\n"
    "- move: position goes below after_position (0 for the top).\n"
    "- remove: position goes.\n"
    "- Every new position, made by add or copy, gets the next number after the listed positions and the new ones before it, in the "
    "order of the actions (with 3 listed positions the first new one is number 4, the second 5); later actions can use that number, "
    "e.g. to copy or change it.\n"
    "- Splitting a position into several (e.g. «mach aus Pos. 1 fünf Positionen mit den Grössen S, M, L, XL, 2XL»): update the "
    "position with the first value and copy it once for each further value, in the order given.\n"
    "Values (null keeps the position's value):\n"
    "- quantity, colour, unit. size: the size of a textile (e.g. «M»). Keep the quantity unless the instruction "
    "gives one; when it splits a quantity over sizes or colours, give each position its quantity. When the article lists colours "
    "or sizes, use its names (e.g. «XXL» when it lists XXL and the instruction says 2XL).\n"
    "- title: the new first line of the article text. text_lines: lines of the article text as «Label: value» with a capital letter "
    "after the colon, e.g. «Verpackung: Einzelbeutel», «Material: Baumwolle», «Details: Logo einfarbig»; each replaces the line of "
    "its label. A size or colour goes into size or colour, never into text_lines. details: the whole new details text (the "
    "customer-specific addition below the text), only when the instruction changes it; keep the lines of it the instruction does "
    "not touch.\n"
    "- finishing_codes: the finishing of an online shop article as codes from its finishing_options, one entry per print position "
    "(the same code twice for two positions of that technique), [] for no finishing, null to keep. For other articles write the "
    "finishing into text_lines («Veredelung: …»).\n"
    "Rules:\n"
    "- «alle Positionen» means every listed position except the lines with ancillary true.\n"
    "- rejected: a short German message for each part of the instruction that does not concern the positions (customer, address, "
    "header fields, terms, delivery time of the quote, reply mail, language, currency), e.g. «Kopfdaten ändert das Anweisungsfeld "
    "nicht, nur Positionen.» Prices and margins are set by the tool and the P-Konfig, never here: reject them too, e.g. «Preise "
    "rechnet das Tool selbst; bitte im P-Konfig anpassen.» Return no action for a rejected part.\n"
    "- questions: short German questions when a part is unclear or names a position that is not listed; return no action for it. "
    "Empty when all is clear."
)


# What a salesperson can set on a quote before it has positions, besides customer and header.
TYPED_FIELDS = ("title", "scope_of_work", "terms", "language", "currency")


class QuoteDraftController:
    """Keeps the quote draft the salesperson edits in the one-screen view (see QuoteDraft). The draft is made from the latest quote of the
    run the first time it is asked for; from then on every change goes into the draft and the positions are priced by code, not by the
    model. A reset, or an adjustment by the model, makes it again from the latest quote."""

    def __init__(
        self,
        extraction_database: ExtractionDatabase,
        quote_controller: QuoteController,
        # Lines whose reference starts with one of these come last (ancillary costs, postage; see QuoteTemplate.closing_line_prefixes).
        closing_line_prefixes: list[str] | None = None,
        # Gives a new quote number; used when a draft that started without a quote gets its first position.
        number_provider: Callable[[], str] | None = None,
        # Mail domains of the company itself; such a sender is not the customer (see QuoteTemplate.own_mail_domains).
        own_mail_domains: list[str] | None = None,
        # Finds shop articles close to a product the model could not find (see OnlineshopController.search); None gives no suggestions.
        shop_search: Callable[[str, float, int], Awaitable[list[ShopSearchResult]]] | None = None,
        # For the P-Konfig: the calculation of a position and the master data of shop articles; None shows no calculation.
        calculation_controller: QuoteCalculationController | None = None,
        onlineshop_controller: OnlineshopController | None = None,
        # Translates the customer documents when the quote goes out in another language; None leaves the texts German.
        translation_controller: TranslationController | None = None,
        # Prices positions from «URL mit Screenshot» and «Lieferantenofferte»; None leaves them without price.
        supplier_article_controller: SupplierArticleController | None = None,
        # The local lists of the enventa header fields (see ErpHeaderOptions); None or a missing file: no lists, default terms only.
        header_options_file: Path | None = None,
        # bb's staff list: the names for VK and ABW and the short signs the customer list uses for ABW.
        staff_directory: StaffDirectory | None = None,
        # The cost articles of the P-Konfig (see PkonfigArticle); None or a missing file: an empty list.
        pkonfig_articles_file: Path | None = None,
        # Reads the salesperson's «Anweisung an das Tool» (see plan_instruction); None: no instructions.
        llm: LLM | None = None,
        # bb's customer list: a new draft takes the customer whose e-mail, mail domain or company is the request's; None: typed in by hand.
        customer_directory: CustomerDirectory | None = None,
    ):
        self.extraction_database = extraction_database
        self.quote_controller = quote_controller
        self.closing_line_prefixes = [prefix for prefix in closing_line_prefixes or [] if prefix]
        self.number_provider = number_provider
        self.own_mail_domains = own_mail_domains or []
        self.shop_search = shop_search
        self.calculation_controller = calculation_controller
        self.onlineshop_controller = onlineshop_controller
        self.translation_controller = translation_controller
        self.supplier_article_controller = supplier_article_controller
        self.header_options_file = header_options_file
        self.staff_directory = staff_directory
        self.pkonfig_articles_file = pkonfig_articles_file
        self.llm = llm
        self.customer_directory = customer_directory
        self._kinds_cache: tuple[ShopIndex, set[str]] | None = None

    def get_pkonfig_articles(self) -> PkonfigArticles:
        if self.pkonfig_articles_file is None or not self.pkonfig_articles_file.is_file():
            return PkonfigArticles()
        return PkonfigArticles.model_validate_json(self.pkonfig_articles_file.read_text(encoding="utf-8"))

    # Read on every call, so a list changed in the file counts at once.
    def get_header_options(self) -> ErpHeaderOptions:
        options = (
            ErpHeaderOptions.model_validate_json(self.header_options_file.read_text(encoding="utf-8"))
            if self.header_options_file is not None and self.header_options_file.is_file()
            else ErpHeaderOptions()
        )
        members = self.staff_directory.members() if self.staff_directory is not None else []
        sales_reps, handlers = self.staff_directory.assigned_people() if self.staff_directory is not None else (set(), set())

        # The people of the areas, and whoever the assignments name from another one.
        def names_in(areas: list[str], assigned: set[str]) -> list[str]:
            wanted = {area.casefold() for area in areas}
            names = sorted({member.name for member in members if member.area.casefold() in wanted} | assigned, key=str.casefold)
            return names or options.staff

        codes = {member.code: member.name for member in members if member.code} | options.staff_codes
        return options.model_copy(
            update={
                "sales_reps": names_in(options.sales_rep_areas, sales_reps),
                "handlers": names_in(options.handler_areas, handlers),
                "people": sorted({member.name for member in members}, key=str.casefold),
                "staff_codes": codes,
            }
        )

    # Header fields left empty get the defaults (payment terms 30 days net, the usual delivery texts); shown, saved with the next change.
    def _with_header_defaults(self, draft: QuoteDraft) -> QuoteDraft:
        options = self.get_header_options()
        header = self._with_delivery_suggestion(draft, options)
        defaults = {
            "delivery_text_1": header.delivery_text_1 or options.default_delivery_text_1,
            "delivery_text_2": header.delivery_text_2 or options.default_delivery_text_2,
            "payment_terms": header.payment_terms or options.default_payment_terms,
            "status": header.status or options.default_status,
            "delivery_terms": header.delivery_terms or options.default_delivery_terms,
        }
        return draft.model_copy(update={"header": header.model_copy(update=defaults)})

    # Liefertext 1 from the shop's delivery time (Tim, 14.12.2026): the longest of the shop positions decides, the rules of the local
    # header options turn its days into a text. The tool's pick follows the positions until the salesperson chooses a text;
    # the note gives the reason either way.
    def _with_delivery_suggestion(self, draft: QuoteDraft, options: ErpHeaderOptions) -> DraftHeader:
        header = draft.header
        if not options.delivery_text_rules:
            return header
        # (days, reason) of every article; None where its delivery time is not known.
        times: list[tuple[DraftPosition, tuple[int, str] | None]] = []
        # What the times rest on, see DraftHeader.delivery_text_basis.
        basis: list[tuple] = [(DELIVERY_RULE,)]
        read_live = True
        for position in draft.positions:
            if position.type != QuoteLineType.PRODUCT or position.closing or position.ancillary_for:
                continue
            if position.source == PositionSource.SHOP and position.product_reference:
                if self.onlineshop_controller is None:
                    continue
                time = self.onlineshop_controller.delivery_time(
                    position.product_reference,
                    position.quantity,
                    position.finishing,
                    position.finishing_sides,
                    position.variant_text,
                )
                # The rules count calendar days. Not those until today's date in the shop: a quote opened later would change its text.
                # Nor the days the shop adds at the moment, while suppliers are on holiday (Tim, 29.12.2026); the note names them.
                days = _calendar_days(time.days - time.extra_days) if time is not None else 0
                times.append((position, (days, _shop_reason(time, position)) if time is not None else None))
                basis.append(
                    (position.product_reference, position.quantity, position.finishing, position.finishing_sides, position.variant_text)
                )
                read_live &= time is None or time.read_at is not None
            else:
                # A supplier's own delivery time (offer, URL) where it gives one (Tim, 14.12.2026: «wenn man es sieht direkt diese
                # nehmen wenn nicht bitte leerlassen und hinweisen»).
                given = position.supplier_article.delivery_time.strip() if position.supplier_article is not None else ""
                days = supplier_delivery_days(given, date.today())
                reason = _supplier_reason(given, position)
                if days is not None and PRODUCTION_WORD in given.casefold() and days < options.production_time_min_days:
                    days = options.production_time_min_days
                    reason += ", nur Produktionszeit"
                times.append((position, (days, reason) if days is not None else None))
                basis.append((position.product_reference, given))
        if not times:
            return header.model_copy(update={"delivery_text_note": ""})
        unknown = [position for position, time in times if time is None]
        if unknown:
            names = ", ".join(_position_name(position) for position in unknown)
            note = f"Lieferzeit unbekannt bei {names}: Liefertext 1 bitte selbst wählen."
            if header.delivery_text_auto:
                return header.model_copy(update={"delivery_text_1": "", "delivery_text_auto": False, "delivery_text_note": note})
            return header.model_copy(update={"delivery_text_note": note})
        days, reason = max((time for _, time in times if time is not None), key=lambda time: time[0])
        rule = next((rule for rule in options.delivery_text_rules if days <= rule.max_days), options.delivery_text_rules[-1])
        # The rule's limit instead of the weeks: «21 Tage (ca. 3 Wochen) → ca. 4 bis 6 Wochen» read like a mistake (Tim, 14.12.2026).
        limit = f"Regel bis {_days(rule.max_days)}" if days <= rule.max_days else f"mehr als {_days(rule.max_days)}"
        duration = "" if reason.endswith(", nur Produktionszeit") else f" = {_days(days)}, {limit}"
        note = f"{reason}{duration} → «{rule.text}»"
        if header.delivery_text_1 and not header.delivery_text_auto:
            return header.model_copy(update={"delivery_text_note": note})
        text, key = rule.text, hashlib.sha256(repr(basis).encode()).hexdigest()[:16]
        if header.delivery_text_1 and header.delivery_text_basis in ("", key):
            # The customer may have the quote already: opened on a later day it keeps its text, the note says what the shop shows now.
            text = header.delivery_text_1
            if not read_live and header.delivery_text_note:
                note = header.delivery_text_note
            elif text != rule.text:
                note = f"Text vom Erstellen der Offerte. Heute gilt: {note}"
        elif not read_live:
            # Without the shop the time is a guess from the export, picked again as soon as the shop can be read.
            key = UNREAD_BASIS
        changes = {"delivery_text_1": text, "delivery_text_auto": True, "delivery_text_note": note, "delivery_text_basis": key}
        return header.model_copy(update=changes)

    # The person who started the run is the VK, with the ABW who works with them (Tim, 15.12.2026); this comes before the VK and ABW of
    # the customer list. Without a person the fields stay as they are.
    def _with_creator(self, draft: QuoteDraft, created_by: str) -> QuoteDraft:
        if not created_by or draft.header.sales_rep:
            return draft
        handler = draft.header.handler or self._handler_for(created_by)
        return draft.model_copy(update={"header": draft.header.model_copy(update={"sales_rep": created_by, "handler": handler})})

    def _handler_for(self, sales_rep: str) -> str:
        handler = self.staff_directory.handler_for(sales_rep) if self.staff_directory is not None else None
        return handler.name if handler is not None else ""

    # A draft without customer number takes the customer of the list that fits the request (CustomerDirectory.match), as choosing it in
    # the customer field does: number, company and address from the list; e-mail and phone of the request stay, they are the contact's.
    # Header fields only where the draft has none yet; currency and language stay as the request has them.
    # The company the request itself names decides how sure that is, not one the list filled in.
    def _with_known_customer(self, draft: QuoteDraft, extraction: Extraction) -> QuoteDraft:
        if self.customer_directory is None:
            return draft
        if draft.customer.number:
            return self._with_customer_points(draft, _status_points(self.customer_directory.find(draft.customer.number)))
        email = draft.customer.email
        is_from_list = any(
            field.key in COMPANY_FIELD_KEYS and (field.evidence or "").startswith(LIST_EVIDENCE) for field in extraction.fields
        )
        company = "" if is_from_list else draft.customer.company or draft.customer_name
        match = self.customer_directory.recognise(email, company)
        found = match.customer
        if found is None:
            return self._with_customer_points(draft, _choice_points(match.candidates, company))
        customer = draft.customer.model_copy(
            update={
                key: value
                for key, value in {
                    "number": found.number,
                    "company": found.company,
                    "company_2": found.company_2,
                    "street": found.street,
                    "postal_city": found.postal_city,
                    "email": draft.customer.email or found.email,
                    "phone": draft.customer.phone or found.phone or found.mobile,
                }.items()
                if value
            }
        )
        # A house account of the list is no VK: the field stays empty and is asked for.
        is_person = self.staff_directory is None or not self.staff_directory.lacks_sales_rep(found.sales_rep)
        sales_rep = found.sales_rep if is_person else ""
        # An ABW the list names by a sign nobody has is the one who works with the VK.
        handler = self.get_header_options().staff_codes.get(found.handler, "") or self._handler_for(sales_rep)
        header = draft.header.model_copy(
            update={
                key: value
                for key, value in {"payment_terms": found.payment_terms, "sales_rep": sales_rep, "handler": handler}.items()
                if value and not getattr(draft.header, key)
            }
        )
        logger.info(
            f"Customer {found.number} taken from the customer list for the request of {draft.customer.email or draft.customer.company}"
        )
        points = _status_points(found)
        if match.only_domain:
            points.append(REVIEW_CUSTOMER_DOMAIN.format(email=email, customer=_customer_line(found)))
        # Anyone can write a known company's name into a mail, so sales looks at the sender before the quote goes out.
        elif email and not is_own_address(email, self.own_mail_domains) and not is_customer_address(found, email):
            points.append(REVIEW_SENDER.format(company=found.company, number=found.number, email=email))
        return self._with_customer_points(draft.model_copy(update={"customer": customer, "header": header}), points)

    def _with_customer_points(self, draft: QuoteDraft, points: list[str]) -> QuoteDraft:
        known = {item.text for item in draft.review_items}
        items = [
            ReviewItem(id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=text, about_customer=True)
            for text in points
            if text not in known
        ]
        return draft.model_copy(update={"review_items": [*draft.review_items, *items]}) if items else draft

    async def get_draft(self, extraction_id: str) -> QuoteDraft:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if extraction.draft is not None and not extraction.draft.outdated:
            # Drafts stored before the closing flag existed get it here.
            positions = [position.model_copy(update={"closing": self._is_closing(position)}) for position in extraction.draft.positions]
            draft = extraction.draft.model_copy(update={"positions": positions})
            if draft.reply_articles is None:
                draft = await self._with_current_title(extraction_id, extraction, draft)
            return self._with_header_defaults(draft)
        draft = await self._make_draft(extraction)
        # The reply mail was written for the quote of the model.
        draft = draft.model_copy(update={"reply_articles": article_names(draft)})
        if extraction.draft is not None and extraction.started_empty:
            draft = _with_request(extraction.draft, draft)
        elif extraction.draft is not None:
            kept = extraction.draft.customer
            customer = draft.customer.model_copy(
                update={"number": kept.number, "email": kept.email or draft.customer.email, "phone": kept.phone}
            )
            kept_items = [item for item in extraction.draft.review_items if item.kind == ReviewKind.NEW_MAIL and not item.resolved]
            draft = draft.model_copy(
                update={
                    "customer": customer,
                    "number": draft.number or extraction.draft.number,
                    "review_items": [*draft.review_items, *kept_items],
                    # A handover to the ERP stays on record when the draft is made again.
                    "erp_handovers": extraction.draft.erp_handovers,
                    # So do the header fields the salesperson set.
                    "header": extraction.draft.header,
                    # A reply written again for changed articles stays compared with those.
                    "reply_articles": extraction.draft.reply_articles
                    if extraction.draft.reply_articles is not None
                    else draft.reply_articles,
                }
            )
        return await self._save(extraction_id, self._with_known_customer(self._with_creator(draft, extraction.created_by), extraction))

    # Makes the draft again from the latest quote of the model; customer number, e-mail, phone and the ERP handovers stay.
    async def reset_draft(self, extraction_id: str) -> QuoteDraft:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if extraction.draft is not None:
            await self.extraction_database.save_draft(extraction_id, extraction.draft.model_copy(update={"outdated": True}))
        return await self.get_draft(extraction_id)

    async def update_draft(self, extraction_id: str, draft_update: QuoteDraftUpdate) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        changes = draft_update.model_dump(exclude_none=True, exclude={"customer", "header"})
        if draft_update.customer is not None:
            changes["customer"] = draft.customer.model_copy(update=draft_update.customer.model_dump(exclude_none=True))
            if self.customer_directory is not None and changes["customer"].number != draft.customer.number:
                # The salesperson chose the customer: the points about the one before are answered.
                others = [item for item in draft.review_items if not item.about_customer]
                points = _status_points(self.customer_directory.find(changes["customer"].number))
                changes["review_items"] = self._with_customer_points(draft.model_copy(update={"review_items": others}), points).review_items
        if draft_update.header is not None:
            header_changes = draft_update.header.model_dump(exclude_none=True)
            if "delivery_text_1" in header_changes:
                # The salesperson chose Liefertext 1: it stays, the tool no longer picks it.
                header_changes["delivery_text_auto"] = False
            if "sales_rep" in header_changes and "handler" not in header_changes:
                # Another VK brings their ABW, unless the ABW was chosen by hand.
                handler = self._handler_for(header_changes["sales_rep"])
                if handler and draft.header.handler in ("", self._handler_for(draft.header.sales_rep)):
                    header_changes["handler"] = handler
            changes["header"] = draft.header.model_copy(update=header_changes)
        saved = await self._save(extraction_id, draft.model_copy(update=changes), positions_changed=False)
        # Another language: the texts are translated right away, so the PDF preview that follows is quick.
        if self.translation_controller is not None and draft_update.language is not None and draft_update.language != draft.language:
            await self.translation_controller.translate_draft(extraction_id)
            return await self.get_draft(extraction_id)
        return saved

    async def add_position(self, extraction_id: str, position_input: DraftPositionInput) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        values = position_input.model_dump(exclude={"source", "index", "review_item_id"})
        article = position_input.supplier_article
        if article is not None and not position_input.description.strip():
            # A supplier article brings its text in bb's structure (title, then one attribute per line).
            values["description"] = article.description()
        if article is not None:
            values["details"] = _with_finishing_text(position_input.details, article.finishing_text, replace=False)
        # The product of the request that was not found and that this position is: it is done, and its quantity counts.
        item = self._answered_item(draft, position_input)
        if position_input.quantity is None:
            values["quantity"] = await self._supplier_quantity(extraction_id, draft, article, item) if article is not None else 1
        position = DraftPosition(id=generate_id(), source=position_input.source, type=QuoteLineType.EXTRA, **values)
        if position.finishing and not finishing_lines(position.details):
            without = position.model_copy(update={"finishing": "", "finishing_sides": 0})
            position = position.model_copy(update={"details": self._finishing_details(draft, without, position)})
        description_given = bool(position_input.description.strip()) or article is not None
        position = await self._price(position, reference_changed=True, description_given=description_given)
        positions = list(draft.positions)
        index = position_input.index if position_input.index is not None else self._closing_index(positions)
        positions.insert(min(index, len(positions)), position)
        changes: dict = {"positions": positions}
        item = item or self._item_named(draft, _first_line(position.description), position.source)
        if item is not None:
            changes["review_items"] = _resolve(draft, item.id, True)
            if item.customer_note and item.customer_note not in draft.customer_notes:
                changes["customer_notes"] = [*draft.customer_notes, item.customer_note]
        # A draft that started without a quote (details were missing) gets its number with its first position.
        if not draft.number and self.number_provider is not None:
            changes["number"] = self.number_provider()
        return await self._save(extraction_id, draft.model_copy(update=changes))

    # The open point «Kein Shopartikel gefunden» a new position answers: the one it was added from, the one that names the same kind of
    # article, or the only one there is when a supplier article is entered («Tech Gadget» in the request).
    def _answered_item(self, draft: QuoteDraft, position_input: DraftPositionInput) -> ReviewItem | None:
        if position_input.review_item_id is not None:
            _resolve(draft, position_input.review_item_id, True)
            return next(item for item in draft.review_items if item.id == position_input.review_item_id)
        article = position_input.supplier_article
        if article is None:
            return None
        named = self._item_named(draft, article.name, position_input.source)
        missing = _open_missing(draft)
        return named or (missing[0] if len(missing) == 1 else None)

    def _item_named(self, draft: QuoteDraft, name: str, source: PositionSource) -> ReviewItem | None:
        if source == PositionSource.MANUAL or not name:
            return None
        kinds = self._article_kinds()
        return next((item for item in _open_missing(draft) if same_kind(_missing_name(item), name, kinds)), None)

    # The quantity of a supplier article nobody typed one for (Tim, 21.12.2026): what the customer asked for, at least the smallest
    # quantity the supplier shows a price for; without a request for it the one quantity on the supplier's page, else the quantity of the
    # quote's first article.
    async def _supplier_quantity(
        self, extraction_id: str, draft: QuoteDraft, article: SupplierArticleData, item: ReviewItem | None
    ) -> float:
        tiers = [tier.from_quantity for tier in article.price_tiers if tier.from_quantity > 1]
        lowest = max(article.min_quantity or 0, min(tiers) if len(tiers) == len(article.price_tiers) and tiers else 0)
        if item is not None and item.quantity > 0:
            return max(item.quantity, lowest)
        if len(article.price_tiers) == 1 and lowest:
            return lowest
        first = next((position.quantity for position in draft.positions if not position.closing and not position.ancillary_for), 0)
        if not first:
            extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
            values = {field.key: str(field.value).strip() for field in extraction.fields if field.value not in (None, "")}
            asked = _first(values, QUANTITY_FIELD_KEYS)
            first = float(asked) if re.fullmatch(r"\d+(?:\.\d+)?", asked) else 0
        return max(first or DEFAULT_QUANTITY, lowest)

    async def update_position(self, extraction_id: str, position_id: str, position_update: DraftPositionUpdate) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        index = _find_index(draft, position_id)
        position = draft.positions[index]
        changes = position_update.model_dump(exclude_none=True, exclude={"clear_manual_price", "supplier_article", "component_edits"})
        if position_update.component_edits is not None:
            changes["component_edits"] = position_update.component_edits
        if position_update.clear_manual_price:
            changes["manual_price"] = None
        if position_update.supplier_article is not None:
            # A supplier article brings its number, text and colours; the source says where it was read from.
            article = position_update.supplier_article
            changes.update(
                supplier_article=article,
                source=position_update.source if position_update.source in SUPPLIER_SOURCES else PositionSource.URL,
                product_reference=article.reference or None,
                description=position_update.description or article.description(),
                details=(
                    position_update.details
                    if position_update.details is not None
                    else _with_finishing_text(position.details, article.finishing_text, replace=False)
                ),
                color="",
                size="",
                finishing="",
                finishing_sides=0,
            )
        elif "product_reference" in changes or position_update.source not in (None, *SUPPLIER_SOURCES):
            # Back to the shop, a price list or a free line: the supplier article goes.
            changes["supplier_article"] = None
        if position.ancillary_for and position_update.component_edits is not None:
            # The position of the one-off costs carries the ERP article of its row (a new EK in the P-Konfig gives another step).
            row = next((edit for edit in position_update.component_edits if edit.key == OWN_ROW_KEY), None)
            if row is not None and row.reference.strip() and row.reference != (position.product_reference or ""):
                changes["product_reference"] = row.reference
                changes.setdefault("description", row.label)
        changed_fields = {key for key, value in changes.items() if getattr(position, key) != value}
        if changed_fields & FINISHING_FIELDS and "details" not in changes and not changed_fields & ARTICLE_FIELDS:
            # The finishing line follows the finishing (Tim, 15.12.2026); a text sent along was checked by the salesperson and stays.
            changes["details"] = self._finishing_details(draft, position, position.model_copy(update=changes))
        if changed_fields & MARGIN_FIELDS and position_update.margin_confirmed is None:
            changes["margin_confirmed"] = False
        if "color" in changed_fields and "description" not in changed_fields:
            # A chosen colour replaces the article's colour list in the text; back to the standard colour, the list returns.
            changes["description"] = await self._description_with_colour(position, changes["color"])
        updated = position.model_copy(update=changes)
        if changed_fields & PRICE_FIELDS:
            reference_changed = "product_reference" in changed_fields
            updated = await self._price(updated, reference_changed=reference_changed, description_given="description" in changed_fields)
        positions = list(draft.positions)
        positions[index] = updated
        if position_update.colours_together is not None:
            positions = [
                other.model_copy(update={"colours_together": position_update.colours_together})
                if other.source == PositionSource.SHOP and other.product_reference == updated.product_reference
                else other
                for other in positions
            ]
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # Prices a position again without a change of its own, e.g. after a local extension changed the rows it adds to the P-Konfig.
    async def reprice_position(self, extraction_id: str, position_id: str) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        index = _find_index(draft, position_id)
        positions = list(draft.positions)
        positions[index] = await self._price(positions[index], reference_changed=False, description_given=True)
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # The P-Konfig of a position: its calculation with the tried values (colour, quantity, finishing), the shop's master data and a
    # suggestion for the text. Nothing is saved; the P-Konfig saves with update_position when the salesperson takes it over.
    async def configure_position(
        self, extraction_id: str, position_id: str, request: PositionConfigurationRequest
    ) -> PositionConfiguration:
        configuration = await self._configure_position(extraction_id, position_id, request)
        position = configuration.position
        article = position.supplier_article if position.source in SUPPLIER_SOURCES else None
        check = (
            self.supplier_article_controller.source_check(article, position.quantity)
            if article is not None and self.supplier_article_controller is not None
            else None
        )
        return configuration.model_copy(update={"supplier_notes": self._supplier_notes(configuration), "source_check": check})

    # What bb notes about the suppliers of the position in the supplier list (Incoterms, delivery, ordering; Tim, 10.12.2026): the
    # article's supplier first, then the finishers, each once.
    def _supplier_notes(self, configuration: PositionConfiguration) -> list[SupplierNote]:
        directory = self.supplier_article_controller.supplier_directory if self.supplier_article_controller is not None else None
        if directory is None:
            return []
        numbers = []
        article = configuration.position.supplier_article
        if article is not None:
            numbers.append(article.supplier_number.strip())
        components = configuration.calculation.components if configuration.calculation is not None else []
        numbers += [component.supplier.strip() for component in components if component.group == ComponentGroup.ARTICLE]
        numbers += [component.supplier.strip() for component in components if component.group == ComponentGroup.FINISHING]
        notes = []
        for number in dict.fromkeys(number for number in numbers if number):
            supplier = directory.find(number)
            if supplier is not None and supplier.memo:
                notes.append(SupplierNote(number=supplier.number, name=supplier.name, memo=supplier.memo))
        return notes

    async def _configure_position(
        self, extraction_id: str, position_id: str, request: PositionConfigurationRequest
    ) -> PositionConfiguration:
        draft = await self.get_draft(extraction_id)
        position = draft.positions[_find_index(draft, position_id)]
        changes = request.model_dump(exclude_none=True, exclude={"component_edits"})
        if request.component_edits is not None:
            changes["component_edits"] = request.component_edits
        tried = position.model_copy(update=changes)
        order = _order_quantities([tried if other.id == position.id else other for other in draft.positions])[
            _find_index(draft, position_id)
        ]
        tried = tried.model_copy(update={"tier_quantity": order.tier, "setup_quantity": order.setup})
        configuration = await self._tried_configuration(position, tried, changes)
        shop = self.onlineshop_controller
        regenerated = configuration.suggested_details
        if configuration.article is not None and shop is not None and tried.finishing:
            regenerated = shop.finishing_details(
                (tried.product_reference or "").strip(), tried.finishing, tried.finishing_sides, tried.details, _logo(draft, position)
            )
        return configuration.model_copy(
            update={"suggested_details": regenerated, "finishing_details": self._finishing_details(draft, position, tried)}
        )

    # The details of a position whose finishing was changed: the finishing lines say what is chosen now. Back to the saved finishing
    # brings its saved lines back; without the shop's techniques the details stay.
    def _finishing_details(self, draft: QuoteDraft, saved: DraftPosition, changed: DraftPosition) -> str:
        if (changed.finishing, changed.finishing_sides) == (saved.finishing, saved.finishing_sides):
            return with_finishing_lines(changed.details, finishing_lines(saved.details))
        if self.onlineshop_controller is None:
            return changed.details
        return self.onlineshop_controller.finishing_details(
            (changed.product_reference or "").strip(), changed.finishing, changed.finishing_sides, changed.details, _logo(draft, saved)
        )

    async def _tried_configuration(self, position: DraftPosition, tried: DraftPosition, changes: dict) -> PositionConfiguration:
        if {key for key, value in changes.items() if getattr(position, key) != value} & PRICE_FIELDS:
            tried = await self._price(tried, reference_changed=False, description_given=True)
        calculation = self._calculation(tried)
        if tried.supplier_article is not None and tried.source in SUPPLIER_SOURCES:
            return PositionConfiguration(
                position=tried,
                calculation=calculation,
                suggested_description=tried.supplier_article.description(),
                suggested_details=_with_finishing_text(tried.details, tried.supplier_article.finishing_text, replace=True),
            )
        reference = (tried.product_reference or "").strip()
        if not reference:
            return PositionConfiguration(
                position=tried, calculation=calculation, suggested_description=tried.description, suggested_details=tried.details
            )
        shop = self.onlineshop_controller
        article = shop.article_info(reference, tried.variant_text) if shop is not None else None
        product = await self.quote_controller.find_product(reference)
        description = _with_colour(offer_text(product.description), tried.color) if product is not None else tried.description
        return PositionConfiguration(
            position=tried, calculation=calculation, article=article, suggested_description=description, suggested_details=tried.details
        )

    async def update_review_item(self, extraction_id: str, item_id: str, resolved: bool) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        return await self._save(
            extraction_id, draft.model_copy(update={"review_items": _resolve(draft, item_id, resolved)}), positions_changed=False
        )

    async def delete_position(self, extraction_id: str, position_id: str) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        deleted = draft.positions[_find_index(draft, position_id)]
        # An article goes with the position of its one-off costs; without that position the costs go back into the article.
        dropped = {deleted.id} | {position.id for position in draft.positions if position.ancillary_for == deleted.id}
        positions = []
        for position in draft.positions:
            if position.id in dropped:
                continue
            if position.id == deleted.ancillary_for:
                position = await self._price(
                    position.model_copy(update={"ancillary_shown": False}), reference_changed=False, description_given=True
                )
            positions.append(position)
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # «Nebenkosten ausweisen» (Tim, 03.12.2026): the one-off costs leave the article's P-Konfig and price and become a position of their
    # own right below it, each article its own: EK what the suppliers charge, VP the next higher step of the ERP articles (see
    # QuoteCalculationController.ancillary_charge). Deleting that position puts the costs back into the article.
    async def show_ancillary(self, extraction_id: str, position_id: str) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        index = _find_index(draft, position_id)
        article = draft.positions[index]
        if article.ancillary_shown or article.ancillary_for:
            raise ConflictError("The one-off costs of this position are already shown on their own")
        calculation = self._calculation(article)
        rows = [row for row in calculation.components if is_ancillary(row)] if calculation is not None else []
        if not rows or self.calculation_controller is None:
            raise ConflictError("The position has no one-off costs to show")
        charge = self.calculation_controller.ancillary_charge(rows, article.quantity)
        position = DraftPosition(
            id=generate_id(),
            source=PositionSource.MANUAL,
            type=QuoteLineType.EXTRA,
            product_reference=charge.reference or None,
            description=charge.label,
            quantity=1,
            unit=ANCILLARY_UNIT,
            ancillary_for=article.id,
            ancillary_purchase=charge.purchase_price,
            component_edits=[_ancillary_row(charge, rows, article.quantity)],
        )
        position = await self._price(position, reference_changed=True, description_given=True)
        shown = await self._price(article.model_copy(update={"ancillary_shown": True}), reference_changed=False, description_given=True)
        positions = list(draft.positions)
        positions[index] = shown
        positions.insert(index + 1, position)
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}))

    # The ids must be exactly those of the draft, in the new order.
    async def order_positions(self, extraction_id: str, order: DraftPositionOrder) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        positions_by_id = {position.id: position for position in draft.positions}
        if sorted(order.position_ids) != sorted(positions_by_id):
            raise ConflictError("The new order must name every position of the draft exactly once")
        positions = [positions_by_id[position_id] for position_id in order.position_ids]
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions}), positions_changed=False)

    # «Anweisung an das Tool» (Tim, 09.12.2026: «alles beliebig mögliche schreiben … aber nur positionsbezogene Anweisungen», «und das
    # dann auch so passiert»): the model turns the salesperson's free text into actions on the positions (add, copy, change, move,
    # remove) and the tool does them at once, through the same steps as a change by hand, so the P-Konfig and the price formula price
    # the positions as always; the model sees no price. What does not concern the positions is rejected with a short message. When a
    # step fails, the draft stays as it was.
    async def run_instruction(self, extraction_id: str, instruction: DraftInstruction) -> InstructionResult:
        if self.llm is None:
            raise ConflictError("No model is set up for instructions")
        draft = await self.get_draft(extraction_id)
        shown = [position for position in draft.positions if not position.closing]
        content = json.dumps(
            {
                "instruction": instruction.text.strip(),
                "positions": [self._instruction_position(number, position) for number, position in enumerate(shown, start=1)],
            },
            ensure_ascii=False,
        )
        result = await self.llm.generate_json(
            messages=[LLMMessage(role=LLMRole.SYSTEM, content=INSTRUCTION_SYSTEM_PROMPT), LLMMessage(role=LLMRole.USER, content=content)],
            json_schema=_instruction_schema(),
            schema_name="draft_instruction",
        )
        questions = _texts(result.get("questions"))
        rejected = _texts(result.get("rejected"))
        actions = []
        for raw in result.get("actions") or []:
            added = sum(bool(action.new_id) for action in actions)
            action, question = _instruction_action(raw, shown, added)
            if question:
                questions.append(question)
            if action is not None:
                actions.append(action)
        if not actions:
            return InstructionResult(draft=draft, questions=questions, rejected=rejected)
        original = draft
        changes: list[str] = []
        not_orderable: list[str] = []
        try:
            last_copy: dict[str, str] = {}
            created: dict[str, str] = {}
            for planned in actions:
                before = draft
                # A new position named by its number: the id it got when it was added.
                action = planned.model_copy(
                    update={
                        "position_id": created.get(planned.position_id, planned.position_id),
                        "after_id": created.get(planned.after_id or "", planned.after_id),
                    }
                )
                if action.kind == InstructionActionKind.REMOVE:
                    continue
                if action.position_id.startswith(NEW_POSITION_PREFIX):
                    continue
                if action.kind == InstructionActionKind.UPDATE:
                    draft, done = await self._apply_changes(extraction_id, action.position_id, action)
                    # A position that was already below the minimum (typed in by hand) keeps its other changes.
                    refusal = self._not_orderable(draft, action.position_id)
                    if refusal and not self._not_orderable(before, action.position_id):
                        draft = await self._save(extraction_id, before, positions_changed=False)
                        not_orderable.append(refusal)
                    elif done:
                        changes.append(f"Pos. {action.position_number} geändert: {', '.join(done)}")
                elif action.kind == InstructionActionKind.COPY:
                    draft, copy_id = await self._copy_position(extraction_id, action.position_id, last_copy.get(action.position_id))
                    draft, done = await self._apply_changes(extraction_id, copy_id, action)
                    if refusal := self._not_orderable(draft, copy_id):
                        draft = await self._save(extraction_id, before, positions_changed=False)
                        not_orderable.append(refusal)
                        continue
                    last_copy[action.position_id] = copy_id
                    created[planned.new_id] = copy_id
                    changes.append(f"Pos. {action.position_number} kopiert" + (f": {', '.join(done)}" if done else ""))
                elif action.kind == InstructionActionKind.ADD:
                    draft, new_id = await self._add_from_instruction(extraction_id, action)
                    follow = action.model_copy(update={"quantity": None, "product_reference": None})
                    draft, done = await self._apply_changes(extraction_id, new_id, follow)
                    if refusal := self._not_orderable(draft, new_id):
                        draft = await self._save(extraction_id, before, positions_changed=False)
                        not_orderable.append(refusal)
                        continue
                    created[planned.new_id] = new_id
                    added = draft.positions[_find_index(draft, new_id)]
                    label = _first_line(added.description) + (f" ({added.product_reference})" if added.product_reference else "")
                    changes.append(f"Neue Position: {label}, Menge {added.quantity:g}" + (f"; {', '.join(done)}" if done else ""))
                elif action.kind == InstructionActionKind.MOVE:
                    draft = await self._move_position(extraction_id, action.position_id, action.after_id or "")
                    place = "an den Anfang" if not action.after_id else f"unter Pos. {action.after_number}"
                    changes.append(f"Pos. {action.position_number} verschoben {place}")
            for planned in actions:
                action = planned.model_copy(update={"position_id": created.get(planned.position_id, planned.position_id)})
                if action.kind == InstructionActionKind.REMOVE and any(position.id == action.position_id for position in draft.positions):
                    draft = await self.delete_position(extraction_id, action.position_id)
                    changes.append(f"Pos. {action.position_number} entfernt")
            draft, tidied = await self._tidied_tiers(extraction_id, draft)
            changes += tidied
            if not_orderable:
                items = [ReviewItem(id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=text) for text in not_orderable]
                draft = await self._save(
                    extraction_id, draft.model_copy(update={"review_items": [*draft.review_items, *items]}), positions_changed=False
                )
        except Exception:
            await self.extraction_database.save_draft(extraction_id, original)
            raise
        return InstructionResult(draft=draft, changes=changes, questions=questions, rejected=[*rejected, *not_orderable])

    # After an instruction the quantities of each version of an article stand together and ascending, where the version first
    # appears, and a position that repeats a version with a quantity it already has goes (Tim, 23.12.2026: «auch wenn die anweisung
    # später kommt, sollen die staffelmengen korrekt geordnet sein und es darf keine doppelten mengen … geben»). The position of an
    # article's one-off costs moves with it.
    async def _tidied_tiers(self, extraction_id: str, draft: QuoteDraft) -> tuple[QuoteDraft, list[str]]:
        heads = [position for position in draft.positions if not position.ancillary_for]
        order, repeated = tier_order([position.to_quote_line() for position in heads])
        changes = []
        shown = [position for position in draft.positions if not position.closing]
        numbers = {position.id: number for number, position in enumerate(shown, start=1)}
        for index in sorted(repeated, reverse=True):
            position = heads[index]
            draft = await self.delete_position(extraction_id, position.id)
            changes.append(
                f"Pos. {numbers.get(position.id, index + 1)} entfernt: gleiche Ausführung und Menge {position.quantity:g} wie darüber"
            )
        kept = {position.id for position in draft.positions}
        attached: dict[str, list[DraftPosition]] = {}
        for position in draft.positions:
            if position.ancillary_for:
                attached.setdefault(position.ancillary_for, []).append(position)
        ordered = [heads[index] for index in order if heads[index].id in kept]
        if [position.id for position in ordered] == [position.id for position in draft.positions if not position.ancillary_for]:
            return draft, changes
        ids = [item.id for position in ordered for item in [position, *attached.pop(position.id, [])]]
        ids += [position.id for rest in attached.values() for position in rest]
        if ids != [position.id for position in draft.positions]:
            draft = await self.order_positions(extraction_id, DraftPositionOrder(position_ids=ids))
            changes.append("Staffelmengen aufsteigend geordnet")
        return draft, changes

    # The tool makes no shop position the shop would not sell (Tim, 23.12.2026): a quantity below the article's minimum or below the
    # minimum of its finishing is not taken, the salesperson gets the reason under «Zu prüfen». Several colours together count with
    # their total (tier_quantity).
    def _not_orderable(self, draft: QuoteDraft, position_id: str) -> str:
        position = next((position for position in draft.positions if position.id == position_id), None)
        shop = self.onlineshop_controller
        if shop is None or position is None or position.source != PositionSource.SHOP or not position.product_reference:
            return ""
        minimum = shop.orderable_minimum(position.product_reference, position.finishing, position.finishing_sides, position.variant_text)
        if not minimum or max(position.quantity, position.tier_quantity) >= minimum:
            return ""
        return (
            f"{_first_line(position.description)}: {position.quantity:g} Stk. nicht übernommen, im Onlineshop erst ab "
            f"{minimum:g} Stk. bestellbar (mit dieser Veredelung)."
        )

    # What the model sees of a position: no price, no purchase price; a shop article also with its colours, sizes and finishings.
    def _instruction_position(self, number: int, position: DraftPosition) -> dict:
        listed: dict = {
            "number": number,
            "article_number": position.product_reference or "",
            "text": position.description,
            "details": position.details,
            "quantity": position.quantity,
            "unit": position.unit,
            "colour": position.color,
            "size": position.size,
            "finishing_codes": _finishing_codes(position.finishing, position.finishing_sides),
            "ancillary": bool(position.ancillary_for),
        }
        options = self._shop_options(position.product_reference)
        if options is not None:
            listed["colours"] = options.colours
            listed["sizes"] = options.sizes
            listed["finishing_options"] = [{"code": finishing.code, "label": finishing.label} for finishing in options.finishings]
        return listed

    def _shop_options(self, reference: str | None) -> ShopArticleOptions | None:
        if self.onlineshop_controller is None or not (reference or "").strip():
            return None
        return self.onlineshop_controller.article_options((reference or "").strip())

    # A new position from an instruction: the article named, else the closest shop article to the search text, else a free line.
    async def _add_from_instruction(self, extraction_id: str, action: InstructionAction) -> tuple[QuoteDraft, str]:
        draft = await self.get_draft(extraction_id)
        reference = action.product_reference
        quantity = action.quantity or next((position.quantity for position in draft.positions if not position.closing), 1)
        if not reference and action.search and self.shop_search is not None:
            found = await self.shop_search(action.search, quantity, 1)
            reference = found[0].product_reference if found else None
        description = "" if reference else action.title or action.search or ""
        index = None if action.after_id is None else self._index_below(draft.positions, action.after_id)
        before = {position.id for position in draft.positions}
        draft = await self.add_position(
            extraction_id, DraftPositionInput(product_reference=reference, description=description, quantity=quantity, index=index)
        )
        new_id = next(position.id for position in draft.positions if position.id not in before and not position.closing)
        return draft, new_id

    # The index right below a position and the position of its one-off costs; "" is the top.
    def _index_below(self, positions: list[DraftPosition], position_id: str) -> int:
        index = next((index for index, position in enumerate(positions) if position.id == position_id), None)
        if index is None:
            return 0
        index += 1
        while index < len(positions) and positions[index].ancillary_for == position_id:
            index += 1
        return index

    # Moves the position, with the position of its one-off costs, below another one ("" for the top).
    async def _move_position(self, extraction_id: str, position_id: str, after_id: str) -> QuoteDraft:
        draft = await self.get_draft(extraction_id)
        block = [position for position in draft.positions if position.id == position_id or position.ancillary_for == position_id]
        if after_id in {position.id for position in block}:
            return draft
        rest = [position for position in draft.positions if position not in block]
        index = self._index_below(rest, after_id) if after_id else 0
        order = [position.id for position in [*rest[:index], *block, *rest[index:]]]
        return await self.order_positions(extraction_id, DraftPositionOrder(position_ids=order))

    # A copy of the position (its P-Konfig too) right below it, below the copies made of it before and below the position of its
    # one-off costs; the copy carries its one-off costs in its own price.
    async def _copy_position(self, extraction_id: str, position_id: str, after_id: str | None) -> tuple[QuoteDraft, str]:
        draft = await self.get_draft(extraction_id)
        positions = list(draft.positions)
        source = positions[_find_index(draft, position_id)]
        anchor = after_id if after_id is not None and any(position.id == after_id for position in positions) else position_id
        copy = source.model_copy(
            update={
                "id": generate_id(),
                "ancillary_shown": False,
                "ancillary_for": "",
                "ancillary_purchase": None,
                "margin_confirmed": False,
            },
            deep=True,
        )
        if source.ancillary_shown:
            copy = await self._price(copy, reference_changed=False, description_given=True)
        positions.insert(self._index_below(positions, anchor), copy)
        return await self._save(extraction_id, draft.model_copy(update={"positions": positions})), copy.id

    # The values of an instruction action on one position; returns the draft and what changed, for the message in the view. A size also
    # goes into the article text as «Grösse Textilien: M» (Tim, 09.12.2026), so the positions of a split print apart («Ausführung wie
    # oben, jedoch: …»). Another article comes first, as when the source is switched by hand, then the other values.
    async def _apply_changes(self, extraction_id: str, position_id: str, action: InstructionAction) -> tuple[QuoteDraft, list[str]]:
        draft = await self.get_draft(extraction_id)
        position = draft.positions[_find_index(draft, position_id)]
        done: list[str] = []
        reference = (action.product_reference or "").strip()
        if reference and reference != (position.product_reference or ""):
            switch = DraftPositionUpdate(product_reference=reference, color="", size="", finishing="", finishing_sides=0)
            draft = await self.update_position(extraction_id, position_id, switch)
            position = draft.positions[_find_index(draft, position_id)]
            done.append(f"Artikel {reference}")
        update = DraftPositionUpdate()
        if action.quantity is not None and action.quantity != position.quantity:
            update.quantity = action.quantity
            done.append(f"Menge {action.quantity:g}")
        if action.unit is not None and action.unit != position.unit:
            update.unit = action.unit
            done.append(f"Einheit {action.unit}")
        if action.color is not None and action.color != position.color:
            update.color = action.color
            done.append(f"Farbe {action.color}")
        if action.size is not None and action.size != position.size:
            update.size = action.size
            done.append(f"Grösse {action.size}")
        description = position.description
        if update.color is not None:
            description = await self._description_with_colour(position, update.color)
        if action.title is not None and action.title != _first_line(description):
            lines = description.splitlines() or [""]
            description = "\n".join([action.title, *lines[1:]])
            done.append(f"Titel «{action.title}»")
        lines = list(action.text_lines)
        done.extend(lines)
        if update.size is not None:
            lines.append(f"{TEXTILE_SIZE_LABEL}: {update.size}")
        if lines:
            description = _with_text_lines(description, lines)
        if description != position.description:
            update.description = description
        details = action.details if action.details is not None and action.details.strip() != position.details.strip() else None
        if details is not None:
            done.append("Details")
        if action.finishing_codes is not None:
            options = self._shop_options(position.product_reference)
            known = {finishing.code: finishing.label for finishing in options.finishings} if options is not None else {}
            unknown = [code for code in action.finishing_codes if code not in known]
            if unknown:
                done.append(NOTE_UNKNOWN_FINISHING.format(codes=", ".join(unknown)))
            elif _finishing_codes(position.finishing, position.finishing_sides) != action.finishing_codes:
                update.finishing, update.finishing_sides = _finishing_values(action.finishing_codes)
                changed = {"finishing": update.finishing, "finishing_sides": update.finishing_sides}
                changed["details"] = details if details is not None else position.details
                details = self._finishing_details(draft, position, position.model_copy(update=changed))
                labels = [known[code] for code in action.finishing_codes]
                done.append(f"Veredelung {' + '.join(labels)}" if labels else "ohne Veredelung")
        if details is not None:
            update.details = details
        if not update.model_dump(exclude_none=True, exclude={"clear_manual_price"}):
            return draft, done
        return await self.update_position(extraction_id, position_id, update), done

    # After a change of the positions the one-off costs are brought in line (see _ancillary_lines).
    async def _save(self, extraction_id: str, draft: QuoteDraft, positions_changed: bool = True) -> QuoteDraft:
        if positions_changed:
            draft = draft.model_copy(
                update={
                    "positions": await self._ancillary_lines(await self._with_order_tiers(list(draft.positions))),
                    "title": await self._title_for(extraction_id, draft),
                }
            )
        draft = draft.model_copy(update={"positions": await self._postage_line(draft)})
        # The Liefertext is saved with the positions it was picked for, so it stays when the quote is opened on a later day.
        draft = draft.model_copy(update={"header": self._with_delivery_suggestion(draft, self.get_header_options())})
        extraction = await self.extraction_database.save_draft(extraction_id, draft)
        assert extraction.draft is not None
        return self._with_header_defaults(extraction.draft)

    # A draft stored before titles followed the articles (21.12.2026; such a draft has no reply_articles yet) gets its title checked the
    # next time it is opened (Tim, 22.12.2026): compared are the articles the model wrote the title for and the draft's articles now, as
    # for a change. Articles that stayed keep their words in the title; a title written by hand stays.
    async def _with_current_title(self, extraction_id: str, extraction: Extraction, draft: QuoteDraft) -> QuoteDraft:
        quote = extraction.adjustments[-1].quote if extraction.adjustments else extraction.quote
        if quote is None or draft.title != _joined_title(quote.title):
            return draft
        lines = [
            line for line in quote.lines if line.type == QuoteLineType.PRODUCT and not self._is_closing_reference(line.product_reference)
        ]
        references = {line.product_reference for line in lines if line.product_reference}
        texts = {_first_line(line.description) for line in lines}
        articles = [
            position
            for position in draft.positions
            if position.source != PositionSource.MANUAL and not position.closing and not position.ancillary_for
        ]
        stayed = [
            _first_line(position.description)
            for position in articles
            if (position.product_reference and position.product_reference in references) or _first_line(position.description) in texts
        ]
        now = {position.product_reference for position in articles if position.product_reference}
        now_texts = {_first_line(position.description) for position in articles}
        gone = [
            _first_line(line.description)
            for line in lines
            if not (line.product_reference and line.product_reference in now) and _first_line(line.description) not in now_texts
        ]
        after = _titled_articles(draft.positions)
        before = [name for name in [*stayed, *gone] if name]
        # A model quote without articles (all were missing) named them only in its title: the articles found since take its place.
        title = followed_title("" if not lines else draft.title, before, after, always=True, kinds=self._article_kinds())
        if not title or title == draft.title:
            return draft
        logger.info(f"Title of the older quote {draft.number or extraction_id} follows its articles: «{title}»")
        saved = await self.extraction_database.save_draft(extraction_id, draft.model_copy(update={"title": title}))
        return saved.draft or draft

    # The colours of an article ordered together share the price tier of their total (Tim, 21.12.2026): when a quantity, a colour or the
    # finishing of one changes, or one comes or goes, the others are priced again.
    async def _with_order_tiers(self, positions: list[DraftPosition]) -> list[DraftPosition]:
        changed = []
        orders: dict[tuple[str, float], list[DraftPosition]] = {}
        for position, order in zip(positions, _order_quantities(positions), strict=True):
            if (order.tier, order.setup) != (position.tier_quantity, position.setup_quantity):
                position = await self._price(
                    position.model_copy(update={"tier_quantity": order.tier, "setup_quantity": order.setup}),
                    reference_changed=False,
                    description_given=True,
                )
            if order.tier:
                orders.setdefault((position.product_reference or "", order.tier), []).append(position)
            changed.append(position)
        hints = {members[0].id: self._tier_hint(members) for members in orders.values()}
        return [
            position.model_copy(update={"tier_hint": hint}) if (hint := hints.get(position.id, "")) != position.tier_hint else position
            for position in changed
        ]

    # What to check for the colours of an order: the purchase price when the supplier takes each colour by itself (worked out for the
    # smallest quantity), and the setup when the print differs between the colours, as each print colour has its own.
    def _tier_hint(self, order: list[DraftPosition]) -> str:
        shop = self.onlineshop_controller
        if shop is None:
            return ""
        smallest = min(order, key=lambda position: position.quantity)
        hints = [
            shop.tier_hint(
                smallest.product_reference or "",
                smallest.quantity,
                smallest.finishing,
                smallest.finishing_sides,
                smallest.variant_text,
                smallest.tier_quantity,
            )
        ]
        setups = len({finishing_key(position.details) for position in order})
        if smallest.finishing and setups > 1:
            hints.append(HINT_SETUPS.format(count=setups))
        return " ".join(hint for hint in hints if hint)

    # The title follows the articles (see utils/quote_title.py): compared are the stored positions and the changed ones. A draft made new
    # from the model's quote keeps the title that came with it.
    async def _title_for(self, extraction_id: str, draft: QuoteDraft) -> str:
        extraction = await self.extraction_database.get_extraction_by_id(extraction_id)
        if extraction.draft is None or extraction.draft.outdated:
            return draft.title
        quote = extraction.adjustments[-1].quote if extraction.adjustments else extraction.quote
        written_by_model = quote is not None and draft.title == _joined_title(quote.title)
        before, after = _titled_articles(extraction.draft.positions), _titled_articles(draft.positions)
        return followed_title(draft.title, before, after, always=written_by_model, kinds=self._article_kinds())

    # The kinds of articles («Kugelschreiber», «Rucksack»): the words the shop uses alone as the name of an article, and the words many
    # shop titles share, often enough after their first word («Prodir Kugelschreiber DS3», «Victorinox Taschenmesser Classic SD»). Brands stand first
    # and model names are rare, so neither counts. Kept per shop index.
    def _article_kinds(self) -> set[str]:
        if self.onlineshop_controller is None:
            return set()
        index = self.onlineshop_controller.get_index()
        if self._kinds_cache is not None and self._kinds_cache[0] is index:
            return self._kinds_cache[1]
        names = [article.name.strip().lower() for article in index.articles.values()]
        kinds = {name for name in names if name.isalpha()}
        titles, later = Counter[str](), Counter[str]()
        for article in index.articles.values():
            words = [word for word in (article.title or article.name).split() if word.isalpha() and len(word) >= MIN_KIND_CHARS]
            titles.update({word.lower() for word in words})
            later.update({word.lower() for word in words[1:] if word[0].isupper()})
        kinds |= {word for word, count in later.items() if count >= MIN_KIND_TITLES and count >= KIND_LATER_SHARE * titles[word]}
        self._kinds_cache = (index, kinds)
        return kinds

    # The one-off costs on the quote (Tim, 04.12.2026): a position of their own follows its article live; costs in the article price
    # (online shop articles have them in the export) show as one line «included» at CHF 0, also for several articles. The tool sets,
    # changes and removes that line; it goes when no article has costs in its price any more (e.g. all shown on their own).
    async def _ancillary_lines(self, positions: list[DraftPosition]) -> list[DraftPosition]:
        controller = self.calculation_controller
        included = controller.included_lines() if controller is not None else set()
        if controller is None or not included:
            return positions
        positions = await self._follow_articles(positions)
        wanted = []
        for position in positions:
            reference = position.product_reference or ""
            if position.closing or position.ancillary_for or position.ancillary_shown or reference in included:
                continue
            calculation = self._calculation(position)
            rows = [row for row in calculation.components if is_ancillary(row)] if calculation is not None else []
            if rows or position.finishing:
                wanted.append(controller.included_line(rows))
        lines = [position for position in positions if not position.ancillary_for and (position.product_reference or "") in included]
        kept = [position for position in positions if position not in lines]
        if not wanted:
            return kept
        reference = wanted[0] if len(set(wanted)) == 1 else controller.included_line([])
        line = lines[0] if lines else None
        if line is not None and line.product_reference == reference:
            return [position for position in positions if position not in lines[1:]]
        if line is None:
            line = DraftPosition(
                id=generate_id(), source=PositionSource.CATALOGUE, type=QuoteLineType.EXTRA, description="", quantity=1, unit=ANCILLARY_UNIT
            )
        line = await self._price(line.model_copy(update={"product_reference": reference}), reference_changed=True, description_given=False)
        if line.formula_price is None:
            # An «included» article the catalogue does not know: the line still says CHF 0.
            line = line.model_copy(update={"formula_price": 0.0, "note": NOTE_INCLUDED})
        if not line.description.strip():
            labels = {article.reference: article.label for article in self.get_pkonfig_articles().articles}
            line = line.model_copy(update={"description": labels.get(reference, reference)})
        if lines:
            return [line if position is lines[0] else position for position in positions if position not in lines[1:]]
        kept.insert(self._closing_index(kept), line)
        return kept

    # The postage line follows the Lieferung of the header (Tim, 08.12.2026): a postage line of another term becomes the line of the chosen
    # one (ErpHeaderOptions.postage_lines), with that article's text. A postage line the salesperson deleted is not added again.
    async def _postage_line(self, draft: QuoteDraft) -> list[DraftPosition]:
        options = self.get_header_options()
        wanted = options.postage_lines.get(draft.header.delivery_terms or options.default_delivery_terms, "")
        others = set(options.postage_lines.values()) - {wanted}
        if not wanted or not any((position.product_reference or "") in others for position in draft.positions):
            return list(draft.positions)
        product = await self.quote_controller.find_product(wanted)
        labels = {article.reference: article.label for article in self.get_pkonfig_articles().articles}
        positions = []
        for position in draft.positions:
            if (position.product_reference or "") not in others or position.ancillary_for:
                positions.append(position)
                continue
            # The P-Konfig of the old line belongs to its article; the new line gets its own.
            swapped = position.model_copy(update={"product_reference": wanted, "component_edits": [], "manual_price": None})
            if product is None:
                swapped = swapped.model_copy(update={"description": labels.get(wanted, wanted), "formula_price": 0.0})
            else:
                swapped = await self._price(swapped, reference_changed=True, description_given=False)
            positions.append(swapped)
        return positions

    # A position of the one-off costs takes the article's costs again when they changed (another finishing, technique ...), as long as
    # its EK is still the one it took; without costs left it goes and the article is priced with them again.
    async def _follow_articles(self, positions: list[DraftPosition]) -> list[DraftPosition]:
        controller = self.calculation_controller
        assert controller is not None
        articles = {position.id: position for position in positions}
        released: set[str] = set()
        followed = []
        for position in positions:
            article = articles.get(position.ancillary_for) if position.ancillary_for else None
            row = next((edit for edit in position.component_edits if edit.key == OWN_ROW_KEY), None)
            if article is None or row is None:
                followed.append(position)
                continue
            if position.ancillary_purchase is not None and abs(row.purchase_price - position.ancillary_purchase) >= 0.005:
                followed.append(position)
                continue
            calculation = self._calculation(article.model_copy(update={"ancillary_shown": False}))
            rows = [cost for cost in calculation.components if is_ancillary(cost)] if calculation is not None else []
            if not rows:
                released.add(article.id)
                continue
            charge = controller.ancillary_charge(rows, article.quantity)
            if abs(charge.purchase_price - row.purchase_price) < 0.005:
                followed.append(position.model_copy(update={"ancillary_purchase": charge.purchase_price}))
                continue
            edits = [
                _ancillary_row(charge, rows, article.quantity) if edit.key == OWN_ROW_KEY else edit for edit in position.component_edits
            ]
            changes: dict = {
                "component_edits": edits,
                "product_reference": charge.reference or None,
                "ancillary_purchase": charge.purchase_price,
            }
            if position.description == row.label:
                changes["description"] = charge.label
            followed.append(await self._price(position.model_copy(update=changes), reference_changed=False, description_given=True))
        if not released:
            return followed
        return [
            await self._price(position.model_copy(update={"ancillary_shown": False}), reference_changed=False, description_given=True)
            if position.id in released
            else position
            for position in followed
        ]

    async def _make_draft(self, extraction: Extraction) -> QuoteDraft:
        quote = extraction.adjustments[-1].quote if extraction.adjustments else extraction.quote
        # The sender of the first mail from outside the company is the customer's contact, unless the quote or the request names
        # another; the request's address, e-mail and phone fill what the quote leaves empty.
        sender = next(
            (
                mail
                for mail in extraction.mails
                if not is_own_address(mail.sender_email, self.own_mail_domains) and not is_no_reply_address(mail.sender_email)
            ),
            None,
        )
        values = {field.key: str(field.value).strip() for field in extraction.fields if field.value not in (None, "")}
        from_request = DraftCustomer(
            company=_first(values, COMPANY_FIELD_KEYS),
            contact=_first(values, CONTACT_FIELD_KEYS) or (sender.sender_name if sender else ""),
            salutation=_salutation(_first(values, TITLE_FIELD_KEYS), _first(values, CONTACT_FIELD_KEYS)),
            street=_first(values, STREET_FIELD_KEYS),
            postal_city=_first(values, POSTAL_CITY_FIELD_KEYS),
            email=(sender.sender_email if sender else "") or _first(values, EMAIL_FIELD_KEYS),
            phone=_first(values, PHONE_FIELD_KEYS),
        )
        review_items = [
            ReviewItem(id=generate_id(), kind=ReviewKind.CUSTOMER_QUESTION, text=REVIEW_CUSTOMER_QUESTION.format(question=question))
            for question in [_first(values, QUESTION_FIELD_KEYS)]
            if question
        ]
        if quote is None:
            review_items = [
                *self._checks_of_mail(extraction, values, without_quote=True),
                *[await self._picture_item(article, values) for article in extraction.picture_articles],
                *await self._sample_items(extraction, values),
                *review_items,
            ]
            return QuoteDraft(customer=from_request, review_items=review_items)
        empty = [line for line in quote.lines if _is_empty_line(line) or _is_graphic_line(line)]
        several = len({line.product_reference for line in quote.lines if line.type == QuoteLineType.PRODUCT and line.colour.strip()}) > 1
        positions = [
            await self._position_from_line(
                line,
                _first(values, SIZE_FIELD_KEYS),
                # With several articles the colours of the request belong to all of them; a line with its own colour takes none of these.
                "" if several and line.colour.strip() else _first(values, COLOUR_FIELD_KEYS),
                without_link_variants(_first(values, ARTICLE_NUMBER_FIELD_KEYS), [mail.body for mail in extraction.mails])
                + " "
                + picture_variant_numbers([attachment.file_name for mail in extraction.mails for attachment in mail.attachments]),
                "\n".join(mail.body for mail in extraction.mails),
            )
            for line in quote.lines
            if line not in empty
        ]
        # The tool writes the refill colours itself (all of them, or the one the request names): no question about it (Tim, 14.12.2026).
        refill_written = any(REFILL_LINE.search(position.description) for position in positions)
        questions = [question for question in quote.questions_for_sales if not (refill_written and REFILL_QUESTION.search(question))]
        lines = [line for line in quote.lines if line not in empty]
        asked = "\n".join([*questions, *(item.text for item in review_items)])
        review_items = [
            *self._checks_of_mail(extraction, values, asked, [product.description for product in quote.missing_products]),
            *[ReviewItem(id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=question) for question in questions],
            *self._checks_of_positions(extraction, values, list(zip(lines, positions, strict=True)), asked, quote),
            *[
                await self._missing_product_item(product.description, product.quantity, product.customer_note)
                for product in quote.missing_products
            ],
            *[
                ReviewItem(
                    id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=REVIEW_EMPTY_LINE.format(description=line.description)
                )
                for line in empty
                if not _is_graphic_line(line)
            ],
            *(
                [ReviewItem(id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=REVIEW_GRAPHIC_LINE)]
                if any(_is_graphic_line(line) for line in empty)
                else []
            ),
            *review_items,
        ]
        customer = _customer_from_quote(quote)
        if SALUTATION_TITLE.search(from_request.salutation) and not SALUTATION_TITLE.search(customer.salutation):
            customer = customer.model_copy(update={"salutation": from_request.salutation})
        filled = {key: value for key, value in from_request.model_dump().items() if value and not getattr(customer, key)}
        salutation = customer.salutation or from_request.salutation
        if not SALUTATION_TITLE.search(salutation) and (customer.contact or from_request.contact):
            review_items.append(ReviewItem(id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=REVIEW_SALUTATION))
        return QuoteDraft(
            customer_notes=list(quote.customer_notes),
            shop_alerts=list(quote.shop_alerts),
            number=quote.number,
            customer=customer.model_copy(update=filled),
            review_items=review_items,
            customer_name=quote.customer,
            title=_joined_title(quote.title),
            scope_of_work=quote.scope_of_work,
            terms=quote.terms,
            language=quote.language,
            currency=quote.currency,
            positions=positions,
        )

    # What the mail itself shows without the model: that it is no request, attachments the tool cannot read and article numbers the shop
    # does not have.
    def _checks_of_mail(
        self, extraction: Extraction, values: dict[str, str], asked: str = "", missing: list[str] | None = None, without_quote: bool = False
    ) -> list[ReviewItem]:
        texts = []
        kind = _first(values, MESSAGE_KIND_FIELD_KEYS)
        # Neither a quote nor a reply, whatever the reason (see ExtractionController).
        silent = without_quote and not extraction.follow_up.email.strip()
        kind_without_quote = silent and kind in (*MESSAGE_KINDS_WITHOUT_QUOTE, MESSAGE_KIND_SAMPLE)
        if kind == MESSAGE_KIND_ORDER:
            texts.append(REVIEW_ORDER)
        elif kind_without_quote:
            texts.append(REVIEW_SAMPLE_ONLY if kind == MESSAGE_KIND_SAMPLE else REVIEW_NO_REQUEST.format(kind=kind))
        elif kind and kind not in (MESSAGE_KIND_REQUEST, MESSAGE_KIND_SAMPLE):
            texts.append(REVIEW_OTHER_MAIL)
        described = {article.file_name for article in extraction.picture_articles}
        for attachment in [attachment for mail in extraction.mails for attachment in mail.attachments]:
            if attachment.has_text or attachment.category in (AttachmentCategory.LOGO, AttachmentCategory.IRRELEVANT):
                continue
            if not is_image(attachment.file_name):
                texts.append(REVIEW_UNREADABLE.format(name=attachment.file_name))
            elif without_quote and attachment.file_name not in described:
                texts.append(REVIEW_PICTURE.format(name=attachment.file_name))
        if not kind_without_quote:
            texts += [
                REVIEW_LIVE_FONTS.format(name=logo.file_name)
                if logo.pixels is None
                else REVIEW_SMALL_LOGO.format(name=logo.file_name, width=logo.pixels[0], height=logo.pixels[1], least=MIN_LOGO_SIDE)
                for logo in logos_unfit_for_print(attachment for mail in extraction.mails for attachment in mail.attachments)
            ]
        earlier = earlier_order(extraction.message) if without_quote and not kind_without_quote else None
        if earlier is not None:
            texts.append(REVIEW_EARLIER_NUMBER.format(number=earlier) if earlier and silent else REVIEW_EARLIER_ORDER)
        shop = self.onlineshop_controller
        for number, articles in shop.unknown_numbers(extraction.message) if shop is not None else []:
            # Of several similar numbers those of an article the mail also names.
            articles = [article for article in articles if names_article(extraction.message, article.name)] or articles
            named = ", ".join(f"{article.sku} ({article.name})" for article in articles[:MAX_SIMILAR_NUMBERS])
            if number in asked or (not named and any(number in description for description in missing or [])):
                continue
            texts.append(REVIEW_UNKNOWN_NUMBER.format(number=number, similar=f" Ähnlich: {named}." if named else ""))
        return _question_items(texts)

    # Where the positions differ from what the request wants: colour, finishing, sizes, delivery date and samples. What the model already
    # asks (asked) is not said twice.
    def _checks_of_positions(
        self, extraction: Extraction, values: dict[str, str], pairs: list[tuple[QuoteLine, DraftPosition]], asked: str, quote: Quote
    ) -> list[ReviewItem]:
        shop = self.onlineshop_controller
        if shop is None:
            return []
        shop_pairs = [(line, position) for line, position in pairs if position.source == PositionSource.SHOP and position.product_reference]
        single = len({position.product_reference for _, position in shop_pairs}) == 1 and len(shop_pairs) == len(
            [position for _, position in pairs if not position.closing]
        )
        texts = []
        for line, position in shop_pairs:
            reference, title = position.product_reference or "", _first_line(position.description)
            colour, colours = line.colour.strip() or (_first(values, COLOUR_FIELD_KEYS) if single else ""), shop.article_colours(reference)
            unknown = colour and colours and not ANY_COLOUR.search(colour) and not shop.named_colour(reference, colour)
            if unknown and colour.casefold() not in asked.casefold():
                shown = ", ".join(colours[:MAX_SHOWN_COLOURS]) + (
                    f" und {len(colours) - MAX_SHOWN_COLOURS} weitere" if len(colours) > MAX_SHOWN_COLOURS else ""
                )
                texts.append(REVIEW_COLOUR.format(title=title, colour=colour, colours=shown))
            total = sizes_total(line.details) or (sizes_total(_first(values, SIZE_FIELD_KEYS)) if single else 0)
            quantities = [other.quantity for _, other in shop_pairs if other.product_reference == reference]
            if total and total != sum(quantities) and total not in quantities:
                texts.append(REVIEW_SIZES.format(title=title, total=total, quantity=f"{position.quantity:g}"))
            wanted = _first(values, FINISHING_FIELD_KEYS) if single else ""
            if wanted in FINISHING_KINDS and not FINISHING_KINDS[wanted].search(asked) and not FINISHING_QUESTION.search(asked):
                texts.append(self._finishing_check(position, title, wanted))
        if self.quote_controller.sizes_open(extraction.fields, [line for line, _ in shop_pairs]):
            texts += self._size_checks([position for _, position in shop_pairs])
        wish = _first(values, WISH_DATE_FIELD_KEYS)
        texts += [self._wish_date_check(extraction, wish, shop.quote_delivery(quote) if wish else None)]
        if _first(values, SAMPLE_FIELD_KEYS).casefold() == "true" and not SAMPLE_QUESTION.search(asked):
            texts.append(REVIEW_SAMPLE)
        return _question_items(texts)

    def _finishing_check(self, position: DraftPosition, title: str, wanted: str) -> str:
        shop, reference = self.onlineshop_controller, position.product_reference or ""
        if shop is None:
            return ""
        names = shop.technique_names(reference)
        options = REVIEW_FINISHING_OPTIONS.format(options=", ".join(names)) if names else REVIEW_FINISHING_NONE
        if not position.finishing:
            # A print some articles have in their price and their name.
            if not names and wanted == "Druck" and PRINT_INCLUDED.search(position.description):
                return ""
            return REVIEW_NO_FINISHING.format(title=title, wanted=wanted, options=options)
        chosen = shop.technique_names(reference, _finishing_codes(position.finishing, position.finishing_sides))
        if not chosen or not all(is_other_finishing(wanted, name) for name in chosen):
            return ""
        return REVIEW_OTHER_FINISHING.format(title=title, wanted=wanted, technique=", ".join(chosen), options=options)

    # The wished date against the delivery date of the slowest shop article, for an order of today; «morgen» counts from the day of the mail.
    def _wish_date_check(self, extraction: Extraction, wish: str, delivery: OrderDelivery | None) -> str:
        today = date.today()
        if not wish:
            return ""
        shop_dates = (
            {"earliest": f"{delivery.time.earliest:%d.%m.%Y}", "latest": f"{delivery.time.latest:%d.%m.%Y}"} if delivery is not None else {}
        )
        sent = next((mail.sent_at[:10] for mail in reversed(extraction.mails) if mail.sent_at), "")
        sent_day = date.fromisoformat(sent) if sent else None
        wished = wish_date(wish, sent_day or today)
        if wished is None:
            return REVIEW_WISH_OPEN.format(wish=wish, **shop_dates) if shop_dates else ""
        shown = f"{wished:%d.%m.%Y}"
        if not wish.strip().startswith(wished.isoformat()):
            shown = f"«{wish}» ({shown})"
        if wished < today:
            return REVIEW_WISH_PAST.format(wish=shown)
        if delivery is None or not late_wish(wish, sent_day, delivery.time.earliest, today):
            return ""
        return (REVIEW_WISH_LATE + (WISH_IN_MAIL if delivery.shown else WISH_NOT_IN_MAIL)).format(wish=shown, **shop_dates)

    # The sizes the customer did not name, once per article, with the prices of the sizes where they differ.
    def _size_checks(self, positions: list[DraftPosition]) -> list[str]:
        texts = {}
        for position in positions:
            reference, prices = position.product_reference or "", ""
            sized = (
                self.onlineshop_controller.size_prices(reference, position.quantity, position.variant_text)
                if self.onlineshop_controller
                else []
            )
            if reference in texts or not sized:
                continue
            if len(sized) > 1:
                others = ", ".join(f"in {', '.join(sizes)} CHF {price:.2f}" for price, sizes in sized[1:])
                prices = REVIEW_SIZE_PRICES.format(sizes=", ".join(sized[0][1]), price=f"{sized[0][0]:.2f}", others=others)
            texts[reference] = REVIEW_NO_SIZES.format(title=_first_line(position.description), prices=prices)
        return list(texts.values())

    # An article the customer shows only in a picture: similar shop articles to choose from, those of the first search text first.
    async def _picture_item(self, article: PictureArticle, values: dict[str, str]) -> ReviewItem:
        given = _first(values, QUANTITY_FIELD_KEYS)
        quantity = float(given) if given.isdigit() else 0
        found = [await self.shop_search(text, quantity, MAX_SUGGESTIONS) for text in article.search_texts] if self.shop_search else []
        ranked = [results[rank] for rank in range(MAX_SUGGESTIONS) for results in found if rank < len(results)]
        suggestions = list({result.product_reference: result for result in reversed(ranked)}.values())[::-1][:MAX_PICTURE_SUGGESTIONS]
        text = REVIEW_PICTURE_ARTICLE.format(name=article.file_name, description=article.description)
        return ReviewItem(
            id=generate_id(),
            kind=ReviewKind.MISSING_PRODUCT,
            text=text if suggestions else text + REVIEW_PICTURE_NOTHING,
            quantity=quantity,
            suggestions=suggestions,
        )

    # A request for nothing but a sample that names its article in words: the salesperson chooses the article, which then stands in the
    # sample order. One named by its number stands there already (see MailRequestController).
    async def _sample_items(self, extraction: Extraction, values: dict[str, str]) -> list[ReviewItem]:
        shop, article = self.onlineshop_controller, _first(values, ARTICLE_FIELD_KEYS)
        only_sample = _first(values, MESSAGE_KIND_FIELD_KEYS) == MESSAGE_KIND_SAMPLE and not extraction.follow_up.email.strip()
        if not only_sample or not article or self.shop_search is None or (shop and shop.articles_by_supplier_number(extraction.message)):
            return []
        return [
            ReviewItem(
                id=generate_id(),
                kind=ReviewKind.MISSING_PRODUCT,
                text=REVIEW_SAMPLE_ARTICLE.format(article=article),
                suggestions=await self.shop_search(article, 0, MAX_SUGGESTIONS),
            )
        ]

    async def _missing_product_item(self, description: str, quantity: float, customer_note: str = "") -> ReviewItem:
        suggestions = await self.shop_search(description, quantity, MAX_SUGGESTIONS) if self.shop_search is not None else []
        return ReviewItem(
            id=generate_id(),
            kind=ReviewKind.MISSING_PRODUCT,
            text=REVIEW_MISSING_PRODUCT.format(description=description),
            quantity=quantity,
            suggestions=suggestions,
            customer_note=customer_note,
        )

    # The position keeps the line's price as its formula price, so the draft prints exactly the quote it was made from.
    async def _position_from_line(
        self, line: QuoteLine, sizes: str = "", colour: str = "", article_number: str = "", request: str = ""
    ) -> DraftPosition:
        product = await self.quote_controller.find_product(line.product_reference) if line.product_reference else None
        # A shop article in the colour the line or the request names: that variant, and the text names only that colour (test case
        # 08.12.2026: the text listed all twelve colours of the pen). The variant of a supplier article number the request names
        # comes first; its colour may have another name in the request.
        shop = self.onlineshop_controller
        is_shop = product is not None and shop is not None and shop.find_article(product.product_reference) is not None
        numbered = (
            shop.numbered_variant(product.product_reference, f"{article_number} {line.details}")
            if is_shop and product is not None and shop is not None
            else None
        )
        chosen = (
            (numbered.colour if numbered is not None else "")
            or shop.named_colour(product.product_reference, line.colour)
            or shop.named_colour(product.product_reference, _without_finishing(line.details))
            or shop.named_colour(product.product_reference, colour)
            if is_shop and product is not None and shop is not None
            # Other articles take the colour the model read for the line as it is (guide: «Farben: Weiss» instead of the list).
            else line.colour.strip()
        )
        # The sizes of the request go to the shop articles that come in sizes (textiles).
        options = (
            self.onlineshop_controller.article_options(product.product_reference)
            if product is not None and sizes and self.onlineshop_controller is not None
            else None
        )
        # A free line (no catalogue price) gets no price from the model, also from older quotes with an estimate: it stays empty until
        # sales sets it (Tim, 02.12.2026).
        free = line.type == QuoteLineType.EXTRA
        return DraftPosition(
            size=sizes if options is not None and options.sizes else "",
            id=generate_id(),
            source=self._source(product),
            type=line.type,
            product_reference=line.product_reference,
            # A variant named by its number shows all its colours and what its order number says (e.g. the refill colour).
            description=_with_colour(
                offer_text(
                    _with_attributes(
                        line.description,
                        shop.refill_attributes(product.product_reference, chosen, request)
                        if is_shop and product is not None and shop is not None
                        else [],
                    )
                ),
                variant_colour_text(numbered) if numbered is not None and numbered.colour == chosen else chosen,
            ),
            details=line.details,
            color=chosen,
            quantity=line.quantity,
            unit=line.unit,
            finishing=line.finishing,
            finishing_sides=line.finishing_sides,
            formula_price=None if free else line.unit_price,
            note=NOTE_FREE_LINE if free else NOTE_FROM_QUOTE,
            closing=self._is_closing_reference(line.product_reference),
            colours_together=line.colours_together,
            tier_quantity=line.tier_quantity,
            setup_quantity=line.setup_quantity,
        )

    # The calculation of a position as the P-Konfig shows it, with the rows changed or added there; None without a calculation.
    def _calculation(self, position: DraftPosition) -> LineCalculation | None:
        if position.supplier_article is not None and position.source in SUPPLIER_SOURCES:
            if self.supplier_article_controller is None:
                return None
            priced = self.supplier_article_controller.price(position.supplier_article, position.quantity, SUPPLIER_SOURCES[position.source])
            if self.calculation_controller is not None:
                return self.calculation_controller.complete_line(
                    position.to_quote_line(),
                    priced.components,
                    position.component_edits,
                    priced.note,
                    without_ancillary=position.ancillary_shown,
                    position=position,
                )
            components = apply_component_edits(priced.components, position.component_edits, position.quantity)
            if position.ancillary_shown:
                components = [row for row in components if not is_ancillary(row)]
            return line_calculation(position.to_quote_line(), components, priced.note)
        # Every position has a P-Konfig (Tim, 03.12.2026), also one without an article number.
        if self.calculation_controller is None:
            return None
        return self.calculation_controller.calculate_line(
            position.to_quote_line(), position.variant_text, position.component_edits, position.ancillary_shown, position
        )

    # Prices the position by code; with rows changed or added in the P-Konfig the price is the P-Konfig's calculated price.
    async def _price(self, position: DraftPosition, reference_changed: bool, description_given: bool) -> DraftPosition:
        priced = await self._price_by_code(position, reference_changed, description_given)
        if priced.ancillary_for:
            # The position of the one-off costs stays right below its article, also with an article number of the closing lines.
            priced = priced.model_copy(update={"closing": False, "source": PositionSource.MANUAL})
        follows = self.calculation_controller is not None and self.calculation_controller.follows_extension(priced)
        calculation = None
        if not follows and priced.source in IMPORT_QUOTA_SOURCES and not priced.closing and not priced.ancillary_for:
            # A new article whose supplier has an Importquote above 1 (Tim, 14.12.2026) is sold at the P-Konfig's price, as in the ERP.
            calculation = self._calculation(priced)
            follows = calculation is not None and any(
                row.group == ComponentGroup.ARTICLE and row.factors.get(IMPORT_QUOTA_LABEL, 1.0) != 1.0 for row in calculation.components
            )
        if not priced.component_edits and not priced.ancillary_shown and not follows:
            return priced
        calculation = calculation or self._calculation(priced)
        if calculation is None or calculation.calculated_price is None:
            return priced
        note = (
            NOTE_ANCILLARY
            if priced.ancillary_for
            else NOTE_PKONFIG
            if priced.component_edits
            else NOTE_PKONFIG_PRICE
            if follows
            else NOTE_ANCILLARY_SHOWN
        )
        changes: dict = {"formula_price": calculation.calculated_price, "type": QuoteLineType.PRODUCT, "note": note}
        if priced.ancillary_for and self.calculation_controller is not None:
            changes["warning"] = self.calculation_controller.ancillary_warning(calculation)
        return priced.model_copy(update=changes)

    # Prices the position by code as a new quote would; a changed article also brings its description, unit and source along.
    async def _price_by_code(self, position: DraftPosition, reference_changed: bool, description_given: bool) -> DraftPosition:
        # A warning holds only for the shop price worked out below.
        position = position.model_copy(update={"warning": ""})
        if position.supplier_article is not None and position.source in SUPPLIER_SOURCES:
            return self._price_supplier_article(position)
        reference = (position.product_reference or "").strip()
        if not reference:
            source = position.source if position.source != PositionSource.SHOP else PositionSource.MANUAL
            return position.model_copy(update={"product_reference": None, "source": source, "type": QuoteLineType.EXTRA, "closing": False})
        product = await self.quote_controller.find_product(reference)
        if product is None:
            return position.model_copy(
                update={"formula_price": None, "type": QuoteLineType.EXTRA, "note": NOTE_UNKNOWN_ARTICLE, "source": PositionSource.MANUAL}
            )
        price = await self.quote_controller.price_article(
            product,
            position.quantity,
            position.finishing,
            position.finishing_sides,
            position.variant_text,
            OrderQuantities(tier=position.tier_quantity, setup=position.setup_quantity),
        )
        source = self._source(product)
        changes: dict = {
            "closing": self._is_closing_reference(product.product_reference),
            "product_reference": product.product_reference,
            "source": source,
            "type": QuoteLineType.PRODUCT if price is not None else QuoteLineType.EXTRA,
            "formula_price": price,
            "note": self._source_note(product, source) if price is not None else NOTE_NO_PRICE,
            "warning": "; ".join(
                self.quote_controller.shop_warnings(
                    product,
                    position.quantity,
                    position.finishing,
                    position.finishing_sides,
                    position.variant_text,
                    position.tier_quantity,
                )
            ),
        }
        if reference_changed:
            changes["unit"] = position.unit or product.unit
            if not description_given:
                changes["description"] = offer_text(product.description)
        return position.model_copy(update=changes)

    def _price_supplier_article(self, position: DraftPosition) -> DraftPosition:
        article = position.supplier_article
        assert article is not None
        if self.supplier_article_controller is None:
            return position.model_copy(update={"formula_price": None, "type": QuoteLineType.EXTRA, "note": NOTE_NO_PRICE})
        priced = self.supplier_article_controller.price(article, position.quantity, SUPPLIER_SOURCES[position.source])
        return position.model_copy(
            update={
                "closing": False,
                "product_reference": article.reference or None,
                "unit": position.unit or "Stk",
                "type": QuoteLineType.PRODUCT if priced.price is not None else QuoteLineType.EXTRA,
                "formula_price": priced.price,
                "note": priced.note,
            }
        )

    async def _description_with_colour(self, position: DraftPosition, colour: str) -> str:
        if colour.strip():
            return _with_colour(position.description, colour)
        reference = (position.product_reference or "").strip()
        product = await self.quote_controller.find_product(reference) if reference else None
        article_lines = offer_text(product.description).splitlines() if product is not None else []
        return _without_colour(position.description, next((line for line in article_lines if line.startswith(COLOUR_LINE_PREFIX)), None))

    def _source_note(self, product: Product, source: PositionSource) -> str:
        if source == PositionSource.SHOP:
            return NOTE_SHOP
        price_lists = self.quote_controller.price_list_controller
        return NOTE_PRICE_LIST if price_lists is not None and price_lists.is_priced_from_list(product) else NOTE_CATALOGUE

    def _source(self, product: Product | None) -> PositionSource:
        if product is None:
            return PositionSource.MANUAL
        return PositionSource.SHOP if self.quote_controller.is_shop_article(product) else PositionSource.CATALOGUE

    # New positions go before the closing lines at the end (ancillary costs, postage).
    def _closing_index(self, positions: list[DraftPosition]) -> int:
        index = len(positions)
        while index > 0 and self._is_closing(positions[index - 1]):
            index -= 1
        return index

    def _is_closing(self, position: DraftPosition) -> bool:
        return self._is_closing_reference(position.product_reference)

    def _is_closing_reference(self, reference: str | None) -> bool:
        return any((reference or "").startswith(prefix) for prefix in self.closing_line_prefixes)


def _is_graphic_line(line: QuoteLine) -> bool:
    title = line.description.strip().splitlines()[0] if line.description.strip() else ""
    return line.type == QuoteLineType.EXTRA and not line.product_reference and bool(_GRAPHIC_LINE.search(title))


# A free line without article and price that names only an article number or a cost word: it is left out of the draft and shown to
# sales as a question (test case 08.12.2026: two empty lines from one mail).
def _is_empty_line(line: QuoteLine) -> bool:
    if line.type != QuoteLineType.EXTRA or line.product_reference or line.unit_price:
        return False
    text = line.description.strip()
    customs = len(text) <= MAX_EMPTY_LINE_CHARS and any(word in text.casefold() for word in CUSTOMS_WORDS)
    return bool(_REFERENCE_ONLY.match(text)) or customs


def _is_colour_line(line: str) -> bool:
    return line.startswith((COLOUR_LINE_PREFIX, OLD_CHOSEN_COLOUR_LINE_PREFIX))


# The details with the finishing line a supplier article was read with (Tim, 08.12.2026). replace False keeps a finishing line that is
# already there (written from the request or by hand); replace True puts the article's line in its place («Neu generieren»).
def _with_finishing_text(details: str, finishing_text: str, replace: bool) -> str:
    text = finishing_text.strip()
    prefix = FINISHING_TEXT_PREFIX.strip()
    lines = [line for line in details.splitlines() if line.strip()]
    present = any(line.startswith(prefix) for line in lines)
    if not text or (present and not replace):
        return details
    if not text.startswith(prefix):
        text = f"{FINISHING_TEXT_PREFIX}{text}"
    return "\n".join([*(line for line in lines if not line.startswith(prefix)), text])


# The logo for a finishing line that is new on a position: the one the other positions name, else the customer's.
def _logo(draft: QuoteDraft, position: DraftPosition) -> str:
    named = named_logo(other.details for other in draft.positions if other.id != position.id)
    company = draft.customer.company.strip()
    return named or (f"«{company}»-Logo" if company else "")


# The article text with only the chosen colour in its colour line ("Farben: Rot, Blau" -> "Farben: Blau"); without a colour the text
# stays as it is.
# Attribute lines added to an article text where it has none of that label yet; offer_text puts them in the guide's order.
def _with_attributes(description: str, attributes: list[str]) -> str:
    present = {line.split(":", 1)[0].strip().casefold() for line in description.splitlines() if ":" in line}
    added = [line for line in attributes if line.split(":", 1)[0].strip().casefold() not in present]
    return "\n".join([description.rstrip("\n"), *added]) if added else description


def _with_colour(description: str, colour: str) -> str:
    if not colour.strip():
        return description
    lines = description.splitlines()
    colour_line = f"{COLOUR_LINE_PREFIX} {colour.strip()[:1].upper()}{colour.strip()[1:]}"
    for index, line in enumerate(lines):
        if _is_colour_line(line):
            lines[index] = colour_line
            return "\n".join(lines)
    # bb's structure: title, directly below it one attribute per line, the colour first (older texts have a blank line after the title).
    after_title = 2 if len(lines) >= 2 and not lines[1].strip() else 1
    return "\n".join([*lines[:after_title], colour_line, *lines[after_title:]])


# The article text without a chosen colour: the article's colour list comes back (or the colour line goes if there is none).
def _without_colour(description: str, colours: str | None) -> str:
    lines = description.splitlines()
    for index, line in enumerate(lines):
        if _is_colour_line(line):
            if colours is not None:
                lines[index] = colours
            else:
                del lines[index]
            return "\n".join(lines)
    return description


# The print colours of the finishing line («2-farbig Rot/Schwarz») are no article colour.
def _without_finishing(details: str) -> str:
    return "\n".join(line for line in details.splitlines() if not line.strip().startswith(f"{FINISHING_LABEL}:"))


# A quote started empty that got a customer mail (Tim, 24.12.2026): what the salesperson filled in stays, the mail (made) fills the rest.
# Positions entered by hand stay as they are; without any, those of the mail's quote come in.
def _with_request(draft: QuoteDraft, made: QuoteDraft) -> QuoteDraft:
    typed = {key: value for key, value in draft.customer.model_dump().items() if value}
    customer = made.customer.model_copy(update=typed)
    if draft.positions:
        review_items = [*draft.review_items, *made.review_items]
        return draft.model_copy(update={"customer": customer, "review_items": review_items, "outdated": False})
    empty = QuoteDraft()
    kept = {key: value for key in TYPED_FIELDS if (value := getattr(draft, key)) != getattr(empty, key)}
    return made.model_copy(update={**kept, "customer": customer, "header": draft.header, "number": made.number or draft.number})


def _titled_articles(positions: list[DraftPosition]) -> list[str]:
    names = [
        _first_line(position.description)
        for position in positions
        if position.source != PositionSource.MANUAL and not position.closing and not position.ancillary_for
    ]
    return [name for name in names if name]


def _question_items(texts: list[str]) -> list[ReviewItem]:
    return [ReviewItem(id=generate_id(), kind=ReviewKind.QUESTION_FOR_SALES, text=text) for text in dict.fromkeys(texts) if text]


def _customer_line(customer: Customer) -> str:
    return f"{customer.number} {customer.company}, {customer.city}" if customer.city else f"{customer.number} {customer.company}"


def _status_points(customer: Customer | None) -> list[str]:
    if customer is None or not customer.status_note:
        return []
    return [REVIEW_CUSTOMER_STATUS.format(customer=_customer_line(customer), status=customer.status, note=customer.status_note)]


# No customer was taken from the list: the ones it could be, for the salesperson to choose.
def _choice_points(candidates: list[Customer], company: str) -> list[str]:
    if not candidates:
        return []
    if len(candidates) == 1:
        return [REVIEW_CUSTOMER_POSSIBLE.format(customer=_customer_line(candidates[0]), company=company.strip())]
    shown = "; ".join(_customer_line(customer) for customer in candidates[:MAX_SHOWN_CUSTOMERS])
    if len(candidates) > MAX_SHOWN_CUSTOMERS:
        shown = f"zum Beispiel {shown}"
    return [REVIEW_CUSTOMER_CHOICE.format(count=len(candidates), customers=shown)]


def _open_missing(draft: QuoteDraft) -> list[ReviewItem]:
    return [item for item in draft.review_items if item.kind == ReviewKind.MISSING_PRODUCT and not item.resolved]


# The product as the request names it, out of the text of the point.
def _missing_name(item: ReviewItem) -> str:
    before, _, after = REVIEW_MISSING_PRODUCT.partition("{description}")
    return item.text.removeprefix(before).removesuffix(after)


def _joined_title(title: str) -> str:
    parts = [part for part in TITLE_SEPARATOR.split(title.strip()) if part]
    return f"{', '.join(parts[:-1])} & {parts[-1]}" if len(parts) > 1 else title


def _first(values: dict[str, str], keys: tuple[str, ...]) -> str:
    return next((values[key] for key in keys if values.get(key)), "")


def _salutation(title: str, contact: str) -> str:
    last_name = contact.split()[-1] if contact.split() else ""
    return SALUTATION_FORMAT.format(title=title, last_name=last_name) if title and last_name else ""


def _resolve(draft: QuoteDraft, item_id: str, resolved: bool) -> list[ReviewItem]:
    if all(item.id != item_id for item in draft.review_items):
        raise NotFoundError("Review item", item_id)
    return [item.model_copy(update={"resolved": resolved}) if item.id == item_id else item for item in draft.review_items]


# The row of the position of the one-off costs: one row with their EK and the VP of the step, kept like a row the salesperson changed.
def _ancillary_row(charge: AncillaryCharge, rows: list[CalculatedComponent], quantity: float) -> CalculationComponent:
    pieces = quantity if quantity > 0 else 1
    parts = "; ".join(f"{row.label} {row.cost_price_per_unit * pieces:.2f}" for row in rows)
    return CalculationComponent(
        position=10,
        reference=charge.reference,
        label=charge.label,
        group=ComponentGroup.ANCILLARY,
        purchase_price=charge.purchase_price,
        sales_price=charge.sales_price,
        flat=True,
        fixed_price=True,
        source=ANCILLARY_SOURCE,
        note=f"EK aus der Position darüber: {parts}",
        key=OWN_ROW_KEY,
        edited=True,
    )


# The total whose price tier counts for each position (see order_quantities): shop articles ordered in several colours together.
def _order_quantities(positions: list[DraftPosition]) -> list[OrderQuantities]:
    return order_quantities(
        [
            OrderedColour(
                article=(position.product_reference, position.finishing, position.finishing_sides)
                if position.colours_together
                and position.source == PositionSource.SHOP
                and position.product_reference
                and not position.closing
                else None,
                colour=position.color,
                quantity=position.quantity,
                finishing=finishing_key(position.details),
            )
            for position in positions
        ]
    )


def _find_index(draft: QuoteDraft, position_id: str) -> int:
    index = next((index for index, position in enumerate(draft.positions) if position.id == position_id), None)
    if index is None:
        raise NotFoundError("Position", position_id)
    return index


def _instruction_schema() -> dict:
    nullable_text = {"type": ["string", "null"]}
    action = build_strict_object(
        {
            "kind": {"type": "string", "enum": [kind.value for kind in InstructionActionKind]},
            "position": {"type": ["integer", "null"]},
            "after_position": {"type": ["integer", "null"]},
            "article_number": nullable_text,
            "search": nullable_text,
            "title": nullable_text,
            "details": nullable_text,
            "unit": nullable_text,
            "quantity": {"type": ["number", "null"]},
            "colour": nullable_text,
            "size": nullable_text,
            "finishing_codes": {"type": ["array", "null"], "items": {"type": "string"}},
            "text_lines": {"type": "array", "items": {"type": "string"}},
        }
    )
    texts = {"type": "array", "items": {"type": "string"}}
    return build_strict_object({"actions": {"type": "array", "items": action}, "questions": texts, "rejected": texts})


# One action of the model on the positions shown, with the numbers turned into the positions' ids; or a question when it names a
# position that is not there.
# A new position (add or copy) gets the number after the listed ones and the new ones before it, so later actions can name it; until it
# exists its id is NEW_POSITION_PREFIX with that number (see run_instruction).
def _instruction_action(raw: dict, shown: list[DraftPosition], added: int) -> tuple[InstructionAction | None, str | None]:
    try:
        kind = InstructionActionKind(raw.get("kind"))
    except ValueError:
        logger.warning(f"The model returned an unknown instruction action: {raw.get('kind')}")
        return None, None

    def id_of(number: object) -> str | None:
        if not isinstance(number, int) or number < 1:
            return None
        if number <= len(shown):
            return shown[number - 1].id
        return f"{NEW_POSITION_PREFIX}{number}" if number <= len(shown) + added else None

    new_number = len(shown) + added + 1
    new_id = f"{NEW_POSITION_PREFIX}{new_number}" if kind in (InstructionActionKind.ADD, InstructionActionKind.COPY) else ""
    number = new_number if kind == InstructionActionKind.ADD else raw.get("position")
    position_id = id_of(number) if kind != InstructionActionKind.ADD else ""
    if position_id is None:
        return None, QUESTION_UNKNOWN_POSITION.format(number=number)
    if kind == InstructionActionKind.COPY and any(position.id == position_id and position.ancillary_for for position in shown):
        return None, QUESTION_COPY_ANCILLARY.format(number=number)
    after_number = raw.get("after_position")
    after_id = None
    if kind in (InstructionActionKind.ADD, InstructionActionKind.MOVE) and after_number is not None:
        after_id = id_of(after_number) if after_number != 0 else ""
        if after_id is None:
            return None, QUESTION_UNKNOWN_POSITION.format(number=after_number)
    if kind == InstructionActionKind.MOVE and after_id is None:
        return None, QUESTION_MOVE_WHERE.format(number=number)
    quantity = raw.get("quantity")
    codes = raw.get("finishing_codes")
    action = InstructionAction(
        kind=kind,
        position_id=position_id,
        position_number=number if isinstance(number, int) else 0,
        new_id=new_id,
        after_id=after_id,
        after_number=after_number if isinstance(after_number, int) else 0,
        product_reference=_given(raw.get("article_number")),
        search=_given(raw.get("search")),
        title=_given(raw.get("title")),
        details=raw.get("details") if isinstance(raw.get("details"), str) else None,
        unit=_given(raw.get("unit")),
        quantity=quantity if isinstance(quantity, int | float) and quantity > 0 else None,
        color=_given(raw.get("colour")),
        size=_given(raw.get("size")),
        finishing_codes=[str(code).strip() for code in codes if str(code).strip()] if isinstance(codes, list) else None,
        text_lines=[capitalised_line(line.strip()) for line in raw.get("text_lines") or [] if _TEXT_LINE.match(line.strip())],
    )
    if kind == InstructionActionKind.ADD and not (action.product_reference or action.search or action.title):
        return None, QUESTION_ADD_WHAT
    return action, None


# The finishing of a position as one code per print position, and back (as the finishing fields of the position card do).
def _finishing_codes(finishing: str, finishing_sides: int) -> list[str]:
    codes = split_finishing_codes(finishing)
    return codes * finishing_sides if len(codes) == 1 and finishing_sides > 1 else codes


def _finishing_values(codes: list[str]) -> tuple[str, int]:
    if not codes:
        return "", 0
    return (codes[0] if len(set(codes)) == 1 else FINISHING_SEPARATOR.join(codes)), len(codes)


# The article text with «Label: value» lines set: a line of the same label is replaced where it stands, another is added, and the text
# gets the guide's order (offer_text).
def _with_text_lines(description: str, lines: list[str]) -> str:
    text = description.splitlines() or [""]
    for line in lines:
        label = line.split(":", 1)[0].strip().casefold()
        index = next((index for index, kept in enumerate(text[1:], start=1) if kept.split(":", 1)[0].strip().casefold() == label), None)
        if index is None:
            text.append(line)
        else:
            text[index] = line
    return offer_text("\n".join(text))


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


# A value the model gives for a field; None or an empty text keeps the position's value.
def _given(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _texts(values: object) -> list[str]:
    return [str(value).strip() for value in values if str(value).strip()] if isinstance(values, list) else []


# The quote's address is company, contact, street and postal code with city, each left out when empty (see QuoteTemplateController).
def _customer_from_quote(quote: Quote) -> DraftCustomer:
    lines = list(quote.address)
    if lines and lines[0] == quote.company:
        lines.pop(0)
    if lines and lines[0] == quote.contact:
        lines.pop(0)
    return DraftCustomer(
        company=quote.company,
        contact=quote.contact,
        salutation=quote.salutation,
        street=lines[0] if len(lines) >= 2 else "",
        postal_city=lines[-1] if lines else "",
    )


# Why Liefertext 1 is what the tool picked, in the shop's terms, e.g. «Gemäss Shop live (<article>, 250 Stk.): 16 Arbeitstage
# (Transport 16), ohne den Zuschlag von 10 Arbeitstagen, den der Shop im Moment rechnet (dort ca. 05.02.2027 bis 08.02.2027)».
def _shop_reason(time: ShopDeliveryTime, position: DraftPosition) -> str:
    parts = [("Shop-Standard" if time.default else "Lieferfrist", time.article_days), ("Transport", time.transport_days)]
    parts += [("Direktversand", time.dropshipping_days), ("Druck", time.print_days)]
    counted = " + ".join(f"{name} {days}" for name, days in parts if days).replace("+ Direktversand -", "− Direktversand ")
    source = "Gemäss Shop live" if time.read_at is not None else "Shop nicht lesbar, gemäss PIM-Export"
    dates = f"ca. {time.earliest:%d.%m.%Y} bis {time.latest:%d.%m.%Y}"
    reason = (
        f"{source} ({position.product_reference}, {position.quantity:g} Stk.): {_working_days(time.days - time.extra_days)} ({counted})"
    )
    if time.extra_days:
        added = _working_days(time.extra_days).replace("Arbeitstage", "Arbeitstagen")
        return f"{reason}, ohne den Zuschlag von {added}, den der Shop im Moment rechnet (dort {dates})"
    return f"{reason}, {dates}" if time.read_at is not None else reason


def _working_days(days: int) -> str:
    return f"{days} {'Arbeitstag' if days == 1 else 'Arbeitstage'}"


def _supplier_reason(given: str, position: DraftPosition) -> str:
    return f"Gemäss Lieferant ({_position_name(position)}, {position.quantity:g} Stk.): «{given}»"


def _position_name(position: DraftPosition) -> str:
    title = position.description.strip().splitlines()[0] if position.description.strip() else ""
    return position.product_reference or title or "Position ohne Nummer"


# The supplier's delivery time as calendar days from today: the last future date it names (dispatch or delivery, «09-12-2026», «9.12.2026»,
# «KW 12»), else the longest number of working days («10-12 Arbeitstage», five to a week), calendar days or weeks; None when it says
# none of these.
def supplier_delivery_days(text: str, today: date) -> int | None:
    found: list[int] = []
    for day, month, year in DATE_PATTERN.findall(text):
        try:
            found.append((date(int(year), int(month), int(day)) - today).days)
        except ValueError:
            continue
    for week in CALENDAR_WEEK_PATTERN.findall(text):
        year = today.year if int(week) >= today.isocalendar().week else today.year + 1
        found.append((date.fromisocalendar(year, int(week), 5) - today).days)
    # A date already past (an older offer) says nothing about today's order: then the durations count.
    found = [days for days in found if days > 0]
    if found:
        return max(found)
    for low, high, unit in SPAN_PATTERN.findall(text):
        number = int(high or low)
        word = unit.casefold()
        if word.startswith(("woche", "week")):
            found.append(number * DAYS_PER_WEEK)
        elif word.startswith(("arbeitstag", "werktag", "working", "business")):
            found.append(_calendar_days(number))
        else:
            found.append(number)
    return max(found) if found else None


# Working days as calendar days, five to a week.
def _calendar_days(working_days: int) -> int:
    return math.ceil(working_days * DAYS_PER_WEEK / WORKING_DAYS_PER_WEEK)


def _days(days: int) -> str:
    return f"{days} {'Tag' if days == 1 else 'Tage'}"
